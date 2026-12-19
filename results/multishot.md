# Multishot receive with provided buffers

**Keep multishot opt-in.** It reduced main-thread CPU time per
unpipelined RPOP by 3.2% and 6.9% versus single-shot io_uring. It used
less CPU in 13 of 16 paired trials. The throughput comparison was
mixed, with eight wins, one tie and seven losses. At pipeline depth
16, single-shot io_uring had higher median throughput in both runs.

Against Redis OSS 7.2.4, multishot won 10 of 16 unpipelined rounds and
all 16 pipelined rounds. Against the standalone epoll server, it won
10 of 16 unpipelined rounds and only 5 of 16 pipelined rounds. The
results do not justify changing the default server.

## CPUs 10 and 12

In the [first eight rounds](multishot.json) without pipelining, multishot
served 0.4% fewer requests per second than single-shot io_uring. Its
median p99 rose from 355 to 387 µs. It led Redis by 11.1% and the
standalone server by 10.7%. At depth 16 it trailed single-shot by
1.8% and led Redis by 81.4%. Aggregate host utilization ranged from
35% to 98%.

| Depth | Server | Requests/s | p99 µs | CPU µs/op | System µs/op | Instructions/op | Run queue µs/op |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | Redis | 178,657 | 555 | 3.005 | 2.175 | 7,317.8 | 0.513 |
| 1 | RattleKV | 179,244 | 419 | 2.614 | 2.300 | 828.9 | 0.428 |
| 1 | Uring | 199,207 | 355 | 2.534 | 2.200 | 1,549.6 | 0.269 |
| 1 | Multishot | 198,425 | 387 | 2.453 | 2.125 | 1,579.5 | 0.272 |
| 16 | Redis | 1,339,006 | 835 | 0.588 | 0.164 | 4,737.0 | 0.017 |
| 16 | RattleKV | 2,602,701 | 383 | 0.202 | 0.156 | 620.9 | 0.026 |
| 16 | Uring | 2,473,402 | 491 | 0.214 | 0.164 | 664.9 | 0.036 |
| 16 | Multishot | 2,428,458 | 507 | 0.214 | 0.156 | 667.4 | 0.031 |

## CPUs 9 and 14

In the [repeat](multishot-repeat.json) without pipelining, multishot
led single-shot by 6.0%, winning four rounds. The median of the eight
within-round differences was +1.4%. Its median p99 fell from 55 to
51 µs. It trailed Redis by 2.3% and led the standalone server by 1.8%.
At depth 16 it trailed single-shot by 4.7% and led Redis by 76.1%.
Aggregate host utilization ranged from 10% to 86%.

| Depth | Server | Requests/s | p99 µs | CPU µs/op | System µs/op | Instructions/op | Run queue µs/op |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | Redis | 300,534 | 67 | 2.064 | 1.525 | 7,457.3 | 0.016 |
| 1 | RattleKV | 288,204 | 47 | 1.720 | 1.550 | 832.3 | 0.010 |
| 1 | Uring | 276,827 | 55 | 1.849 | 1.650 | 1,588.3 | 0.010 |
| 1 | Multishot | 293,535 | 51 | 1.721 | 1.525 | 1,621.0 | 0.026 |
| 16 | Redis | 2,415,404 | 203 | 0.357 | 0.109 | 4,769.8 | 0.000 |
| 16 | RattleKV | 4,310,986 | 55 | 0.129 | 0.102 | 621.1 | 0.001 |
| 16 | Uring | 4,461,284 | 47 | 0.132 | 0.109 | 666.8 | 0.000 |
| 16 | Multishot | 4,253,666 | 55 | 0.133 | 0.109 | 669.0 | 0.001 |

## What changed

The [experimental driver](../experiments/uring/README.md) still accepts
one connection at a time. A single-shot connection alternates receives
and sends. In multishot mode the driver supplies four 16 KiB buffers
per connection. A receive stays armed across multiple completions and
can fill the next buffers while a send is pending. Commands from these
buffers wait until the earlier replies drain.

Both io_uring modes reserve 64 KiB of input space per slot. Multishot
also uses per-slot buffer ring metadata and a larger completion queue.
It still handles receive and send completions and recycles selected
buffers. The experiment compares the complete modes. It cannot isolate
the cost of any one of those changes.

The [stress test](../tests/multishot.py) confirms an actual ENOBUFS
completion while a slow reader withholds reads on 16 MiB of replies.
It verifies that an independent connection can read, a queued SET
remains invisible until the earlier replies drain, and all replies are
ordered after a half-close. It then triggers 32 protocol-error closes
with the receive side still open, checks for cancellation completion
and fills all 512 connection slots again.

## Method

The [RPOP harness](../tests/rpop_bench.py) starts fresh servers each
round. Redis is Redis OSS 7.2.4 with jemalloc and persistence disabled.
RattleKV is the standalone epoll server with the default four probes.
Uring and Multishot are two modes of the same executable. The raw files
record SHA-256 hashes for all binaries. All four take turns on one
logical CPU. The order rotates every round and reverses direction after
four rounds. One redis-benchmark process runs on a different physical
core with 16 persistent loopback connections.

Each pass preloads one list with 64-byte values. A warmup removes 20%
of the measured count. The harness verifies every remaining value,
measures 200,000 scalar RPOPs at depth 1 or 640,000 at depth 16 and
checks for key deletion. The tables give medians of eight trials.
Differences compare median rates and wins count strictly faster rounds.
At depth 16 p99 measures time to the first readable event in a batch.

CPU time, run queue delay and perf instruction counters cover the
server's main thread. They exclude work done elsewhere in the kernel
or on other threads. System time uses 100 Hz counters, so small
differences have limited precision. This shared AMD Ryzen AI Max+ 395
ran Linux 7.2.15 with liburing 2.15. Compare modes within each CPU
pair. The runs are sequential and host load changes between samples.

## Reproduce

Follow the [build instructions](../experiments/uring/README.md). The
benchmark requires Linux perf with access to user instructions. Use
distinct physical cores for the server and client. Run from the
repository root.

```sh
unset RATTLEKV_POLL_BUDGET RATTLEKV_URING_TRACE
./experiments/uring/build.sh
./build-redis.sh
python3 tests/check.py --server Multishot
python3 tests/multishot.py
python3 tests/check.py --server Uring
python3 tests/check.py
python3 tests/rpop_bench.py --multishot --server-cpu 10 --client-cpu 12 \
  --rounds 8 --output build/multishot.json
python3 tests/rpop_bench.py --multishot --server-cpu 9 --client-cpu 14 \
  --rounds 8 --output build/multishot-repeat.json
```
