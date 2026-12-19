# Shard ownership and socket handoff

**Keep owner routing experimental.** There is a CPU saving for pipelines
that repeatedly access one partition. It is expensive to hand off a
connection on every change of destination, and concentrating all I/O
on one owner can limit throughput. The standalone server still defaults
to one store. `RATTLEKV_WORKERS=4` retains its original connection policy.

## Why the threshold resets

In the [initial five rounds](owners-connection.json), four consecutive
remote visits could accumulate across separate reads. The mode labeled
Adaptive in that file is called Connection below. For unpipelined writes
to the same four keys, Connection delivered 377,989 commands/s versus
890,637 for Shared. All clients converged on the same loop. With separate
groups of keys and depth 16 it reached 9.44M commands/s versus 4.73M.
Median aggregate host CPU utilization was 63.6%.

The next experiment reset the streak at the end of each input batch.
In a new six-round comparison, this change raised unpipelined hot-key
throughput from 356,059 to 687,808 commands/s, winning all six rounds
against Connection. The busiest worker's median share of execution time
fell from 99.6% to 32.3%. Shared still reached 716,499 commands/s.
At depth 16 the same hot keys still concentrated 99.1% of Burst execution
time on a single owner.

For random pipelined SET, Burst reached 3.29M commands/s compared with
1.01M for Immediate and 5.25M for Shared. A run of four delays handoff
long enough to avoid many migrations, but occasional remote writes still
contend on four partition locks.

## Six-round comparison

The six modes ran sequentially on a shared host. Aggregate utilization
ranged from 22.8% to 100% with a median of 91.5%. Shared samples had
median utilization of 88.0% versus 93.8% for Burst. For split MSET at
depth 16, the median fraction of four worker slots spent runnable and
waiting for CPU was 8.0% for Shared and 15.6% for Burst. This fraction
sums worker run queue delays and divides by four times elapsed wall time.
It excludes time asleep on a lock or in epoll. Placement and scheduling
make the rates sensitive to other work on the host.

Each cell is a median across rounds. Change compares Burst with Shared
using unrounded medians. Wins count rounds where Burst had higher
throughput or lower CPU time or p99 than Shared on the same workload.

## Commands per second

| Workload | Depth | Redis | Redis I/O 4 | Shared | Immediate | Connection | Burst | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 327,244 | 364,274 | 716,499 | 374,745 | 356,059 | 687,808 | -4.0% | 3/6 |
| MSET split | 1 | 321,899 | 299,446 | 771,122 | 627,219 | 799,847 | 746,971 | -3.1% | 2/6 |
| MSET cross | 1 | 329,720 | 418,726 | 684,709 | 710,917 | 866,446 | 619,807 | -9.5% | 1/6 |
| GET | 1 | 348,118 | 326,455 | 823,379 | 694,019 | 769,918 | 636,409 | -22.7% | 2/6 |
| SET | 1 | 288,700 | 277,363 | 796,573 | 370,888 | 706,221 | 716,269 | -10.1% | 3/6 |
| MSET hot | 16 | 1,252,212 | 935,048 | 2,266,855 | 2,110,418 | 2,541,563 | 2,038,734 | -10.1% | 3/6 |
| MSET split | 16 | 1,097,765 | 758,891 | 4,657,081 | 3,654,014 | 5,900,570 | 3,494,113 | -25.0% | 2/6 |
| MSET cross | 16 | 1,341,259 | 518,707 | 2,114,846 | 1,798,976 | 1,964,350 | 1,801,172 | -14.8% | 2/6 |
| GET | 16 | 1,821,195 | 679,548 | 4,624,382 | 5,201,504 | 6,044,682 | 5,501,333 | +19.0% | 3/6 |
| SET | 16 | 1,701,133 | 807,781 | 5,252,867 | 1,008,914 | 5,387,398 | 3,294,351 | -37.3% | 2/6 |

## Server CPU in microseconds per command

| Workload | Depth | Redis | Redis I/O 4 | Shared | Immediate | Connection | Burst | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 2.047 | 8.511 | 2.202 | 1.573 | 1.668 | 2.144 | -2.7% | 3/6 |
| MSET split | 1 | 2.063 | 10.198 | 2.208 | 2.377 | 2.189 | 2.217 | +0.4% | 3/6 |
| MSET cross | 1 | 2.003 | 7.462 | 2.327 | 2.211 | 2.060 | 2.411 | +3.6% | 1/6 |
| GET | 1 | 1.944 | 9.542 | 2.108 | 2.356 | 2.186 | 2.235 | +6.0% | 1/6 |
| SET | 1 | 2.357 | 10.887 | 2.137 | 3.821 | 2.275 | 2.176 | +1.8% | 4/6 |
| MSET hot | 16 | 0.721 | 3.751 | 0.883 | 0.325 | 0.295 | 0.317 | -64.1% | 6/6 |
| MSET split | 16 | 0.813 | 4.504 | 0.521 | 0.335 | 0.333 | 0.332 | -36.3% | 6/6 |
| MSET cross | 16 | 0.676 | 5.870 | 0.861 | 0.777 | 0.819 | 0.831 | -3.5% | 5/6 |
| GET | 16 | 0.507 | 4.674 | 0.301 | 0.272 | 0.282 | 0.288 | -4.5% | 3/6 |
| SET | 16 | 0.560 | 4.170 | 0.288 | 1.821 | 0.352 | 0.385 | +33.6% | 1/6 |

## Worst generator p99 in milliseconds

| Workload | Depth | Redis | Redis I/O 4 | Shared | Immediate | Connection | Burst | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 0.807 | 1.647 | 0.603 | 0.911 | 0.987 | 0.787 | +30.5% | 2/6 |
| MSET split | 1 | 0.779 | 2.479 | 0.339 | 1.127 | 0.471 | 0.471 | +38.9% | 2/6 |
| MSET cross | 1 | 0.851 | 1.311 | 0.939 | 0.723 | 0.295 | 1.207 | +28.5% | 1/6 |
| GET | 1 | 0.687 | 2.031 | 0.551 | 0.875 | 0.751 | 1.091 | +98.0% | 2/6 |
| SET | 1 | 0.935 | 2.635 | 0.647 | 1.631 | 0.899 | 0.743 | +14.8% | 4/6 |
| MSET hot | 16 | 1.907 | 4.535 | 2.667 | 2.475 | 1.427 | 2.675 | +0.3% | 4/6 |
| MSET split | 16 | 2.163 | 7.375 | 1.399 | 2.227 | 1.675 | 2.611 | +86.6% | 2/6 |
| MSET cross | 16 | 1.823 | 9.707 | 2.935 | 4.635 | 3.571 | 4.315 | +47.0% | 1/6 |
| GET | 16 | 1.523 | 7.327 | 2.451 | 2.131 | 1.335 | 1.959 | -20.1% | 4/6 |
| SET | 16 | 1.691 | 6.495 | 1.867 | 3.951 | 1.727 | 2.907 | +55.7% | 2/6 |

## Eight rounds with adjacent pairs

A [follow-up](owners-paired.json) ran Shared and Burst for the same workload
back to back, reversing their order each round. Each sample started a fresh
process. Request counts, warmups, CPU assignments and the tested binary
stayed the same. Median host utilization was 58.2% (30.1–96.3%).
The columns compare Burst with Shared using the same metrics as above.

At depth 16, hot and split MSET both won all eight throughput and CPU
comparisons. Hot-key CPU time fell from 0.966 to 0.233 µs per command.
Split p99 fell from 0.843 to 0.351 ms. In the busier six-mode run,
both workloads also used less CPU in all six rounds, but throughput
and p99 were worse at the median. These two experiments differ in
both timing and host load. They do not establish a general speedup.

The tradeoff was pronounced for random SET at depth 16. Burst lost
all eight throughput comparisons, used 32.5% more CPU per command and
raised median worst-generator p99 from 0.179 to 0.619 ms. At depth 1,
hot and split MSET p99 also rose, from 0.283 to 0.563 ms and from 0.295
to 0.579 ms. Prefer the shared worker mode for mixed workloads unless
a representative benchmark supports switching.

| Workload | Depth | Shared cmd/s | Burst cmd/s | Rate change | Rate wins | CPU change | CPU wins | p99 change | p99 wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 967,091 | 984,638 | +1.8% | 5/8 | +1.5% | 5/8 | +98.9% | 3/8 |
| MSET split | 1 | 934,981 | 950,365 | +1.6% | 2/8 | -8.2% | 3/8 | +96.3% | 1/8 |
| MSET cross | 1 | 765,004 | 831,318 | +8.7% | 5/8 | +8.8% | 2/8 | -11.4% | 4/8 |
| GET | 1 | 809,578 | 884,411 | +9.2% | 7/8 | -8.0% | 5/8 | -67.4% | 6/8 |
| SET | 1 | 826,988 | 873,982 | +5.7% | 6/8 | +2.0% | 4/8 | -55.9% | 4/8 |
| MSET hot | 16 | 2,656,297 | 3,231,700 | +21.7% | 8/8 | -75.8% | 8/8 | -37.4% | 8/8 |
| MSET split | 16 | 5,828,707 | 9,172,338 | +57.4% | 8/8 | -42.3% | 8/8 | -58.4% | 7/8 |
| MSET cross | 16 | 2,853,054 | 2,758,623 | -3.3% | 3/8 | +3.5% | 2/8 | +12.1% | 3/8 |
| GET | 16 | 10,239,698 | 9,816,354 | -4.1% | 3/8 | +7.4% | 2/8 | -10.9% | 3/8 |
| SET | 16 | 10,567,314 | 9,296,035 | -12.0% | 0/8 | +32.5% | 0/8 | +245.8% | 1/8 |

## What is being compared

The [benchmark](../tests/owner_bench.py) rotates six configurations. Redis
OSS 7.2.4 uses one CPU and no persistence. Redis I/O 4 enables
`--io-threads 4 --io-threads-do-reads yes`. Each RattleKV configuration
uses four request threads. The [raw results](owners.json) record both
binary hashes, per-generator latencies, worker execution and runnable
queue times, wall time and host CPU utilization.

| Mode | Socket placement and storage |
|---|---|
| Shared | `RATTLEKV_WORKERS=4` keeps each socket on its accepting loop and locks individual stores for 64 shards. |
| Immediate | `RATTLEKV_OWNERS=4 RATTLEKV_OWNER_STREAK=1` transfers the socket on the first eligible remote command. |
| Connection | The [earlier build](https://github.com/relationalproof/RattleKV/commit/2d97740) carries a four-command streak across separate client reads. |
| Burst | The [revised build](https://github.com/relationalproof/RattleKV/commit/d53a4fb) uses the default `RATTLEKV_OWNERS=4` behavior. Four consecutive visits to a remote owner within a dispatch batch trigger a handoff. |

Owner modes group 64 logical shards into four stores by shard number
modulo four. A loop can reuse the local partition's write lock for
adjacent commands in the same input batch. Remote short runs use the
partition lock directly. GET uses shared locks. A command spanning several
owners takes all required locks in ascending order without moving the
socket. The [implementation guide](../docs/internals.md#experimental-shard-owners)
describes the other read paths and how deferred input and queued replies
move. Grouping changes lock granularity as well as socket placement.
Burst versus Connection isolates the change in how long a streak survives
more closely than Burst versus Shared.

## Workloads and interpretation

Four independent Redis benchmark processes use 16 loopback connections
each. MSET writes four distinct 16-byte keys and four 64-byte values per
command. Each generator uses a different value. Two generators reverse
key order. The harness resets values before each sample and checks for
a complete four-key result from one allowed writer afterward.

- **MSET hot** targets the same keys on shards 0, 16, 32 and 48 from
  every connection. All four keys belong to owner 0.
- **MSET split** assigns each generator a different group of four shards.
  Generator i uses i, i+16, i+32 and i+48. Each group maps to one owner.
- **MSET cross** targets the same four keys on shards 0, 1, 2 and 3 from
  every connection. Every command spans all four owners.
- **GET and SET** independently draw keys from a 10,000-key range with
  64-byte values. The harness preloads and validates the full range,
  resets it after SET warmup and checks every key after measurement.

Each six-mode round starts fresh processes, rotates the starting configuration and
reverses workload order relative to the previous round. Each measurement
has a separate 10% warmup. MSET uses 160,000 commands at depth 1 and
480,000 at depth 16. GET and SET use 320,000 commands per measurement.
Each server request thread is pinned individually starting at CPU 8.
Generators use CPUs 12–15. These are distinct physical cores sharing an
L3 cache on a Ryzen AI Max+ 395. Affinity does not reserve the cores.

Throughput divides total commands by wall time, including starting all
generators and waiting for the last one to exit. Server CPU is summed
thread execution time from Linux schedstat divided by commands. Each
sample uses the largest p99 reported by the four generators. Combining
the latency distributions would require their histograms.

## Reproduce

Build the [standalone server](../README.md#run-locally) and use a fresh
sibling worktree for the earlier connection-based build. Change the CPU
lists to suit the host. Omit `--connection-baseline` to run without that
historical comparison.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py --owners 4
python3 tests/check.py --owners 4 --owner-streak 1
python3 tests/owners.py
git worktree add --detach ../RattleKV-connection 2d97740
(cd ../RattleKV-connection && ./build.sh)
mkdir -p build
cp ../RattleKV-connection/bazel-bin/rattlekv build/rattlekv-connection
python3 tests/owner_bench.py --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --connection-baseline build/rattlekv-connection --output build/owners.json
python3 tests/owner_bench.py --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --paired --rounds 8 --output build/owners-paired.json
```
