# Profiling GET after adding hashes

The earlier [string benchmarks](README.md#string-performance-after-adding-hashes)
showed drops of 4.6% and 7.1% in unpipelined GET throughput after adding
hash support. To investigate, we measured GET on its own, then repeated
the original SET and GET workload. The results below are specific to
this host and workload.

## GET in isolation

The [eight rounds of raw samples](get-profile.json) compare Redis OSS
7.2.4 with three RattleKV builds using the default four probes per burst.
`46ecee3` supports strings only. `b710079` adds hashes. RattleKV in the
table is the optimized build at `c950c13`. Aggregate host utilization
ranged from 9% to 39%.

| Depth | Server | GET/s | p99 (µs) | CPU µs/GET | Voluntary switches/1k | User instructions/GET |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis | 333,196 | 39 | 1.938 | 134.3 | 5938.1 |
| 1 | 46ecee3 | 325,468 | 39 | 1.637 | 362.3 | 795.5 |
| 1 | b710079 | 321,938 | 39 | 1.650 | 370.8 | 800.7 |
| 1 | RattleKV | 326,399 | 39 | 1.625 | 376.3 | 705.8 |
| 16 | Redis | 3,172,088 | 111 | 0.260 | 0.1 | 3177.7 |
| 16 | 46ecee3 | 4,366,833 | 39 | 0.140 | 23.9 | 573.0 |
| 16 | b710079 | 4,347,826 | 43 | 0.140 | 24.5 | 578.1 |
| 16 | RattleKV | 4,324,329 | 47 | 0.135 | 25.6 | 503.7 |

Without pipelining, the optimized build executed **11.8% fewer user
instructions per GET** than `b710079`. Its GET rate increased 1.4%,
winning six of eight rounds. It was within 0.3% of the string-only
build. Redis led in seven rounds, with a 2.0% throughput gap and equal
median p99. RattleKV used 16.1% less server CPU per GET.

At depth 16, instruction count fell 12.9% against `b710079` while
throughput was 0.5% lower. RattleKV exceeded Redis by 36.3% in median
throughput and won all eight rounds. Reducing user instructions gave
much smaller changes in end-to-end throughput, which also includes
the client, kernel and scheduling.

## Original workload without perf

The [four-round repeat](get-mixed.json) runs SET and GET in separate
passes on the same instance. Previous is `b710079`. Default and Adaptive
use the same optimized binary. CPU time in this table covers both commands.

| Depth | Build and mode | SET/s | GET/s | CPU µs/cmd | SET p99 (µs) | GET p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis 7.2.4 | 348,129 | 348,584 | 1.844 | 39 | 39 |
| 1 | Previous | 334,416 | 339,134 | 1.456 | 39 | 39 |
| 1 | Default | 338,410 | 339,856 | 1.425 | 35 | 39 |
| 1 | Adaptive | 353,202 | 357,622 | 1.913 | 31 | 31 |
| 16 | Redis 7.2.4 | 2,779,720 | 3,289,509 | 0.281 | 123 | 103 |
| 16 | Previous | 4,509,726 | 4,489,479 | 0.125 | 43 | 51 |
| 16 | Default | 4,519,826 | 4,509,726 | 0.121 | 39 | 39 |
| 16 | Adaptive | 4,700,411 | 4,672,897 | 0.155 | 39 | 39 |

At depth 1, default GET throughput increased 0.2% against the previous
build, with three wins in four rounds. Adaptive polling led Redis in
all four rounds by a median rate difference of 2.6% on GET and 1.5% on
SET. Its combined CPU cost per command was 34.2% higher than default and
3.7% higher than Redis. At depth 16, default mode exceeded Redis by
37.1% on GET and 62.6% on SET. Host utilization ranged from 6% to 27%.

Both experiments show lower CPU use and small rate changes
between RattleKV builds. The original 4.6–7.1% drop did not recur in
the isolated comparison. These shared-host runs do not establish how
much of that earlier drop came from typed storage or scheduling.

## Polling and wakeups at depth 1

The [polling comparison](get-poll.json) runs GET alone without perf.
Every RattleKV row uses the same executable. RattleKV uses four probes
during bursts, poll-8 allows eight, and poll-auto adapts up to 128.

| Depth | Server | GET/s | p99 (µs) | CPU µs/GET | Voluntary switches/1k |
|---:|---|---:|---:|---:|---:|
| 1 | Redis | 344,684 | 39 | 1.850 | 159.9 |
| 1 | poll-8 | 338,124 | 39 | 1.500 | 525.5 |
| 1 | poll-auto | 349,860 | 39 | 1.962 | 50.5 |
| 1 | RattleKV | 337,555 | 39 | 1.450 | 543.8 |

Increasing the budget to eight improved median throughput by only 0.2%
over default and raised CPU cost by 3.4%. Both modes won four of the
eight rounds against each other. The default stays at four.

Adaptive polling reduced voluntary context switches by 90.7% relative
to default. It increased throughput by 3.6% at a CPU cost of 35.3% more
per GET. Against Redis, adaptive throughput was 1.5% higher with five
wins in eight rounds and 6.1% higher CPU cost. All four candidates had
a median p99 of 39 µs. Host utilization ranged from 6% to 24%. The small
margins and overlapping results limit any claim of a consistent lead
without pipelining.

## What changed

A sampling profile of the earlier builds put the key lookup and vector
appends for replies among the busiest user functions. In the initial
1.2 million GET trials the string-only server used 787 user instructions
per request and the first hash-capable server used 791. This small
difference did not explain the [earlier throughput drops](README.md#repeat-without-pipelining).
We kept the verified keyspace and changed three parts of the request path.

- `61c084e` indexes clients by socket descriptor to remove a hash lookup
  per epoll event. The vector retains space up to its highest slot.
- `75d6f81` appends a complete RESP2 bulk reply in one vector operation
  for payloads up to 128 bytes. This trades a small stack copy for fewer
  vector edits. Larger payloads still copy straight to the output buffer.
- `c950c13` compares the three ASCII bytes of GET and SET inline after a
  length check. Every command still goes through the normal parser and
  expiry handling.

## Method

All servers ran sequentially on CPU 9 of a shared AMD Ryzen AI Max+ 395.
One load generator on CPU 14 used 16 TCP loopback connections. Each
candidate started first equally often. Persistence was disabled. The
working set contained 10,000 preloaded string keys with 64-byte values
and no expiry. The client selected keys at random. Each command had a
20% warmup, followed by 400,000 operations at depth 1 or 2,000,000 at
depth 16. The harness checked all 10,000 values after each timed case.

Each column reports a median across rounds. Linux perf counted retired
user instructions in the server's main thread during the GET client
process, including setup and teardown. Kernel work and client instructions
are excluded. Server CPU time comes from user and system ticks in
`/proc`. Voluntary context switches count times the main thread yielded,
including blocking waits. At depth 16 redis-benchmark measures latency
to the first readable event in a batch. It does not time receipt of
the last reply.

## Reproduce

Follow the [build requirements](../README.md) and select two logical CPUs
on different physical cores. The [GET harness](../tests/get_bench.py)
accepts multiple baseline executables. Omit `--perf` if the host does not
allow user instruction counts.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
old=$(mktemp -d)
for rev in 46ecee3 b710079; do
  mkdir "$old/src-$rev"
  git archive "$rev" | tar -x -C "$old/src-$rev"
  RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/src-$rev/build.sh"
  cp "$old/src-$rev/bazel-bin/rattlekv" "$old/$rev"
done
python3 tests/get_bench.py --server-cpu 9 --client-cpu 14 --perf \
  --baseline "$old/46ecee3" --baseline "$old/b710079" \
  --rounds 8 --pipelines 1 16 --output build/get-profile.json
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --baseline "$old/b710079" \
  --compare-auto --rounds 4 --pipelines 1 16 --output build/get-mixed.json
python3 tests/get_bench.py --server-cpu 9 --client-cpu 14 --poll-budgets 8 auto \
  --rounds 8 --pipelines 1 --output build/get-poll.json
```
