# Moving RESP parsing to the I/O threads

**Keep parsing on the store owner by default.** Offloading helped the
owner most with nine-argument MSET, but increased total user instructions.
Throughput gains were small and inconsistent. Random GET and SET were
slower in the four-mode comparison.

[Parsed](../docs/internals.md#parsing-on-io-threads) uses the same three
I/O loops, one store owner and two buffers as [Double](double.md).
It indexes complete frames on the accepting loop. The owner reconstructs
argument slices from offsets and executes the commands. A client gets
a budget of 256 indexed arguments per turn. The existing owner parser
handles any remaining input. Both modes ran from the same binary.

## Throughput and tail latency

The [four-mode comparison](parse-io.json) rotated both parser placements
against Redis OSS 7.2.4 with one or four I/O threads. Each row shows
median commands per second across eight rounds at pipeline depth 16.
The last column counts rounds where Parsed beat Double.

| Workload | Redis | RedisIO4 | Double | Parsed | Change vs Double | Wins |
|---|---:|---:|---:|---:|---:|---:|
| One INCR counter | 2.32M | 2.90M | 7.02M | 7.49M | +6.7% | 3/8 |
| MSET four shared keys | 1.06M | 1.14M | 5.75M | 6.00M | +4.2% | 4/8 |
| MSET disjoint groups | 0.97M | 0.93M | 5.20M | 5.00M | −3.7% | 5/8 |
| Random GET | 1.77M | 1.84M | 9.08M | 7.61M | −16.3% | 3/8 |
| Random SET | 1.23M | 1.32M | 5.57M | 4.84M | −13.2% | 3/8 |

Parsed beat both Redis modes in each of these 40 matched comparisons.
Double already led both Redis modes on median throughput. The
incremental effect of changing parser placement is the comparison
between the last two modes. A ratio of medians can favor one mode even
when it won fewer than half the rounds.

The [longer comparison](parse-hot.json) alternated Double and Parsed for
12 rounds with 1,920,000 commands per sample. For shared-key MSET, the
owner used less CPU in all 12 rounds. Its median fell from 163.0 to
136.2 ns per command. Total server CPU rose 1.8%. Throughput rose 8.0%
with seven wins, and worst-generator p99 rose from 2.007 to 2.063 ms.
For INCR, throughput fell 5.3% with six wins and p99 rose 8.3%.

The host was shared. Median CPU utilization was 68.8% in the first run
and 96.3% in the longer run. Compare modes within a run. Background
load and scheduling limit what these results predict for another host.

## Where the work went

[Linux perf](../tests/parse_instructions.py) counted user-space instructions
per thread for a separate [six-round comparison](parse-instructions.json).
Figures are medians per command. Each column takes its own median.

| Workload | Parser | Owner | Three I/O threads combined | All threads |
|---|---|---:|---:|---:|
| INCR | Double | 1,810.9 | 35.2 | 1,846.1 |
| INCR | Parsed | 1,694.5 | 251.7 | 1,946.1 |
| MSET hot | Double | 2,038.4 | 77.0 | 2,115.4 |
| MSET hot | Parsed | 1,475.7 | 879.5 | 2,355.8 |

In every round, offloading reduced the owner's instruction count and
increased the total. On MSET the changes were −27.6% and +11.4%.
On INCR they were −6.4% and +5.4%. Index construction and slice
reconstruction add work. The counters also include user-space I/O
and synchronization, so they cannot isolate the cost of any one step.
Kernel execution is excluded.

A [second six-round counter run](parse-compact.json) included a
[disposable build](../tests/parse-compact.patch) using 16-bit offsets.
It also derived the frame end from the last argument and routed inputs
larger than 64 KiB to the owner. Compared with Parsed in that same
run, total instructions per MSET moved from 2,364.7 to 2,342.5 and
per INCR from 1,952.9 to 1,963.9. The small mixed change leaves the
32-bit index in the shipped experiment. This trial did not measure
cache traffic.

## Method and reproduction

The [benchmark](../tests/owner_bench.py) used a fresh server, 10% warmup
and four loopback redis-benchmark generators with 16 connections each.
The main thread ran on CPU 9 and additional request threads on 10, 11
and 8. Generators ran on 12–15. The [full tables](parse-tables.md)
cover 272 throughput samples and 204,800,000 measured commands, including
depth 1. The two perf runs add 60 diagnostic samples. Both count the
server's setup and verification commands surrounding each measured
load, excluding warmup. Counts below 99% counter coverage are rejected.

Mode order rotates each round and workload order reverses. The first
run used 160,000 commands at depth 1 and 640,000 at depth 16. A
four-key MSET counts once. The driver verifies the exact INCR total
and checks each MSET group for a consistent final writer. Random GET
and SET use 10,000 keys. All string values except the counter use 64
bytes. See the [buffer experiment](double.md#method-and-raw-measurements)
for timing details. The last two commands require Linux perf access to
the server's user-space counters.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py --dispatch 4 --buffers 2 --parse io
python3 tests/dispatch.py
python3 tests/test_routing_bench.py
cpus=(--server-cpus 9 10 11 8 --client-cpus 12 13 14 15)
python3 tests/owner_bench.py --parse-io "${cpus[@]}" --rounds 8 --output build/parse-io.json
python3 tests/owner_bench.py --parse-hot "${cpus[@]}" --rounds 12 --output build/parse-hot.json
python3 tests/balance_report.py build/parse-io.json
python3 tests/balance_report.py build/parse-hot.json
python3 tests/parse_instructions.py "${cpus[@]}" --rounds 6
python3 tests/parse_instructions.py "${cpus[@]}" --rounds 6 --compact --output build/parse-compact.json
```
