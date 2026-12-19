# FIFO lists vs Redis 7.2.4

The [follow-up RPOP profile](rpop.md) measures the cost of socket I/O
and compares the updated list dispatcher with this implementation.

The [six-round benchmark](lists.json) pushes to the head with LPUSH
and drains from the tail with RPOP. These are separate passes over one
list. Each row reports median throughput and latency. Wins count rounds
where RattleKV served more requests per second than Redis.

| Depth | Command | Redis/s | RattleKV/s | Difference | Wins | Redis p99 (µs) | RattleKV p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | LPUSH | 278,385 | 289,612 | +4.0% | 2/6 | 59 | 47 |
| 1 | RPOP | 285,505 | 256,985 | -10.0% | 3/6 | 63 | 51 |
| 16 | LPUSH | 2,344,606 | 3,363,834 | +43.5% | 5/6 | 255 | 131 |
| 16 | RPOP | 2,281,821 | 3,844,156 | +68.5% | 6/6 | 259 | 87 |

At depth 16, RattleKV led by 43.5% for LPUSH and 68.5% for RPOP. At
depth 1, both commands had mixed results. LPUSH won only two rounds
despite its higher median. RPOP won three rounds, with a 10.0% lower
median rate. Median server CPU time per RPOP was 1.78 µs on RattleKV
and 2.13 µs on Redis. Aggregate host utilization varied from 15% to
95%, and the servers ran sequentially. Those measurements alone do
not isolate the effect of list extraction on end-to-end throughput.

## Unpipelined repeat

We repeated depth 1 with [six more rounds](list-poll.json) including
adaptive polling and voluntary context switch counts. The RattleKV and
Auto rows use the same binary with the default budget of four probes
and `RATTLEKV_POLL_BUDGET=auto`, respectively.

| Command | Server | Requests/s | Server CPU µs/op | Voluntary switches/1k | p99 (µs) |
|---|---|---:|---:|---:|---:|
| LPUSH | Redis | 163,443 | 2.094 | 105.4 | 1171 |
| LPUSH | RattleKV | 162,936 | 1.969 | 393.4 | 1175 |
| LPUSH | Auto | 184,122 | 2.094 | 70.5 | 1183 |
| RPOP | Redis | 157,962 | 2.188 | 120.7 | 1175 |
| RPOP | RattleKV | 164,796 | 2.000 | 374.3 | 1167 |
| RPOP | Auto | 167,490 | 2.062 | 49.1 | 1175 |

In this repeat, default RPOP led Redis by 4.3% and won four of six
rounds. Adaptive polling reduced voluntary switches and led Redis by
6.0% but used more CPU than default. Both servers had much higher p99
latencies than in the first experiment, around 1.17 ms. Host utilization
ranged from 11% to 74%. The direction of the default RPOP gap changed
without a server code change. These runs do not support a stable
unpipelined speed ranking.

## Method

RattleKV used the optimized binary at `57e76c0`. Redis OSS 7.2.4 used
jemalloc and its default optimization. Persistence was disabled. On a
shared AMD Ryzen AI Max+ 395 the servers took turns on CPU 9, rotating
the starting server. A redis-benchmark process ran on CPU 14 with 16
persistent loopback connections. Each timed pass used 160,000 requests
at depth 1 or 640,000 at depth 16 after warming up both commands with
20% of that count.

Each LPUSH stored one identical 64-byte value on a single key. The
[harness](../tests/list_bench.py) checks every stored value with LRANGE
in batches of 512 outside the timed interval. RPOP then drains the list.
The harness verifies the length and key deletion after the final pop.
The [differential suite](../tests/lists.py) separately checks order with
changing binary values. For pipelines redis-benchmark measures latency to
the first readable event in a batch, excluding the wait for later replies.

## Reproduce

Follow the [build requirements](../README.md) and choose two logical CPUs
on distinct physical cores. Run from the repository root.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
python3 tests/list_bench.py --server-cpu 9 --client-cpu 14 \
  --rounds 6 --output build/lists.json
python3 tests/list_bench.py --server-cpu 9 --client-cpu 14 --depth-one \
  --compare-auto --rounds 6 --output build/list-poll.json
```
