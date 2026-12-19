"""Linux CPU placement and interference checks for single-thread option runs."""
import os
import time
from contextlib import contextmanager
from pathlib import Path

MAX_BUSY = 0.10
MAX_WAIT = 0.02


def ticks():
    result = {}
    for line in Path("/proc/stat").read_text().splitlines():
        if not line.startswith("cpu"):
            break
        name, *fields = line.split()
        if name[3:].isdigit():
            user, nice, system, idle, io, irq, softirq, steal = map(int, fields[:8])
            busy = user + nice + system + irq + softirq + steal
            result[int(name[3:])] = busy, busy + idle + io
    return result


def activity(before, after, cpus):
    fractions = {}
    for cpu in cpus:
        busy = after[cpu][0] - before[cpu][0]
        total = after[cpu][1] - before[cpu][1]
        if total <= 0 or not 0 <= busy <= total:
            raise ValueError(f"invalid CPU tick delta on CPU {cpu}")
        fractions[cpu] = busy / total
    return fractions


def topology(cpu):
    root = Path(f"/sys/devices/system/cpu/cpu{cpu}")

    def mask(path):
        bits = int(path.read_text().strip().replace(",", ""), 16)
        return tuple(i for i in range(bits.bit_length()) if bits & (1 << i))

    l3 = next((p for p in (root / "cache").glob("index*") if (p / "level").read_text().strip() == "3"), None)
    if l3 is None:
        raise ValueError(f"no L3 cache topology for CPU {cpu}")
    return mask(l3 / "shared_cpu_map"), mask(root / "topology/thread_siblings")


def choose(available, busy):
    # Score physical cores including siblings outside our affinity mask.
    groups = {}
    for cpu, (cache, core) in available.items():
        groups.setdefault(cache, {}).setdefault(core, []).append(cpu)
    choices = []
    for cores in groups.values():
        if len(cores) < 5:
            continue
        ranked = []
        for core, logical in cores.items():
            cpu = min(logical, key=lambda c: (busy[c], c))
            ranked.append((max(busy[c] for c in core), sum(busy[c] for c in core), cpu, core))
        best = sorted(ranked)[:5]
        choices.append((best[-1][0], sum(r[1] for r in best), best))
    if not choices:
        raise ValueError("need five available physical cores sharing an L3 cache")
    peak, _, best = min(choices)
    cpus = [r[2] for r in best]
    siblings = [c for _, _, cpu, core in best for c in core if c != cpu]
    return dict(cpus=cpus, siblings=siblings, peak_busy=peak)


def select():
    available = {c: topology(c) for c in os.sched_getaffinity(0)}
    before = ticks()
    time.sleep(1)
    return choose(available, activity(before, ticks(), before))


@contextmanager
def observe(siblings, stats):
    before = ticks()
    yield
    stats["max_sibling_busy"] = max(activity(before, ticks(), siblings).values(), default=0)


def quiet_rounds(group):
    # validate() first checks the full rotation. Reject a whole workload
    # round when any build fails, keeping identical comparisons for Redis.
    rejected = set()
    for r in group:
        busy = r["max_sibling_busy"]
        wait = r["runnable_wait_ms"][0] / (1000 * r["seconds"])
        if not (0 <= busy <= 1 and 0 <= wait <= 1):
            raise ValueError("invalid interference reading")
        if busy > MAX_BUSY or wait > MAX_WAIT:
            rejected.add((r["layout"], r["round"]))
    return [r for r in group if (r["layout"], r["round"]) not in rejected]
