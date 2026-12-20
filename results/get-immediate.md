# Changing how the GET client schedules writes

One generator with 16 connections can expose more GET throughput from
both servers by keeping sockets registered for reads. With that client
RattleKV beat Redis 7.2.4 in 22 of 24 pairs, with median paired leads
of 31.5% and 29.2%. With the stock client in the same experiment
RattleKV trailed by 4.4% and 5.0%. Neither server changed.

Moving the next write into the read callback alone produced little
benefit. Keeping the read registration also reduced the generator's
CPU time per GET by nearly half against RattleKV. These measurements
show how strongly the loopback comparison depends on client cost.
They leave the server's throughput ceiling open.

## Does writing immediately remove the delay?

Stock redis-benchmark 7.2.4 handles a complete reply by registering for
write readiness and waiting for the event loop to call the write handler.
[Immediate](../experiments/get/immediate.patch) makes the same registrations
and invokes that handler at the end of the read callback. It still waits
for a complete reply before sending the next GET on that connection.

The first study pairs both clients with and without [TCP timestamps](get-stamps.md).
Each timing run samples one connection. The position rotates across all
16 sockets. The table shows the median of the 16 per-socket p50s for
read completion to next send, and the average of the 16 per-socket means
for the other time columns. The final column uses uninstrumented runs.

| CPU | Server | Client | Read to next send p50 µs | Mean RX to read µs | Mean read to next send µs | Mean cycle µs | Median GET/s |
|---:|---|---|---:|---:|---:|---:|---:|
| [14](get-immediate-14.json) | Redis | Stock | 31.20 | 38.58 | 33.83 | 108.79 | 146,809 |
| 14 | Redis | Immediate | 1.10 | 74.07 | 1.44 | 112.08 | 151,693 |
| 14 | RattleKV | Stock | 36.59 | 44.49 | 41.35 | 115.02 | 145,246 |
| 14 | RattleKV | Immediate | 1.08 | 87.09 | 1.43 | 114.60 | 144,113 |
| [4](get-immediate-4.json) | Redis | Stock | 30.75 | 41.83 | 36.63 | 113.78 | 141,189 |
| 4 | Redis | Immediate | 1.09 | 76.33 | 1.44 | 112.36 | 137,950 |
| 4 | RattleKV | Stock | 35.73 | 46.49 | 42.32 | 125.98 | 139,550 |
| 4 | RattleKV | Immediate | 1.09 | 87.83 | 1.47 | 126.38 | 133,258 |

For RattleKV, Immediate reduced mean read-to-send time in all 32
pairs. But replies waited longer between kernel arrival and the client
reading them. The full cycle from one send to the next barely changed.
The median paired uninstrumented throughput change was +0.3% on CPU
14 and −0.8% on CPU 4, with 15 wins across 32 pairs. Redis also saw
little change. The median paired effect of timestamping itself ranged
from −8.6% to +3.3% across the combinations.

## Can the client keep its read registration?

[Reuse](../experiments/get/reuse.patch) also writes immediately. In
the common case of a complete write, it leaves the read registration
in place. This skips removing and adding the read and write events on
each cycle. Partial writes switch back to writable interest. The second
study compares all three clients without timestamping. Each cell uses
only measurements from this second study.

| Server CPU | Client | Redis GET/s | RattleKV GET/s | RattleKV vs Redis (wins) | Client CPU µs/GET with Redis | Client CPU µs/GET with RattleKV |
|---:|---|---:|---:|---:|---:|---:|
| [14](get-reuse-14.json) | Stock | 120,760 | 118,850 | −4.4% (5/12) | 3.826 | 3.823 |
| 14 | Immediate | 124,115 | 128,100 | +4.6% (7/12) | 3.750 | 3.712 |
| 14 | Reuse | 173,561 | 223,862 | +31.5% (11/12) | 2.328 | 2.016 |
| [4](get-reuse-4.json) | Stock | 156,427 | 151,103 | −5.0% (4/12) | 3.604 | 3.639 |
| 4 | Immediate | 156,541 | 147,989 | −6.1% (5/12) | 3.555 | 3.510 |
| 4 | Reuse | 199,841 | 273,357 | +29.2% (11/12) | 2.146 | 1.881 |

Rates and CPU costs are individual medians. Percentage changes are
medians of same-round ratios. Comparing Reuse with Immediate isolates
the registration change. The paired gains were 71.3% and 80.1% for
RattleKV, and 28.8% and 22.6% for Redis. Against Stock, Reuse improved
RattleKV throughput in every pair. Using redis-benchmark's internal
clock instead of controller timing gives RattleKV leads over Redis
of 31.9% and 29.6% with Reuse, again 11 wins in each set of 12.

The host was heavily shared. Median CPU utilization including the
benchmark was 99.6% and 99.7% in the first study, then 99.7% and
99.9% in the second. Short development checks overlapped some samples.
The amount of CPU available varied over time. Compare within each
rotation and repeat on an isolated host before making capacity claims.

## Protocol and scope

The [driver](../tests/get_immediate.py) uses one pinned generator and
one server at a time, with 16 persistent connections at pipeline depth 1.
Each sample starts a fresh server, preloads 10,000 16-byte keys with
64-byte values and warms up with 12,800 GETs from the stock client.
The timed client sends 64,000 GETs. All keys are checked afterwards.
The controller measures from generator launch to observed exit. Each
server and client combination occupied each position equally often
within its block, with balanced predecessor order. Server/client CPUs
were 14/13 and 4/5 on the same AMD Ryzen AI MAX+ 395. All rounds are
included.

The [build script](../experiments/get/build.sh) patches only a temporary
copy of the benchmark source and reuses the local Redis 7.2.4 objects.
The reference benchmark, Redis server and RattleKV at `8b5f498` are
unchanged. [Loopback tests](../tests/test_get_immediate.py) also check
Redis command counters after requesting 16,003 GETs through each of
the six client binaries. A partial last batch tests the global limit.
The probe checks the complete 71-byte response and TCP byte ID on its
selected connection. These experimental clients target plain, single-
threaded P1 loopback traffic. These runs do not exercise partial writes
under network backpressure.

## Reproduction

Follow the [timestamp study prerequisites](get-stamps.md#reproduction).
Use a host with GNU patch and adjust the CPU pairs as needed.

```sh
set -eu
./build.sh
./build-redis.sh
./experiments/get/build.sh --immediate
./experiments/get/build.sh --reuse
unset RATTLEKV_POLL_BUDGET
python3 -m unittest discover -s tests -p 'test_get_immediate.py'
for cpu in 14 4
do
    client=13
    if [ "$cpu" = 4 ]; then client=5; fi
    python3 tests/get_immediate.py --server-cpu "$cpu" --client-cpu "$client" \
        --output "build/get-immediate-$cpu.json"
done
for cpu in 14 4
do
    client=13
    if [ "$cpu" = 4 ]; then client=5; fi
    python3 tests/get_immediate.py --reuse --server-cpu "$cpu" --client-cpu "$client" \
        --output "build/get-reuse-$cpu.json"
done
```

Validate the archives and print the comparisons without starting servers.

```sh
python3 tests/get_immediate_report.py results/get-immediate-*.json results/get-reuse-*.json
```
