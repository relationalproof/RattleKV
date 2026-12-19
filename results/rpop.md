# RPOP on loopback TCP

**The largest measured phase was flushing the reply.** Without a
pipeline the default server spent a median 1.57 µs in flush and 0.18 µs
consuming the request in a separate diagnostic run. Sending 16 replies
together took 1.62 µs. This helps explain why a faster command handler
alone has a limited effect on short requests.

RattleKV now routes list commands immediately after GET and SET. LPOP
and RPOP check the shared three-byte suffix, select the end by the first
byte and pop directly for a scalar request. The counted form retains its
array header and bounded loop. The [storage contracts](../src/kv.rt) and
default polling policy are unchanged.

Against the previous build, this reduced retired user instructions per
RPOP by about 30% without pipelining and 36% at depth 16. The new build
used fewer instructions in every paired round. Median total server CPU
time fell by 1.5–3.7% at depth 1 and 2.8–5.5% at depth 16. The effect on
throughput relative to the previous build was mixed.

## First run

The [first nine rounds](rpop.json) used CPU 9 for the server and CPU 14
for the client. Baseline is `34d6523` and RattleKV is `1a347cb`. At depth
1 the new build led Redis 7.2.4 by 6.9% on median throughput and won
five rounds. It trailed Baseline by 3.9% and won four rounds. At depth
16 it led Redis by 107.2% and Baseline by 0.3%.

| Depth | Server | Requests/s | p99 µs | Instructions/op | User µs/op | System µs/op | CPU µs/op | Run queue µs/op |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | Redis | 155,280 | 1167 | 7,288.9 | 0.550 | 1.500 | 2.149 | 3.158 |
| 1 | Baseline | 172,712 | 1175 | 1,168.8 | 0.250 | 1.700 | 1.941 | 2.718 |
| 1 | RattleKV | 165,975 | 1175 | 816.3 | 0.200 | 1.750 | 1.911 | 2.872 |
| 16 | Redis | 1,064,892 | 2399 | 4,804.6 | 0.266 | 0.109 | 0.353 | 0.501 |
| 16 | Baseline | 2,199,313 | 1143 | 970.8 | 0.047 | 0.109 | 0.147 | 0.238 |
| 16 | RattleKV | 2,206,896 | 1143 | 619.0 | 0.031 | 0.109 | 0.143 | 0.228 |

At depth 1, the new server spent 2.87 µs per request waiting for a CPU
while runnable. This exceeded its 1.91 µs of CPU execution. All three
servers had a p99 near 1.17 ms. Host utilization ranged from 6% to 71%.

## Repeat on a second pair of cores

The [repeat](rpop-repeat.json) used CPU 10 for the server and CPU 12
for the client. Host utilization ranged from 9% to 54%. Run queue delay
dropped sharply. System time still dominated server CPU for RattleKV at
depth 1. It includes the network stack and other kernel work.

| Depth | Server | Requests/s | p99 µs | Instructions/op | User µs/op | System µs/op | CPU µs/op | Run queue µs/op |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | Redis | 316,957 | 55 | 7,443.3 | 0.600 | 1.450 | 1.987 | 0.022 |
| 1 | Baseline | 318,471 | 47 | 1,176.0 | 0.150 | 1.500 | 1.626 | 0.023 |
| 1 | RattleKV | 336,134 | 39 | 824.7 | 0.200 | 1.450 | 1.566 | 0.018 |
| 16 | Redis | 2,433,460 | 199 | 4,736.3 | 0.250 | 0.109 | 0.356 | 0.001 |
| 16 | Baseline | 4,637,682 | 63 | 971.5 | 0.031 | 0.094 | 0.131 | 0.000 |
| 16 | RattleKV | 4,604,316 | 47 | 619.7 | 0.031 | 0.094 | 0.123 | 0.000 |

Without pipelining, the new build led Redis by about 6% and Baseline
by 5.5% on median throughput, yet beat each in only three rounds. Taking
the median of the nine within-round changes instead gives −1.5% against
Redis and −0.3% against Baseline. At depth 16 it led Redis by 89.2%
and trailed Baseline by 0.7%. It beat Redis in all 18 pipelined rounds
across both runs. There is no consistent unpipelined throughput win.

## Where the time goes

The [diagnostic build](../tests/rpop_probe.py) applies a [timing patch](../tests/rpop-timers.patch)
to a disposable copy. It samples the first client on every 127th event
loop turn. These [three rounds](rpop-probe.json) ran separately from the
throughput tests. Each cell reports the median of three per-run medians
or, for epoll calls, the median of the three ratios.

| Depth | Budget | epoll calls/event | Wait ns | Read ns | Consume ns | Flush ns | Clock ns |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | 0 | 0.98 | 1292 | 200 | 190 | 1593 | 20 |
| 1 | 4 | 2.22 | 1313 | 200 | 181 | 1572 | 20 |
| 1 | auto | 18.40 | 902 | 200 | 70 | 1513 | 20 |
| 16 | 0 | 0.77 | 551 | 221 | 521 | 1703 | 20 |
| 16 | 4 | 2.18 | 571 | 211 | 451 | 1618.5 | 20 |
| 16 | auto | 9.99 | 1087 | 220 | 476 | 1653 | 20 |

With the default budget of four probes, the median flush took 1,572 ns
for one reply and 1,618.5 ns for 16 replies. A batch amortized almost
the same elapsed time across 16 commands. Reading the request took
200 ns and consuming it took 181 ns at depth 1. Even removing the full
command cost would leave most of the socket work in place.

Wait covers the deadline check and the whole epoll wait loop, including
sleep. The epoll call count includes empty probes. One call can return
multiple ready descriptors. Read, consume and flush cover a single
client with exactly one full request batch in the read buffer. Consume
includes RESP parsing, list mutation and response encoding. Flush
includes the socket write and output buffer cleanup. Clock is the
observed interval between adjacent timer reads. The timings include
scheduling and measurement overhead. They cannot isolate kernel functions
or be summed to estimate CPU time. Only the uninstrumented runs measure
throughput.

## Method

Each round starts three fresh servers on one physical core. Server order
rotates, reversing after each three rounds. A single redis-benchmark
process on another physical core uses 16 persistent TCP connections over
loopback. Redis OSS 7.2.4 uses jemalloc with persistence disabled. Both
optimized RattleKV binaries use the default polling budget.

Before each pass, LPUSH preloads identical 64-byte values into one list
at depth 32. An RPOP warmup removes 20% of the measured count. The
harness reads back every remaining element in chunks of 512. It then
times 200,000 scalar pops at depth 1 or 640,000 at depth 16 and checks
that the key is gone. The [test suite](../tests/check.py) separately
checks FIFO order with distinct binary elements, every ASCII casing of
LPOP and RPOP, and single-byte substitutions.

The tables report medians of nine runs. The p99 values are medians of
client percentiles. At depth 16 these measure time to the first readable
event in a batch. Linux perf counts retired user instructions on the
server's main thread. User and system CPU times come from the same
thread's stat file at clock-tick resolution. Total CPU time and time
runnable but waiting for a CPU come from schedstat. The medians of the
components need not add up to the median total. Counters include client
connection setup and teardown. Background Redis threads are excluded.

## Reproduce

Build the [prerequisites](../README.md). The [throughput harness](../tests/rpop_bench.py)
requires Linux perf with access to the server's user instruction counter.
The timing probe requires Git and builds its own temporary Bazel target.
Choose two distinct physical cores per run.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
old=$(mktemp -d)
git archive 34d6523 | tar -x -C "$old"
RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/build.sh"
base="$old/bazel-bin/rattlekv"
python3 tests/rpop_bench.py --baseline "$base" --server-cpu 9 --client-cpu 14 \
  --rounds 9 --output build/rpop.json
python3 tests/rpop_probe.py --server-cpu 9 --client-cpu 14 --rounds 3 \
  --output build/rpop-probe.json
python3 tests/rpop_bench.py --baseline "$base" --server-cpu 10 --client-cpu 12 \
  --rounds 9 --output build/rpop-repeat.json
```
