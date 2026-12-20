# Sampling longer epoll windows for a single client

**Keep Fixed as the default.** With continuous requests, Burst raised
throughput by 6.2% and 14.6% over Fixed in two trials. It used 21.0% and
30.4% more server CPU per request. Its p50 was lower for all ten paired
commands, but p99.9 improved in only five. The [millisecond stalls](list-wakeup.md)
persisted. With a requested 50 µs pause, throughput fell by 0.5% and 0.1%
and CPU cost rose by 4.4% and 2.3%.

Against Redis 7.2.4, Burst achieved 21.4% and 39.2% higher overall
throughput with continuous requests. Its p99 was lower in ten of ten
pairs, and p99.9 in seven. This is a one-connection, one-outstanding-request
experiment. The [earlier polling study](wakeup.md) used multiple clients.

## How the policy works

After a blocking wait returns one ready descriptor, both Fixed and Auto
start with one nonblocking epoll check. With one client, the next request
often arrives after that check. Auto needs a hit to start doubling its
window. Both modes recorded nearly one voluntary context switch per
command in these trials.

The [Burst experiment](../experiments/polling/burst.patch) tries 96
checks after every 32 consecutive single-descriptor blocking wakes.
A nonblocking hit or multiple ready descriptors also grant 96 checks
and reset the counter. A timeout with no events resets the counter and
returns to one check. The existing zero-timeout path for pending
collector work bypasses this update. The budget counts probes, so
its duration depends on the machine.

In continuous traffic, voluntary switches fell by 41.0% and 63.5%
relative to Fixed. With a pause, all modes still recorded about one
switch per request. Polling can only help when the next request arrives
during the window. It cannot schedule a preempted client.

## Five commands

Each percentile column is the median of five per-command percentiles.
Rates and main-thread costs use total elapsed time, CPU time, switch
counts and requests across the five workloads. The last column counts
all replies taking at least 1 ms. Compare modes within a trial.
A pair means the same trial and command.

| Trial | Mode | p50 µs | p99 µs | p99.9 µs | Requests/s | CPU µs/op | Voluntary/1k | ≥1 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Continuous | Fixed | 10.37 | 66.9 | 1300.6 | 57,984 | 4.126 | 997.6 | 185 |
| Continuous | Auto | 10.34 | 49.0 | 1355.4 | 60,029 | 4.094 | 998.1 | 161 |
| Continuous | Burst | 9.27 | 81.0 | 1343.9 | 61,579 | 4.993 | 588.5 | 187 |
| Continuous | Redis | 12.33 | 92.5 | 1475.6 | 50,740 | 6.022 | 998.6 | 205 |
| Continuous repeat | Fixed | 6.06 | 15.1 | 134.7 | 138,007 | 2.335 | 999.6 | 10 |
| Continuous repeat | Auto | 6.04 | 13.7 | 209.4 | 140,662 | 2.296 | 999.7 | 9 |
| Continuous repeat | Burst | 4.71 | 13.1 | 343.4 | 158,090 | 3.044 | 364.8 | 10 |
| Continuous repeat | Redis | 7.00 | 17.8 | 269.8 | 113,536 | 3.477 | 999.3 | 22 |
| Paced | Fixed | 16.16 | 478.7 | 1575.9 | 7,098 | 6.721 | 999.8 | 256 |
| Paced | Auto | 17.16 | 452.8 | 1469.1 | 7,097 | 6.753 | 999.8 | 246 |
| Paced | Burst | 16.32 | 626.1 | 1575.6 | 7,064 | 7.016 | 999.8 | 283 |
| Paced | Redis | 19.51 | 443.5 | 1588.0 | 6,872 | 9.933 | 999.7 | 289 |
| Paced repeat | Fixed | 13.69 | 607.0 | 1353.9 | 7,141 | 5.856 | 999.9 | 202 |
| Paced repeat | Auto | 13.69 | 571.8 | 1319.2 | 7,104 | 5.879 | 999.8 | 228 |
| Paced repeat | Burst | 13.71 | 563.2 | 1475.2 | 7,136 | 5.991 | 999.8 | 215 |
| Paced repeat | Redis | 16.41 | 569.7 | 1452.5 | 6,958 | 8.646 | 999.9 | 221 |

## SINTERCARD LIMIT 10

In the two continuous trials Burst handled 31.1% and 50.1% more commands
per second than Redis. Its p99.9 was below Redis in both. Compared with
Fixed it lost 43 µs at p99.9 on the busier pair and saved 222 µs on the
other. The [controlled overlap](../tests/limit_bench.py) puts the tenth
match at position 21 in each server's own traversal order. Both sets use
fixed-width members, with 1,000 and 10,000 entries. The driver verifies
the intersection and traversal order again after timing.

| Trial | Mode | p50 µs | p99 µs | p99.9 µs | Requests/s | CPU µs/op |
|---|---|---:|---:|---:|---:|---:|
| Continuous | Fixed | 10.64 | 185.6 | 1300.6 | 50,203 | 4.537 |
| Continuous | Auto | 10.66 | 124.3 | 1370.5 | 54,489 | 4.458 |
| Continuous | Burst | 9.27 | 81.0 | 1343.9 | 59,881 | 5.209 |
| Continuous | Redis | 12.53 | 214.3 | 1475.6 | 45,680 | 6.751 |
| Continuous repeat | Fixed | 6.60 | 21.2 | 610.8 | 112,436 | 2.695 |
| Continuous repeat | Auto | 6.30 | 19.6 | 499.5 | 120,148 | 2.564 |
| Continuous repeat | Burst | 5.34 | 18.1 | 388.9 | 134,523 | 3.367 |
| Continuous repeat | Redis | 7.96 | 28.4 | 819.0 | 89,594 | 4.105 |
| Paced | Fixed | 17.96 | 434.2 | 1458.7 | 6,922 | 8.888 |
| Paced | Auto | 18.06 | 531.9 | 1469.1 | 6,784 | 8.910 |
| Paced | Burst | 17.93 | 626.1 | 1575.6 | 6,737 | 9.149 |
| Paced | Redis | 21.44 | 737.7 | 1588.0 | 6,431 | 12.831 |
| Paced repeat | Fixed | 9.94 | 607.0 | 1310.6 | 7,156 | 4.131 |
| Paced repeat | Auto | 9.73 | 571.8 | 1278.7 | 7,263 | 4.115 |
| Paced repeat | Burst | 9.96 | 563.2 | 1041.5 | 7,224 | 4.331 |
| Paced repeat | Redis | 11.80 | 569.7 | 1162.1 | 7,178 | 6.265 |

## Method and limitations

The [driver](../tests/burst_bench.py) uses a single experimental RattleKV
executable for all three policies. Fixed uses the default budget of four,
Auto uses the existing adaptive mode and Burst uses the sampled window.
This holds the rest of the binary constant. The release executable does
not accept the experimental setting. RattleKV used base pages and Redis
ran with persistence disabled.

Each command warms up for 256 requests per mode. Then 32 blocks of
512 requests rotate through all four servers in balanced order. Only
one server receives traffic at a time. The client checks every complete
reply on a persistent loopback TCP connection. PING, LINDEX, LRANGE and
RPOP 16 use the [same inputs and control path](list-wakeup.md) as the
wakeup study. Each p99.9 is the 17th slowest of 16,384 observations.
There are 1,310,720 measured requests in total.

The client measures latency from send to complete reply. Elapsed rates
include verification and the requested pause, which the OS may extend.
The harness samples main-thread scheduler CPU time and voluntary context
switches around each block. These boundaries may omit final probes after
the last reply. A voluntary switch is a proxy for sleeping. The driver
does not trace individual epoll calls.

The table follows execution order. Busy is the median of host CPU usage
over the five command windows including the benchmark. The machine was
shared and the cores were pinned without reserving them. The change
in host load prevents isolating the effect of CPU placement.

| Archive | Server CPU | Client CPU | Pause | Host busy |
|---|---:|---:|---:|---:|
| [Continuous](burst-continuous.json) | 14 | 13 | 0 | 92.7% |
| [Paced](burst-paced.json) | 14 | 13 | 50 µs | 89.8% |
| [Paced repeat](burst-paced-repeat.json) | 4 | 5 | 50 µs | 85.0% |
| [Continuous repeat](burst-continuous-repeat.json) | 4 | 5 | 0 | 40.5% |

## Reproduce

Validate the archives and print individual results plus paired wins.

```sh
python3 -m unittest discover -s tests
python3 tests/burst_report.py results/burst-*.json
```

Use the repository's Linux build setup to check the experiment. The
build applies the patch inside a temporary package. Rebuilding embedded
a different temporary path and changed the executable hash. The rebuilt
ELF `.text` section matched the measured binary byte for byte.

AnTT verifies the
transition function including its 96-probe cap and counter bound. The
negative tests change the hit rule, sampling threshold and upper bound
separately and require proof failures in that function. The differential
suite matched 46,976 RESP2 replies against Redis and checked that the
server sleeps and wakes after a burst.

```sh
set -euo pipefail
./build-redis.sh
./experiments/polling/build.sh
python3 tests/proofs.py --burst
RATTLEKV_POLL_BUDGET=burst python3 tests/check.py --baseline build/rattlekv-burst
```

For new samples, choose two distinct physical cores for each pair.

```sh
set -euo pipefail
unset RATTLEKV_POLL_BUDGET
bench=(python3 tests/burst_bench.py --blocks 32)
a=(--server-cpu 14 --client-cpu 13)
b=(--server-cpu 4 --client-cpu 5)
"${bench[@]}" "${a[@]}" --output build/burst-continuous.json
"${bench[@]}" "${a[@]}" --idle-us 50 --output build/burst-paced.json
"${bench[@]}" "${b[@]}" --idle-us 50 --output build/burst-paced-repeat.json
"${bench[@]}" "${b[@]}" --output build/burst-continuous-repeat.json
python3 tests/burst_report.py build/burst-*.json
```
