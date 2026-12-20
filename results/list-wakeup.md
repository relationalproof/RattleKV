# Why do some loopback replies take a millisecond?

**Runnable threads waiting for CPU time explain much of the long tail on
this busy host.** Of 786,432 traced requests across four server configurations,
2,327 took at least 1 ms. For 2,128 of those (91.4%), both a packet timing
interval and the corresponding thread's scheduler wait covered at least
80% of the round trip. Even PING, which never accesses a list, matched
in 475 of 524 slow replies. The [previous list study](list-tail.md)
measured scheduler wait over a whole run. These are new observations
with per-request timing.

The most common delay changed with the request pattern. With continuous
requests the largest group waited on the client after the reply reached
the kernel. With a requested 50 µs pause the largest group waited on the
server. The pause itself is outside the timed interval.

| Trace | Host busy | ≥1 ms | Server | Client after RX | Client before TX | Unresolved | Uncertain |
|---|---:|---:|---:|---:|---:|---:|---:|
| [Continuous](list-wakeup-continuous.json) | 96.43% | 592 | 245 | 315 | 6 | 24 | 2 |
| [Paced](list-wakeup-paced.json) | 99.38% | 1,126 | 809 | 203 | 2 | 83 | 29 |
| [Paced repeat](list-wakeup-repeat.json) | 99.86% | 609 | 390 | 156 | 2 | 53 | 8 |

Two Joined LRANGE requests in the paced trace show the difference.
Request indices start at zero. All times below are in µs.

| Index | Send to TX | TX to RX | RX to complete reply | Server wait | Client wait |
|---|---:|---:|---:|---:|---:|
| 54 | 4.4 | 1,005.9 | 11.1 | 985.3 | 0.0 |
| 652 | 2.3 | 8.6 | 1,236.8 | 0.0 | 1,229.0 |

For request 652, the reply reached the client kernel about 11 µs after
the send began. Optimizing the list encoder would leave almost the entire
observed delay downstream of the change.

## Redis comparison without per-request tracing

Each control disables socket timestamps and per-request scheduler reads.
Each table cell gives **Flat / Redis 7.2.4 p99.9 in µs** for 16,384 complete
replies, using the nearest rank. Flat is the release build.

| Command | [Continuous](list-wakeup-continuous-control.json) | [Paced](list-wakeup-paced-control.json) | [Paced repeat](list-wakeup-repeat-control.json) |
|---|---:|---:|---:|
| PING | 1206.0 / 1144.3 | 1514.9 / 2065.6 | 1578.5 / 1677.0 |
| LINDEX | 951.7 / 1027.9 | 2043.3 / 2161.1 | 1153.2 / 1799.8 |
| LRANGE | 1088.5 / 1313.7 | 1755.3 / 1965.2 | 1359.8 / 1549.9 |
| RPOP 16 | 1620.3 / 1653.0 | 1761.0 / 1855.2 | 1678.1 / 2092.4 |

Flat had lower p99.9 in 11 of 12 control comparisons and 9 of 12 traced
comparisons. In the controls Flat recorded 458 replies of at least 1 ms
versus 591 for Redis over 196,608 requests each. The only p99.9 loss in
the controls was continuous PING. Each p99.9 is the 17th slowest sample.
Individual stalls can move this estimate substantially.

| Control | Host busy | Flat ≥1 ms | Joined ≥1 ms | Sleep ≥1 ms | Redis ≥1 ms | Total |
|---|---:|---:|---:|---:|---:|---:|
| Continuous | 97.97% | 105 | 104 | 104 | 122 | 435 |
| Paced | 99.31% | 227 | 266 | 240 | 325 | 1,058 |
| Paced repeat | 99.75% | 126 | 121 | 119 | 144 | 510 |

**Keep the default polling budget and single deque.** [Joined](list-replies.md)
uses hybrid lists and combines adjacent reply headers. Sleep runs the same
Joined binary with `RATTLEKV_POLL_BUDGET=0`, removing the extra nonblocking
[epoll checks](../src/epoll.rt) before a blocking wait. The default allows
up to four checks, usually one after a blocking wait returns one event.
Sleep beat Joined on p99.9 in 8 of 12 controls and only 3 of 12 traced
comparisons. This experiment tests that change on Joined alone.

The controls confirm that the stalls persist with tracing disabled.
The probe does additional work between requests and changes their spacing.
Controls ran separately, with changing load. Subtracting their times from
the traced results would confound overhead with host activity. Host busy
is the median across four command windows from Linux aggregate CPU counters,
including the benchmark. A repeat with reserved CPU cores would help
separate contention from application costs.

## Measuring a single request

The [probe](../tests/list_wakeup.py) uses one outstanding request on an
IPv4 loopback TCP connection. It records wall time before sending and
after receiving the complete expected length. Linux software TX and RX
timestamps use the same clock. Each TX error-queue record must carry the
expected final TCP byte ID since warmup. The probe checks timestamp order,
response bytes, a final PONG and the resulting key state.

* Send covers the start of the client call to the request TX timestamp.
* Turnaround covers TX to reply RX, including loopback, server wakeup,
  scheduling and command execution.
* Receive covers RX to the return of the full reply, including client
  wakeup, scheduling and copying.

For each reply of at least 1 ms the archive stores its index, these three
intervals, the server and client runnable wait deltas from Linux schedstat,
and the excess duration of the outer sampling window. Durations are in ns.
The outer monotonic timer includes four scheduler counter reads. A sample
is uncertain if the extra window exceeds 50 µs or a wait exceeds the outer
duration. Among remaining samples the [classifier](../tests/list_wakeup_report.py)
requires both the phase and the corresponding wait to reach 80% of the
round trip. The rest are unresolved. Requiring 90% and limiting the extra
window to 10 µs still matches 1,819 of 2,327 (78.2%).

Wait counters can overlap each other and the packet intervals. They are
never added together. The counters provide durations without exact
scheduling boundaries. This is evidence of correlated delay. It cannot
isolate time spent waking a sleeping thread, distinguish preemption from
run queue contention, or measure pure network transit.

## Reproduce

Validate the six archives and print per-command percentiles, CPU time,
slow counts and attribution totals with Python 3.10+.

```sh
python3 -m unittest discover -s tests
python3 tests/list_wakeup_report.py results/list-wakeup-*.json
```

To collect new traces use the repository's Linux build setup and a
64-bit kernel with scheduler wait accounting and TCP software timestamps
including SOF_TIMESTAMPING_OPT_ID_TCP. The runs used Linux 7.2.15,
RattleKV with base pages, and Redis with persistence disabled. Pick CPU
IDs on distinct physical cores. The first two runs used server/client
14/13 and the repeat used 4/5, reversing the order of trace and control.

```sh
set -euo pipefail
unset RATTLEKV_POLL_BUDGET
./build-redis.sh
./experiments/blocks/build.sh --joined
probe=(python3 tests/list_wakeup.py --blocks 32)
a=(--server-cpu 14 --client-cpu 13)
b=(--server-cpu 4 --client-cpu 5 --idle-us 50)
"${probe[@]}" "${a[@]}" --output build/list-wakeup-continuous.json
"${probe[@]}" "${a[@]}" --control --output build/list-wakeup-continuous-control.json
"${probe[@]}" "${a[@]}" --idle-us 50 --output build/list-wakeup-paced.json
"${probe[@]}" "${a[@]}" --idle-us 50 --control --output build/list-wakeup-paced-control.json
"${probe[@]}" "${b[@]}" --control --output build/list-wakeup-repeat-control.json
"${probe[@]}" "${b[@]}" --output build/list-wakeup-repeat.json
python3 tests/list_wakeup_report.py build/list-wakeup-*.json
```

All four servers share the selected server CPU. Only one receives requests
at a time. After 256 warmups per command and server, 32 blocks of 512
requests rotate through the four servers in balanced order. LINDEX 2048
and LRANGE 2040 through 2055 read a list of 4,096 distinct 64-byte values.
RPOP 16 consumes a prefilled list of 266,240 values including warmup.
The client verifies the previous reply before issuing the next request.
Pacing requests a sleep before each measured send and sets no fixed rate.
