# Cross-shard MSET and lock contention

**Updating locked stores in place nearly doubled pipelined throughput.**
With four workers and pipeline depth 16, four-key MSET throughput increased
85.7% across disjoint shard groups and 93.7% on the same four hot keys.
In the longer repeat, the gains were 86.4% and 80.1%. Both cases beat
the previous four-worker build in all 14 rounds. Server CPU time per
command fell 44–52% in the hot case.

The Redis comparison uses the first six rounds. At depth 16 on the hot
keys, the old four-worker build served 1.17M commands/s, Redis OSS 7.2.4
served 1.52M, and the new four-worker build served 2.26M. A single
sharded worker reached 2.88M. All writers to those four keys must still
serialize. Adding workers can hurt when every command needs the same locks.

**Keep sharding optional.** Without pipelining, both cross-shard workloads
improved in the first run and lost throughput in the longer repeat.
The hot-key p99 fell 42.4% in the first run and rose 53.8% in the repeat.
Even the local control lost 16.5% throughput at depth 16 in the repeat.
Median host CPU utilization was 54.8% in the first run and 83.5% in the
repeat. Each run also included a sample where one W4 worker recorded
zero CPU time at the reported precision. All samples are included.

## What changed

Previously, the server moved affected entries and timers into a temporary
store, ran the command and moved the results back, all while holding the
shard locks. Even with one worker, split writes at depth 16 used 0.499 µs
of CPU per command compared with 0.233 µs for the local control. With the
[direct write path](../src/shards.rt) the figures were 0.286 and 0.235 µs.
This isolates a cost that exists even without competing workers.

The new write view uses the same MSET, MSETNX, DEL, SMOVE and set STORE
implementations as the default server. It keeps the complete set of locks
through validation and mutation. Read-only SUNION, SINTER and SDIFF now
release shared locks before encoding the resulting members. The benchmark
below measures MSET. The other commands have correctness coverage.

## Six-round comparison

### MSET commands per second

| Key layout | Depth | Redis | Redis I/O 4 | Old1 | W1 | Old4 | W4 | Change vs Old4 | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| local | 1 | 360,006 | 220,528 | 375,887 | 422,229 | 645,882 | 628,741 | -2.7% | 4/6 |
| split | 1 | 350,528 | 239,868 | 363,778 | 427,356 | 638,144 | 769,821 | +20.6% | 3/6 |
| hot | 1 | 349,824 | 217,111 | 378,285 | 401,714 | 590,690 | 798,882 | +35.2% | 6/6 |
| local | 16 | 1,357,271 | 642,177 | 3,020,529 | 3,098,436 | 4,644,328 | 4,784,133 | +3.0% | 4/6 |
| split | 16 | 1,418,309 | 585,396 | 1,640,549 | 2,611,533 | 2,005,900 | 3,725,801 | +85.7% | 6/6 |
| hot | 16 | 1,517,784 | 632,358 | 1,803,421 | 2,875,308 | 1,166,472 | 2,259,090 | +93.7% | 6/6 |

### Server CPU in microseconds per command

| Key layout | Depth | Redis | Redis I/O 4 | Old1 | W1 | Old4 | W4 | Change vs Old4 | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| local | 1 | 1.811 | 14.036 | 1.529 | 1.359 | 1.987 | 1.702 | -14.3% | 4/6 |
| split | 1 | 1.871 | 12.834 | 1.706 | 1.349 | 2.336 | 1.679 | -28.1% | 6/6 |
| hot | 1 | 1.881 | 14.458 | 1.631 | 1.461 | 2.308 | 1.738 | -24.7% | 6/6 |
| local | 16 | 0.656 | 4.995 | 0.233 | 0.235 | 0.325 | 0.290 | -10.6% | 2/6 |
| split | 16 | 0.623 | 5.503 | 0.499 | 0.286 | 0.797 | 0.405 | -49.2% | 6/6 |
| hot | 16 | 0.581 | 5.106 | 0.457 | 0.264 | 1.019 | 0.573 | -43.7% | 6/6 |

### Worst generator p99 in milliseconds

| Key layout | Depth | Redis | Redis I/O 4 | Old1 | W1 | Old4 | W4 | Change vs Old4 | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| local | 1 | 0.787 | 5.443 | 0.963 | 0.607 | 1.123 | 0.863 | -23.2% | 4/6 |
| split | 1 | 0.671 | 5.243 | 0.999 | 0.739 | 1.103 | 0.855 | -22.5% | 4/6 |
| hot | 1 | 0.779 | 5.615 | 1.051 | 0.851 | 1.263 | 0.727 | -42.4% | 6/6 |
| local | 16 | 1.855 | 8.399 | 1.751 | 1.383 | 2.735 | 2.483 | -9.2% | 3/6 |
| split | 16 | 1.647 | 9.287 | 1.943 | 1.571 | 3.171 | 2.475 | -21.9% | 6/6 |
| hot | 16 | 1.871 | 7.959 | 1.531 | 1.431 | 5.187 | 3.283 | -36.7% | 5/6 |

## Eight-round repeat with four times as many commands

### MSET commands per second

| Key layout | Depth | Old4 | W4 | Change vs Old4 | Wins |
|---|---:|---:|---:|---:|---:|
| local | 1 | 698,830 | 744,802 | +6.6% | 4/8 |
| split | 1 | 761,060 | 676,185 | -11.2% | 4/8 |
| hot | 1 | 722,799 | 661,973 | -8.4% | 4/8 |
| local | 16 | 6,604,047 | 5,513,580 | -16.5% | 3/8 |
| split | 16 | 2,301,503 | 4,289,639 | +86.4% | 8/8 |
| hot | 16 | 1,207,035 | 2,173,324 | +80.1% | 8/8 |

### Server CPU in microseconds per command

| Key layout | Depth | Old4 | W4 | Change vs Old4 | Wins |
|---|---:|---:|---:|---:|---:|
| local | 1 | 2.172 | 2.147 | -1.1% | 4/8 |
| split | 1 | 2.498 | 2.228 | -10.8% | 5/8 |
| hot | 1 | 2.539 | 2.255 | -11.2% | 5/8 |
| local | 16 | 0.358 | 0.390 | +8.9% | 2/8 |
| split | 16 | 0.951 | 0.515 | -45.8% | 8/8 |
| hot | 16 | 1.697 | 0.812 | -52.2% | 8/8 |

### Worst generator p99 in milliseconds

| Key layout | Depth | Old4 | W4 | Change vs Old4 | Wins |
|---|---:|---:|---:|---:|---:|
| local | 1 | 0.903 | 0.707 | -21.7% | 5/8 |
| split | 1 | 0.727 | 0.619 | -14.9% | 5/8 |
| hot | 1 | 0.691 | 1.063 | +53.8% | 3/8 |
| local | 16 | 0.979 | 1.331 | +36.0% | 2/8 |
| split | 16 | 2.343 | 1.823 | -22.2% | 4/8 |
| hot | 16 | 3.551 | 3.527 | -0.7% | 4/8 |

## Scheduler delay on the hot keys

A [third run](shard-writes-hot.json) alternated the four-worker builds
for 12 more rounds on the same four hot keys. Request counts matched
the longer repeat. Median host utilization was 92.2%. While the first
two runs recorded thread execution time, this run also recorded time
spent runnable but waiting for CPU. This excludes time sleeping in epoll
or blocked on a lock. The wait columns divide the sum of the four worker
delays by four times elapsed wall time.

| Depth | Old4 commands/s | W4 commands/s | Old4 p99 ms | W4 p99 ms | Old4 wait | W4 wait | W4 throughput wins |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 520,854 | 657,653 | 1.303 | 0.899 | 18.2% | 14.9% | 9/12 |
| 16 | 993,987 | 1,972,781 | 5.359 | 3.703 | 14.4% | 15.4% | 12/12 |

At depth 1 the Spearman rank correlation between wait fraction and p99
was 0.88 across 24 samples. Within paired rounds, the changes in wait
and p99 had the same sign in 10 of 12 cases. This is consistent with
sensitivity to CPU scheduling. The previous repeat lacked run queue
measurements, so its p99 regression remains unexplained. At depth 16
the correlation was 0.42. The new build used less CPU per command and
had higher throughput in all 12 rounds at this depth.

## Workloads and measurements

Four separate Redis 7.2.4 benchmark processes each drive 16 connections on
localhost. Every request is one MSET with four distinct 16-byte keys and
four 64-byte values. Keys are fixed within each generator. Each process
writes a different byte repeated 64 times. Two generators reverse key order.
The [harness](../tests/shard_writes.py) seeds a sentinel before every sample
and checks that all four values come from a single allowed writer afterward.

- **local** gives each generator its own four keys on one shard. This is
  the control because the old implementation already bypassed the temporary
  store for single-shard commands.
- **split** gives each generator a disjoint group of four shards, one key
  per shard. Connections from a generator can still land on different
  server workers and contend with one another.
- **hot** has all 64 clients update the same four keys on four shards.

The [six-round run](shard-writes.json) rotates six server configurations.
Old1 and Old4 are the [previous server](https://github.com/relationalproof/RattleKV/commit/fba9be3)
with one and four workers. W1 and W4 use the [in-place updates](https://github.com/relationalproof/RattleKV/commit/75a0b88)
with the same worker counts. Even the single-worker configurations use
64 shards. Redis runs with persistence disabled. Redis I/O 4 adds
`--io-threads 4 --io-threads-do-reads yes`. Each server request thread
has a separate CPU affinity, starting at CPU 8. Generators use CPUs 12–15.
These are eight physical cores sharing an L3 cache on a Ryzen AI Max+ 395.

Each configuration gets a fresh process per round. The order of the six
cases reverses every round. At depths 1 and 16 the first run measures
120,000 and 240,000 commands respectively after a separate 10% warmup.
The [eight-round repeat](shard-writes-repeat.json) alternates Old4 and W4
and quadruples both measured and warmup request counts.

Throughput divides total commands by elapsed wall time from generator
launch to the last exit. CPU time sums Linux thread execution time from
`/proc/<pid>/task/*/schedstat` across the server, divided by commands.
For latency, each sample takes the largest p99 reported by any of the four
generators. The tables show medians, with percentage changes computed from
unrounded medians. Wins count rounds where W4 had higher throughput or
lower CPU time or p99 than Old4 in the corresponding case.

The [cross-worker tests](../tests/shards.py) separately verify that two
epoll loops serve readers and writers. They race MSET with MGET, MSETNX
with DEL, and SMOVE with EXISTS and set algebra. Those tests include
colliding keys, repeated keys, destination aliases and TTL preservation
after an error. The AnTT proofs cover individual storage operations.
Concurrency and command-level atomicity rely on tests.

## Reproduce

Use an available set of eight physical cores. The commands assume the
[usual Rattle checkout](../README.md#run-locally) and a fresh worktree path.

```sh
./build.sh
./build-redis.sh
git worktree add --detach ../RattleKV-fba9be3 fba9be3
(cd ../RattleKV-fba9be3 && ./build.sh)
mkdir -p build
cp ../RattleKV-fba9be3/bazel-bin/rattlekv build/rattlekv-fba9be3
python3 tests/check.py --workers 4
python3 tests/shards.py
python3 tests/shard_writes.py --baseline build/rattlekv-fba9be3 \
    --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 --output build/writes.json
python3 tests/shard_writes.py --baseline build/rattlekv-fba9be3 \
    --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 --paired --rounds 8 \
    --scale 4 --output build/writes-repeat.json
python3 tests/shard_writes.py --baseline build/rattlekv-fba9be3 \
    --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 --paired --rounds 12 \
    --hot-only --scale 4 --output build/writes-hot.json
```
