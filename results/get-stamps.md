# Where time goes between consecutive GETs

With 16 connections and one load generator, RattleKV replies reached
the client kernel earlier than Redis replies on average. The generator
then took longer to read the reply and send the next GET on that
connection. The extra time after arrival was large enough to offset
the shorter packet turnaround on both CPU placements.

## Throughput controls

The GET/s columns show stock redis-benchmark medians. The last two
columns compare RattleKV with Redis 7.2.4 using the median of 16
same-round rate changes, followed by RattleKV wins. This pairing
matters on CPU 4, where the individual medians give a different
ordering. Probe runs timestamped one connection per round.

| Server CPU | Generators | Stock Redis GET/s | Stock RattleKV GET/s | Stock comparison | Probe comparison |
|---|---:|---:|---:|---:|---:|
| [14](get-stamps-14.json) | 1 | 167,137 | 162,456 | -5.3% (6/16) | -3.2% (7/16) |
| [14](get-stamps-14.json) | 2 | 214,045 | 254,891 | +17.9% (15/16) | +17.7% (14/16) |
| [4](get-stamps-4.json) | 1 | 98,608 | 104,101 | -3.1% (7/16) | +0.2% (8/16) |
| [4](get-stamps-4.json) | 2 | 143,763 | 143,559 | +1.6% (9/16) | +1.5% (10/16) |

## Time on the sampled connection

Times are in µs. Each row averages the 16 per-connection means with
equal weight. One cycle starts just before sending a GET and ends just
before sending the next GET on that same connection.

| CPU | Generators | Server | Send | Turnaround | Receive | Reissue | Full cycle |
|---:|---:|---|---:|---:|---:|---:|---:|
| 14 | 1 | Redis | 1.25 | 29.39 | 38.73 | 34.34 | 103.70 |
| 14 | 1 | RattleKV | 1.25 | 22.88 | 41.41 | 38.36 | 103.91 |
| 14 | 2 | Redis | 1.21 | 55.83 | 16.82 | 6.83 | 80.69 |
| 14 | 2 | RattleKV | 1.25 | 45.45 | 15.55 | 6.96 | 69.21 |
| 4 | 1 | Redis | 1.53 | 39.23 | 62.58 | 40.61 | 143.96 |
| 4 | 1 | RattleKV | 1.80 | 27.13 | 65.98 | 50.31 | 145.21 |
| 4 | 2 | Redis | 1.53 | 38.14 | 48.51 | 15.89 | 104.07 |
| 4 | 2 | RattleKV | 1.53 | 33.17 | 48.01 | 18.92 | 101.63 |

With one generator, RattleKV saved an average of 6.51 and 12.10 µs
from request TX to reply RX. From RX to the next send it took 6.71
and 13.09 µs longer. The median paired differences in those two
intervals also had opposite signs on both placements. The largest
average increase followed the read, when the client processes
responses and schedules new writes. Each generator handles all its
connections in one event loop.

With two generators, the difference after RX shrank to −1.14 and
+2.52 µs. The shorter turnaround now carried through to shorter mean
cycles. The stock rate advantage varied from 1.6% to 17.9%.
This repeats the direction of the [generator comparison](get-wait.md),
with a much smaller gain on CPU 4.

The AMD Ryzen AI MAX+ 395 host had median aggregate CPU utilization
of 94.6% and 97.9%. Some early CPU 14 samples overlapped brief probe
development checks. No rounds were excluded. Relative to stock, the
median paired throughput change when sampling ranged from −8.2% to
+0.6% across the eight combinations. On CPU 4 with one generator,
instrumentation even changed the sign of the small paired difference.
The sampled cycle describes one connection. It cannot predict the
exact aggregate rate across 16 connections.

## Server scheduling at transmit time

A separate diagnostic joined each request TX to the server's most
recent context switch. The table pools packets across 16 runs.
Preempted is a subset of off CPU. The time columns are means in µs
across all sampled requests, including zero initial delay when the
server was already on CPU.

| CPU | Server | Samples | Off CPU | Preempted | TX to first running | Remaining until RX | TX to RX |
|---:|---|---:|---:|---:|---:|---:|---:|
| [14](get-switch-14.json) | Redis | 29,990 | 5.8% | 0.7% | 19.77 | 18.38 | 38.15 |
| [14](get-switch-14.json) | RattleKV | 29,930 | 15.0% | 0.4% | 18.66 | 10.73 | 29.39 |
| [4](get-switch-4.json) | Redis | 29,970 | 7.9% | 1.7% | 22.44 | 18.58 | 41.02 |
| [4](get-switch-4.json) | RattleKV | 29,928 | 15.6% | 1.6% | 21.18 | 10.43 | 31.61 |

The RattleKV server was off CPU more often at TX. Its shorter delays
when off CPU compensated for that higher frequency. Across all samples,
the mean initial delay was 1.11–1.26 µs lower than Redis. The larger
difference came after the first opportunity to run. These data give
little support for increasing the default polling budget. Recording
switches changes the workload and host utilization reached 99.7–99.8%,
so this diagnostic cannot assign an exact share of the stock gap to
wakeups.

A useful next check would hold the server fixed and vary when the
generator schedules its next write after a successful read. This
would test whether client event-loop ordering explains the longer
interval after RX. The current observations show where the time
accumulates, without isolating the cause.

## How the clocks line up

The [client probe](../experiments/get/stamps.c) uses the Redis 7.2.4
benchmark objects built by this repository. A separate executable wraps
hiredis send and receive calls at link time. The stock benchmark and both
servers stay unchanged. For every measured run the driver keeps the
[previous GET workload](get-wait.md) with 16 connections, one outstanding
GET per connection, 10,000 preloaded keys and 64-byte values. The driver
verifies all keys after each run.

A [rotation](../tests/get_stamps.py) has 16 rounds. Each round includes
both servers, both generator counts and a stock and instrumented run
for each combination. Each run uses a fresh server, 32,000 warmup
requests and 160,000 measured GETs. With two generators each sends
80,000 requests over eight connections. Server CPU 14 uses generator
CPUs 13 and 12. Server CPU 4 uses 5 and 6. Single-generator runs use
the first generator CPU. Throughput includes launch through last exit,
including writing the trace in instrumented runs.

The probe timestamps one connection per run, rotating across all 16
positions in order of first GET. With two processes it alternates the
instrumented generator. Linux software timestamps and the client's
`CLOCK_REALTIME` clock partition a start-to-start cycle on that connection.

| Phase | Start | End | Includes |
|---|---|---|---|
| Send | Just before send | Kernel TX | Initial client socket work |
| Turnaround | Kernel TX | Kernel RX on the client | Loopback, scheduling, queueing, server work and reply transmission |
| Receive | Kernel RX | Return from the timestamped read helper | Client scheduling, work on other connections, copying and timestamp extraction |
| Reissue | Read helper completion | Next send start on the same connection | Reply handling, client event loop and other connections |

The probe drains the TX error queue immediately after send, before
returning to the event loop. It checks each TCP byte ID, requires one
complete 36-byte GET and one matching 71-byte reply, and rejects
truncation or reversed timestamps. It drops the first 128 cycles per
trace and the final request without a following send. The archives
store counts, sums and nearest-rank quantiles for each trace. The
individual packets and perf data are temporary.

For the [switch diagnostic](../tests/get_switch.py), Linux perf records
only the server's main thread on the same realtime clock. Each server
runs 16 times with one generator and 32,000 measured GETs per run.
Server order reverses each round. The join checks alternating switch
directions, timestamps, thread ID and that a server off CPU at TX
resumes by RX. If it is already running, the initial wait is zero.
The remaining interval can include later preemptions. A switch without
a preemption flag does not identify the blocking syscall or establish
which packet caused a wakeup.

## Reproduction

Use Linux x86-64, GCC and the local Redis 7.2.4 build with jemalloc.
The probe needs `SOF_TIMESTAMPING_OPT_ID_TCP` support in the kernel and
headers. The switch diagnostic also needs permission to record
per-thread perf switch events with the realtime clock. Adjust the
CPU numbers for the host.

```sh
set -eu
./build.sh
./build-redis.sh
./experiments/get/build.sh
unset RATTLEKV_POLL_BUDGET
for cpu in 14 4
do
    if [ "$cpu" = 14 ]; then set -- 13 12; else set -- 5 6; fi
    python3 tests/get_stamps.py --server-cpu "$cpu" --client-cpus "$@" \
        --output "build/get-stamps-$cpu.json"
done
for cpu in 14 4
do
    client=13
    if [ "$cpu" = 4 ]; then client=5; fi
    python3 tests/get_switch.py --server-cpu "$cpu" --client-cpu "$client" \
        --output "build/get-switch-$cpu.json"
done
```

Recompute the archived comparisons without starting a server.

```sh
python3 tests/get_stamps_report.py results/get-stamps-*.json
for file in results/get-switch-*.json
do
    python3 tests/get_switch.py --output "$file"
done
```
