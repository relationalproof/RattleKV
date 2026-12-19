# RattleKV event loop benchmark

| Pipeline | Command | Threaded rps | epoll rps | Speedup | Redis rps | Threaded p99 (ms) | epoll p99 (ms) | Redis p99 (ms) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | SET | 297,398 | 347,826 | 1.17× | 356,506 | 0.063 | 0.039 | 0.039 |
| 1 | GET | 300,978 | 343,643 | 1.14× | 354,925 | 0.055 | 0.039 | 0.039 |
| 16 | SET | 1,105,583 | 4,608,295 | 4.17× | 2,732,240 | 4.087 | 0.047 | 0.183 |
| 16 | GET | 1,048,218 | 4,618,938 | 4.41× | 3,189,793 | 3.751 | 0.047 | 0.151 |

At pipeline depth 16, throughput rose by about 4.2–4.4×. The larger gain
was in tail latency. The p99 fell by a factor of 87 for SET and 80 for GET.
The p50 rose from 0.015 to 0.031 ms for both. At depth 1, median throughput
rose 14–17% and remained slightly below Redis. The data does not support
a general 10× speedup.

## What changed

In a separate profile of the original server, `perf record -e cycles:u -F 997`
sampled the server process during three million SETs followed by three million
GETs at pipeline depth 16. Of 3,930 samples, the cycle-weighted share for
`os::lock::contend` was 87.69%. This describes userspace CPU cycles in one run.
It excludes time spent sleeping, executing kernel code or waiting for the client.

The threaded server took the same mutex on every GET, SET and DEL. With one
server CPU, a preempted lock holder could leave other threads spinning.
The new server owns the map on one thread. It uses nonblocking sockets,
resumes partial writes and limits the work each ready client can do per turn.
It also reuses argument storage across a batch and value buffers on overwrites.
The comparison measures these changes together.

## Method

[Raw measurements](epoll.json) cover five rounds on a shared AMD Ryzen AI Max+ 395.
Each round rotates the starting server among Redis OSS 7.2.4, the O3 binary
from `2cb31af` and the O3 binary from `4aeaa35`. They ran individually on logical CPU 10.
Redis's benchmark client ran on CPU 12. Both CPUs are on different physical
cores. The [original comparison](threaded.md) is archived separately.

Each fresh server used loopback, disabled persistence, 16 connections and
10,000 preloaded and verified keys. The workload randomly overwrites 64-byte
values and reads hits. Each command ran for 400,000 requests at depth 1 and
2,000,000 at depth 16, after a 20% warmup. Each table entry is a median of
five runs. Speedup divides the new median rate by the old median rate.

[redis-benchmark](https://github.com/redis/redis/blob/7.2.4/src/redis-benchmark.c#L487-L490)
times the first readable event per batch. Its p99 describes time to initial
response readiness. It cannot tell us when the last reply was consumed.
These measurements cover two commands on a small in-memory dataset and
give no estimate for a production workload or a multicore deployment.

## Reproduce from the repository root at `2cb31af`

```sh
./build.sh
./build-redis.sh
python3 tests/check.py
old=$(mktemp -d)
git archive 4aeaa35 | tar -x -C "$old"
RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/build.sh"
python3 tests/bench.py --baseline "$old/bazel-bin/rattlekv" --output build/repeat.json
```

Choose different cores with `--server-cpu` and `--client-cpu` if needed.
