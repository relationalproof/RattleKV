# Which dispatch loop should own a new connection?

**Keep the shared listener policy as the default.** Assigning each
connection to the least populated loop capped the busiest loop at 22
of 64 clients in every snapshot. Both MSET workloads had higher median
throughput and lower median p99. GET and SINTERCARD LIMIT 10 had higher
p99, and only 15 of the 32 paired trials improved p99 overall.

## Connection placement under load

[Dispatch](../docs/internals.md#dispatch-connection-placement) uses one
store owner and three I/O loops in this experiment. All three accept
connections. Double keeps each client on its accepting loop. Least uses
`RATTLEKV_DISPATCH_ACCEPT=balanced` to choose the loop with the fewest
open clients when the connection arrives. Both use two buffers and
parse on the owner. All RattleKV samples use the same executable.

The [eight-round comparison](placement.json) took one snapshot of
Linux epoll registrations per RattleKV sample about 50 ms into the
measurement, excluding the three listener registrations. The three
reads are sequential. All 64 snapshots accounted for 64 clients.

| Policy | Median clients on busiest loop | Snapshot with the busiest loop |
|---|---:|---:|
| Double | 26.5 | 7 / 16 / 41 |
| Least | 22 | 21 / 21 / 22 |

### Median commands per second

Redis used one CPU. RedisIO4 used four CPUs with threaded reads.
Change and wins compare Least with Double in the same round.

| Workload | Redis | RedisIO4 | Double | Least | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 818,589 | 649,925 | 2,275,947 | 2,351,057 | +3.3% | 4/8 |
| MSET split | 759,502 | 475,536 | 2,918,517 | 3,404,970 | +16.7% | 4/8 |
| MSET hot | 782,192 | 548,944 | 2,604,001 | 3,165,047 | +21.5% | 6/8 |
| SINTERCARD LIMIT 10 | 545,482 | 492,711 | 1,818,232 | 1,878,643 | +3.3% | 5/8 |

Host CPU utilization ranged from 60.3% to 99.9% with a median of 96.7%.
Single-threaded Redis exceeded RedisIO4 on all four median rates.
For example, Least reached 7.16× RedisIO4 on split MSET and 4.48×
single-threaded Redis. These ratios depend on contention and the
selected Redis thread count. They do not establish a general 10× gain.

### Worst generator p99 in milliseconds

For each run we take the largest p99 reported by any generator, then
take the median across rounds. This gives each round equal weight.
A win means lower latency.

| Workload | Redis | RedisIO4 | Double | Least | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 4.671 | 9.087 | 3.167 | 3.715 | +17.3% | 4/8 |
| MSET split | 4.923 | 11.995 | 2.783 | 2.431 | −12.6% | 4/8 |
| MSET hot | 4.259 | 10.595 | 2.695 | 2.475 | −8.2% | 4/8 |
| SINTERCARD LIMIT 10 | 5.351 | 9.647 | 3.043 | 3.567 | +17.2% | 3/8 |

### Waiting for CPU

The store owner executes every command. Linux `schedstat` records the
time it spent runnable while waiting for CPU. This excludes time asleep
waiting for work. Divide by wall time for each trial and pair the two
policies by workload and round.

| Workload | Double median wait | Least median wait | Less wait and higher rate | Less wait and lower p99 |
|---|---:|---:|---:|---:|
| GET | 29.3% | 37.2% | 6/8 | 6/8 |
| MSET split | 26.8% | 24.4% | 7/8 | 5/8 |
| MSET hot | 35.1% | 24.7% | 7/8 | 5/8 |
| SINTERCARD LIMIT 10 | 20.5% | 16.8% | 7/8 | 5/8 |

The policy with less runnable wait had higher throughput in 27 of 32
pairs and lower p99 in 21. The samples ran sequentially, so background
load could change between them. The association cannot tell us how
much waiting the placement policy itself caused. Equal client counts
also leave differences in traffic per client and batch size.

## Checking the default against earlier builds

A [separate eight-round rotation](placement-default.json) compared
`a25c7b3` (args-lazy), `de187ec` (get-copy) and the current server
(accept-default), with Redis using the same number of server CPUs for
each workload. This repeats the [GET framing comparison](pair.md)
with one CPU for GET and four for split MSET and SINTERCARD.
Both four-CPU tests kept the default shared connection policy with
two buffers. The host was 95.6% busy at the median. A low-contention
comparison remains open.

| Median commands/s | Redis | args-lazy | get-copy | accept-default | Change from get-copy | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 727,836 | 1,980,700 | 1,734,803 | 2,047,722 | +18.0% | 5/8 |
| MSET split | 360,235 | 2,908,241 | 2,873,807 | 3,061,416 | +6.5% | 5/8 |
| SINTERCARD LIMIT 10 | 300,087 | 1,938,784 | 1,920,224 | 1,501,052 | −21.8% | 2/8 |

SINTERCARD worst-generator p99 rose from 2.875 to 4.155 ms (+44.5%).
Server CPU per command rose from 612.6 to 621.1 ns (+1.4%). Owner
runnable wait rose from 14.8% to 32.6% of elapsed time. In all eight
SINTERCARD pairs the build with less owner wait as a share of elapsed
time had higher throughput. GET and split MSET each showed that
relationship in seven pairs. These results leave the SINTERCARD
regression unresolved.

A [separate counter run](placement-cycles.json) alternated the last
two builds over eight rounds with median host utilization of 99.3%.
For SINTERCARD the owner executed 5,641.7 and 5,642.2 user instructions
per command respectively. Its median user cycles rose from 1,793.0
to 1,853.3 (+3.4%) and CPU time rose from 411.6 to 425.8 ns (+3.4%).
Both rose in every pair. Branch misses fell from 1.32 to 1.22 per command.
The owner was slower even while running. This warrants an isolated
test of the intersection loop before attributing the entire slowdown
to scheduling.

## Method and reproduction

RattleKV server revision `8e3cf6d` ran on a Ryzen AI MAX+ 395 with
Redis OSS 7.2.4 on loopback. Each sample used four pinned generators,
16 connections per generator, a pipeline depth of 16, 64,000 warmup
commands and 640,000 measured commands. The harness rotates server
order and reverses the workload order each round. GET uses 10,000 keys
and 64-byte values. Each MSET writes four 64-byte values. Generators
use disjoint keys for split and identical keys for hot. SINTERCARD
uses two sets of 10,000 and 1,000 members with 500 in common and the
tenth match at position 21. The harness checks the data around each run.

```sh
./build.sh
./build-redis.sh
python3 tests/owner_bench.py --placement --rounds 8 \
  --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 \
  --output build/placement.json
python3 tests/balance_report.py build/placement.json
```

To repeat the version check, use the [earlier build instructions](pair.md#method-and-reproduction)
to produce `args-lazy` and `get-copy`. Set `pkg` to the directory
containing those binaries. The second run needs Linux perf access to
user-space hardware counters.

```sh
cp bazel-bin/rattlekv "$pkg/accept-default"
cpus=(--server-cpus 10 11 8 9 --client-cpus 12 13 14 15)
python3 tests/recheck.py "${cpus[@]}" --rounds 8 --redis \
  --builds "$pkg/args-lazy" "$pkg/get-copy" "$pkg/accept-default" \
  --output build/placement-default.json
python3 tests/recheck_report.py build/placement-default.json
python3 tests/recheck.py "${cpus[@]}" --rounds 8 --cycles \
  --builds "$pkg/get-copy" "$pkg/accept-default" \
  --output build/placement-cycles.json
python3 tests/recheck_report.py build/placement-cycles.json
```
