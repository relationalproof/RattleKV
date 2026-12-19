# RPOP with io_uring and epoll

**Keep the standalone epoll server as the default.** With no pipeline,
io_uring won 8 of 16 rounds against it and 8 of 16 against Redis 7.2.4.
The direction of the throughput and p99 differences changed between
two CPU pairs. At depth 16 io_uring beat Redis in every round and the
standalone server in 9 of 16.

The [multishot follow-up](multishot.md) compares the original single-shot
receive design with provided buffers in the same executable.

The [experimental build](../experiments/uring/README.md) shares command
and storage code with RattleKV. Four servers took turns.

- **Redis** is Redis OSS 7.2.4 with jemalloc and persistence disabled.
- **RattleKV** is the normal optimized epoll binary.
- **JoinedEpoll** uses the same epoll function in the experimental binary.
- **Uring** runs that binary with a liburing event loop and callbacks
  into Rattle. It permits one outstanding operation per client.

The two experimental rows use the same file, verified by its SHA-256
in the raw samples. Comparing them reduces the effect of the different
build and linking process. It still includes the cost of the C bridge
and different buffer and scheduling decisions. These are measurements
of the implementations as a whole.

## CPUs 10 and 12

In the [first eight rounds](uring.json), io_uring trailed the standalone
server by 5.7% at depth 1 and used 13.0% more main-thread CPU per request.
Against JoinedEpoll it led by 2.5% and won five rounds. At depth 16 it
led the standalone build by 3.3% and trailed JoinedEpoll by 5.0%. It won
four rounds against each. Aggregate host utilization ranged from 12% to 99%.

| Depth | Server | Requests/s | p99 µs | CPU µs/op | System µs/op | Instructions/op | Run queue µs/op |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | Redis | 222,487 | 119 | 2.621 | 1.975 | 7,221.7 | 0.093 |
| 1 | RattleKV | 234,715 | 75 | 2.018 | 1.775 | 829.3 | 0.100 |
| 1 | JoinedEpoll | 215,871 | 159 | 2.272 | 2.000 | 855.6 | 0.198 |
| 1 | Uring | 221,347 | 119 | 2.279 | 2.000 | 1,512.8 | 0.173 |
| 16 | Redis | 1,551,267 | 611 | 0.533 | 0.125 | 4,804.8 | 0.009 |
| 16 | RattleKV | 2,978,355 | 159 | 0.177 | 0.125 | 620.9 | 0.008 |
| 16 | JoinedEpoll | 3,240,527 | 119 | 0.173 | 0.125 | 620.8 | 0.007 |
| 16 | Uring | 3,078,056 | 123 | 0.167 | 0.125 | 663.3 | 0.006 |

## CPUs 9 and 14

In [eight more rounds](uring-repeat.json), io_uring led the standalone
server by 8.1% at depth 1, with similar main-thread CPU cost. It won
six rounds against the standalone server and seven against JoinedEpoll.
Its median rate exceeded Redis by 1.3% but it beat Redis in only three
rounds. The median within-round difference against Redis was −3.7%.

At depth 16 io_uring led the standalone server by 22.7% and JoinedEpoll
by 11.2%, with five wins against each. Aggregate host utilization ranged
from 20% to 92%.

| Depth | Server | Requests/s | p99 µs | CPU µs/op | System µs/op | Instructions/op | Run queue µs/op |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | Redis | 249,998 | 99 | 2.328 | 1.675 | 7,318.5 | 0.093 |
| 1 | RattleKV | 234,203 | 135 | 1.974 | 1.775 | 831.3 | 0.152 |
| 1 | JoinedEpoll | 229,709 | 103 | 2.058 | 1.825 | 853.8 | 0.121 |
| 1 | Uring | 253,233 | 63 | 1.971 | 1.775 | 1,534.3 | 0.064 |
| 16 | Redis | 2,040,286 | 355 | 0.412 | 0.125 | 4,736.6 | 0.003 |
| 16 | RattleKV | 2,843,184 | 207 | 0.177 | 0.141 | 621.0 | 0.014 |
| 16 | JoinedEpoll | 3,137,255 | 183 | 0.159 | 0.117 | 621.4 | 0.011 |
| 16 | Uring | 3,487,507 | 147 | 0.149 | 0.117 | 663.8 | 0.008 |

## Interpretation

The same-binary comparison favors io_uring for unpipelined throughput
in 12 of 16 rounds. However it took about 1,500 user instructions per
request versus about 850 for JoinedEpoll. The gap shrank to about 42
instructions per request at depth 16. At that depth the main-thread
system CPU figures are also close. The measurements give little evidence
that switching transports alone reliably reduces kernel CPU cost.

The CPU and instruction counters cover the server's main thread. They
exclude helper threads and work done elsewhere by the kernel. In
particular they cannot establish total machine CPU savings with io_uring.
The shared host was busy and the servers ran sequentially. Compare
matched rounds within each experiment. Results cover only this RPOP
workload on loopback TCP.

## Reproduce

Follow the [experimental build instructions](../experiments/uring/README.md)
and use Linux perf with access to user instructions. The [harness](../tests/rpop_bench.py)
uses the [previous RPOP method](rpop.md#method), rotating four servers
instead of three. It reverses direction after four rounds. Each measured
pass drains a verified list of 200,000 or 640,000 elements at depth 1
or 16 respectively after a 20% warmup. One redis-benchmark process
drives 16 persistent connections with 64-byte values. The tables show
medians. At depth 16 the reported p99 measures time to the first readable
event in a batch.

Tests used an AMD Ryzen AI Max+ 395 with Linux 7.2.15 and liburing 2.15.
Choose separate physical cores for each pair. Run from the repository root.

```sh
unset RATTLEKV_POLL_BUDGET
./experiments/uring/build.sh
./build-redis.sh
python3 tests/check.py
python3 tests/check.py --server JoinedEpoll
python3 tests/check.py --server Uring
python3 tests/rpop_bench.py --uring --server-cpu 10 --client-cpu 12 \
  --rounds 8 --output build/uring.json
python3 tests/rpop_bench.py --uring --server-cpu 9 --client-cpu 14 \
  --rounds 8 --output build/uring-repeat.json
```
