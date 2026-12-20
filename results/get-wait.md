# Why GET throughput changes with the load generator

Keeping 16 connections at pipeline depth 1, RattleKV lost to Redis
7.2.4 in 12 of 16 pairs with one load generator. With the same work
split across two generator CPUs, RattleKV won all 16 pairs. Both
servers ran on one logical CPU at a time. The server code and polling
settings stayed fixed.

## Throughput

Rates are medians over eight rounds per placement. The last column
uses the median of same-round RattleKV/Redis rate changes and counts
RattleKV wins. The first placement used generator CPUs 13 and 12,
the second 5 and 6. The single-generator cases used 13 and 5.

| Server CPU | Generators | Redis GET/s | RattleKV GET/s | Paired change (wins) |
|---|---:|---:|---:|---:|
| [14](get-wait-14.json) | 1 | 156,740 | 149,826 | -4.6% (3/8) |
| [14](get-wait-14.json) | 2 | 192,917 | 227,758 | +20.6% (8/8) |
| [4](get-wait-4.json) | 1 | 125,504 | 116,429 | -6.1% (1/8) |
| [4](get-wait-4.json) | 2 | 163,128 | 180,031 | +14.5% (8/8) |

Splitting the load increased RattleKV throughput by 55.2% and 56.7%
in paired comparisons. Redis gained 20.4% and 27.7%. The extra
generator increases available client CPU and changes the timing of
arrivals. A single generator leaves a substantial part of the server's
capacity unused on this workload. The cost to the load generator is
real. For example, on CPU 14 the mean total client CPU cost against
RattleKV grew from 3.70 to 4.38 µs per GET.

The AMD Ryzen AI MAX+ 395 host was heavily shared. Median aggregate
CPU utilization including the benchmark was 99.7% in both rotations.
Rates dropped sharply in the second half of the CPU 4 series for both
servers. All rounds are included. Repeat on an idle machine before
using these numbers for capacity planning.

## Accounting for the gap

Each cell is RattleKV minus Redis in ns per GET. Positive numbers
mean more time. The three server components add up to the mean elapsed
difference before rounding. Client time runs in parallel.

| CPU | Generators | Median elapsed Δ | Mean elapsed Δ | Mean server CPU Δ | Mean server queue Δ | Mean server remainder Δ | Mean total client CPU Δ |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 14 | 1 | +308 | +541 | -302 | +71 | +772 | -5 |
| 14 | 2 | -887 | -835 | -859 | -149 | +172 | +58 |
| 4 | 1 | +450 | +616 | -312 | +47 | +881 | +10 |
| 4 | 2 | -781 | -718 | -671 | -306 | +260 | -34 |

With one generator, the RattleKV server spent less time executing and
more time outside execution and the runnable queue in **every pair**.
The median paired increase in that remainder was 621 ns on CPU 14 and
574 ns on CPU 4. Round 5 on CPU 14 had a particularly large elapsed
gap of 2,618 ns per GET. Even the median elapsed differences show the
same direction as the means.

On the client side the mean queue delay increased by 145 and 241 ns,
and the mean remainder increased by 401 and 366 ns. Client execution
cost barely changed. The median paired client queue differences were
−16 and −40 ns, so a few slow rounds particularly affected the queue
means. These observations give little reason to prioritize another
round of [reply encoding changes](get-stages.md) for this gap.

With two generators, the default server's CPU advantage grew and its
queue delay fell relative to Redis. On CPU 14, RattleKV's median
voluntary switches per thousand commands fell from 394 to 84. On CPU 4
they fell from 361 to 176. These counts include all voluntary switches.

## Where the threads slept

The separate single-generator diagnostic samples the main threads'
Linux wait channels at varying intervals, alternating read order.
These are median shares of observations in `ep_poll` over four rounds.
A zero wait channel is ambiguous. Sampling can miss short sleeps, and
the controller can itself be delayed on a busy host. The shares do
not measure the fraction of each request's latency spent in epoll.

| CPU | Server | Server in ep_poll | Client in ep_poll |
|---:|---|---:|---:|
| [14](get-wait-epoll-14.json) | Redis | 18.0% | 18.0% |
| [14](get-wait-epoll-14.json) | RattleKV | 17.2% | 15.3% |
| [4](get-wait-epoll-4.json) | Redis | 18.5% | 14.5% |
| [4](get-wait-epoll-4.json) | RattleKV | 17.3% | 24.3% |

Despite RattleKV's higher voluntary switch count, neither diagnostic
found a larger median share of server samples in `ep_poll`. The client
shares moved in opposite directions. The paired throughput change in
these diagnostic runs was +5.5% on CPU 14 and −7.9% on CPU 4. They
are separate from the unsampled rotations above.

The data show sensitivity to how the load is generated. They do not
establish how much delay follows a socket wakeup. To separate arrival
timing from service time, a useful follow-up would timestamp requests
and replies on loopback and vary the number of active connections
per generator while keeping total traffic fixed.

## Measurement details

The [driver](../tests/get_wait.py) runs the release from the
[GET encoder comparison](get-stages.md) and Redis 7.2.4 on the same
logical CPU in turn, with persistence off. Both use 10,000 preloaded
16-byte keys and 64-byte values. Each fresh server gets 80,000 warmup
requests from one generator. The timed phase sends 400,000 requests,
then the driver verifies every key. One generator owns 16 connections.
Two independent generators each own eight connections and send 200,000
requests. Every connection issues one command at a time. Server order
alternates by round. Generator count order reverses every two rounds.

The controller times the interval from launching the first generator
through observing the last exit with a Linux pidfd. That includes process
startup, shutdown and any delay scheduling the controller. It avoids
adding two rates measured over different windows. Each client's own
redis-benchmark CSV result is also in the raw data.

Linux `schedstat` gives CPU execution time and runnable queue delay.
The server counters cover its main thread. For each single-threaded
generator we read the final counters before reaping the child.
The remainder includes sleep, unaccounted time and measurement overhead.
Only the separate wait-channel observations identify where a thread
was sleeping at a sample instant. The client and server run concurrently,
so their elapsed times overlap.

The [report](../tests/get_wait_report.py) also shows the average generator
timeline when there are two. Its gap column accounts for staggered starts
and the interval between each generator's observed exit and the final exit.
Total client CPU sums both processes. All times divide by the total
request count, so they describe aggregate throughput.

## Reproduction

Follow the [build and Redis setup](../README.md). Choose three distinct
available logical CPUs on Linux with pidfds and readable scheduler
counters. The optional diagnostic checks for `ep_poll` in the idle
server's wait channel.

```sh
./build.sh
unset RATTLEKV_POLL_BUDGET
for cpu in 14 4
do
    if [ "$cpu" = 14 ]; then set -- 13 12; else set -- 5 6; fi
    python3 tests/get_wait.py --server-cpu "$cpu" --client-cpus "$@" \
        --output "build/get-wait-$cpu.json"
done
for cpu in 14 4
do
    if [ "$cpu" = 14 ]; then set -- 13 12; else set -- 5 6; fi
    python3 tests/get_wait.py --server-cpu "$cpu" --client-cpus "$@" \
        --sample-epoll --rounds 4 --output "build/get-wait-epoll-$cpu.json"
done
```

Validate and summarize the archived runs without starting servers.

```sh
python3 tests/get_wait_report.py results/get-wait-*.json
```
