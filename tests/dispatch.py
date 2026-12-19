"""Check single-store execution from independent, stationary epoll loops."""
import os
import subprocess
from contextlib import ExitStack
from pathlib import Path

from balance import concurrent_increments
from owners import expiry, pipeline
from shards import conditional_writes, deadlines, distinct_loops, moves, request, snapshots
from support import ROOT, bulk, running_server


def registrations(pid):
    # Counts alone would miss a swap between two loops.
    loops = {}
    for path in Path(f"/proc/{pid}/fdinfo").iterdir():
        sockets = {int(line.split()[1]) for line in path.read_text().splitlines() if line.startswith("tfd:")}
        if sockets:
            loops[path.name] = sockets
    assert len(loops) == 3
    return loops


def invalid_modes():
    env = {k: v for k, v in os.environ.items() if not k.startswith("RATTLEKV_")}
    for count, extra in [("1", {}), ("65", {}), ("x", {}), ("4", {"RATTLEKV_HYBRID_BALANCE": "1"}),
                         *(("4", {"RATTLEKV_" + mode: "4"}) for mode in ("HYBRID", "OWNERS", "WORKERS"))]:
        result = subprocess.run([ROOT / "bazel-bin/rattlekv", "0"], timeout=5, capture_output=True,
                                env={**env, "RATTLEKV_DISPATCH": count, **extra})
        assert result.returncode and b"dispatch" in result.stderr.lower(), result


if __name__ == "__main__":
    invalid_modes()
    print("PASS invalid dispatch counts and conflicting modes")
    with running_server("RattleKV", dispatch=4) as (port, pid), ExitStack() as stack:
        clients = distinct_loops(port, pid, stack, loops=3)
        assert len(list(Path(f"/proc/{pid}/task").iterdir())) == 4
        before = registrations(pid)
        key = b"shared-counter"
        concurrent_increments(clients, key)
        assert request(clients[0], b"GET", key) == bulk(b"256")
        snapshots(clients)
        conditional_writes(clients)
        moves(clients)
        deadlines(clients)
        assert registrations(pid) == before
        print("PASS cross-loop increments, snapshots, conditional writes, moves and deadlines")
    with running_server("RattleKV", dispatch=2) as (port, pid):
        pipeline(port, 8)
        expiry(port, 8)
        print("PASS one frontend, large half-closed pipeline and idle expiry")
