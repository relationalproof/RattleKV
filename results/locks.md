# Placing writers by shared locks

**Lock-aware routing helps when different groups of writers share a
preferred loop but need independent locks.** For a single hot group
it retained the CPU savings of Hybrid. The mode remains experimental
because reads and tail latency also matter.

The [routing policy](../docs/internals.md#lock-aware-routing) uses
the last qualifying write mask per socket. It sends overlapping masks
to the same loop when possible and spreads disjoint groups by writer
count. The [previous load limit](balance.md) treated every open socket
alike. Both use the same underlying 64 stores.

## First six-round comparison

Three depth-16 MSET layouts show how placement affects the cost of a
command. All three originally preferred loop zero.

- **Disjoint groups (colocated)**. The busiest thread's share fell from
  99.4% on Hybrid to 25.8% on Locks. Median throughput rose 66.2% to
  3.58M commands/s, winning all six rounds against Hybrid. The tradeoff
  was 6.4% more CPU per command and 41.3% higher worst-generator p99.
  Shared still reached 3.75M commands/s.
- **Identical keys (hot)**. Locks kept 99.3% of execution on one loop.
  Median throughput was 1.1% below Hybrid and 0.6% above Balanced. Compared
  with Balanced, Locks used 43.1% less CPU per command and cut the p99
  measure by 46.4%. Both cost reductions held in all six rounds.
- **One shared shard (overlap)**. The sixteen keys were distinct, but
  each command needed shard 60. Locks used 44.5% less CPU per command
  than Balanced. Hybrid and Shared had higher median throughput than
  Locks. A single common lock is enough to concentrate these sockets.

In the [raw samples](locks.json), Locks beat both Redis configurations
on throughput in every matched round. The host was heavily loaded.
RedisIO4 often trailed default Redis. Four RattleKV loops can execute
commands concurrently, while default Redis uses one CPU. These ratios
are specific to the workloads and CPU allocations below.

Each table shows medians. Changes compare Locks with the named baseline
using ratios of medians. Each wins column counts rounds with higher
throughput or a lower value of the other metric. A smaller busiest share
means more even placement and can coexist with higher total CPU cost.
Throughput includes generator startup and the time until the last
generator exits. CPU uses summed per-thread execution time from Linux
schedstat. Latency uses the largest of the four reported p99 values in
each sample before taking the median.

Host CPU utilization ranged from 48.6% to 100.0% with a median of 94.7%.

### Commands per second

| Workload | Depth | Redis | RedisIO4 | Shared | Hybrid | Balanced | Locks | vs Hybrid | Wins | vs Balanced | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 254,217 | 195,804 | 616,517 | 544,281 | 598,464 | 518,685 | -4.7% | 4/6 | -13.3% | 2/6 |
| MSET hot | 16 | 932,078 | 794,987 | 1,927,850 | 2,070,951 | 2,035,391 | 2,048,118 | -1.1% | 3/6 | +0.6% | 4/6 |
| MSET skew | 16 | 889,481 | 774,438 | 2,386,234 | 2,493,726 | 2,237,955 | 2,679,717 | +7.5% | 5/6 | +19.7% | 5/6 |
| MSET colocated | 16 | 980,496 | 899,075 | 3,746,322 | 2,152,717 | 3,265,791 | 3,578,215 | +66.2% | 6/6 | +9.6% | 4/6 |
| MSET split | 16 | 972,280 | 991,626 | 3,520,754 | 4,948,592 | 4,584,618 | 4,676,885 | -5.5% | 2/6 | +2.0% | 4/6 |
| MSET cross | 16 | 1,022,483 | 911,624 | 1,862,602 | 1,894,256 | 1,814,934 | 1,802,909 | -4.8% | 1/6 | -0.7% | 2/6 |
| GET | 16 | 1,037,566 | 1,192,782 | 6,597,201 | 6,644,154 | 6,241,163 | 4,832,858 | -27.3% | 1/6 | -22.6% | 1/6 |
| SET | 16 | 1,005,280 | 614,037 | 5,927,279 | 5,346,329 | 3,889,738 | 4,963,073 | -7.2% | 3/6 | +27.6% | 3/6 |
| MSET overlap | 16 | 982,663 | 982,770 | 2,629,597 | 2,574,315 | 1,776,251 | 2,155,000 | -16.3% | 2/6 | +21.3% | 5/6 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | RedisIO4 | Shared | Hybrid | Balanced | Locks | vs Hybrid | Wins | vs Balanced | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 100.0% | 26.9% | 31.9% | 32.5% | 34.4% | 31.4% | -3.2% | 4/6 | -8.6% | 4/6 |
| MSET hot | 16 | 100.0% | 26.1% | 30.4% | 99.4% | 27.9% | 99.3% | -0.1% | 5/6 | +256.3% | 0/6 |
| MSET skew | 16 | 100.0% | 26.4% | 30.7% | 74.5% | 29.7% | 73.7% | -1.0% | 4/6 | +148.5% | 0/6 |
| MSET colocated | 16 | 100.0% | 27.1% | 29.9% | 99.4% | 30.5% | 25.7% | -74.2% | 6/6 | -15.8% | 6/6 |
| MSET split | 16 | 100.0% | 25.6% | 31.0% | 25.9% | 25.4% | 25.5% | -1.6% | 4/6 | +0.3% | 2/6 |
| MSET cross | 16 | 100.0% | 25.8% | 30.8% | 27.7% | 28.3% | 26.8% | -3.2% | 4/6 | -5.5% | 4/6 |
| GET | 16 | 100.0% | 26.5% | 34.7% | 32.7% | 31.1% | 35.7% | +9.1% | 3/6 | +14.8% | 2/6 |
| SET | 16 | 100.0% | 26.6% | 29.4% | 30.0% | 32.6% | 30.2% | +0.7% | 4/6 | -7.2% | 4/6 |
| MSET overlap | 16 | 100.0% | 25.9% | 26.5% | 99.5% | 27.8% | 99.4% | -0.0% | 4/6 | +257.7% | 0/6 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | RedisIO4 | Shared | Hybrid | Balanced | Locks | vs Hybrid | Wins | vs Balanced | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 2.492 | 14.121 | 2.377 | 2.476 | 2.405 | 2.490 | +0.6% | 2/6 | +3.5% | 1/6 |
| MSET hot | 16 | 0.921 | 4.468 | 0.738 | 0.357 | 0.631 | 0.359 | +0.6% | 3/6 | -43.1% | 6/6 |
| MSET skew | 16 | 0.933 | 4.210 | 0.631 | 0.363 | 0.555 | 0.357 | -1.7% | 4/6 | -35.7% | 6/6 |
| MSET colocated | 16 | 0.889 | 3.841 | 0.489 | 0.342 | 0.421 | 0.364 | +6.4% | 0/6 | -13.4% | 6/6 |
| MSET split | 16 | 0.895 | 3.652 | 0.516 | 0.364 | 0.369 | 0.364 | +0.0% | 3/6 | -1.4% | 4/6 |
| MSET cross | 16 | 0.860 | 3.816 | 0.716 | 0.742 | 0.803 | 0.753 | +1.6% | 3/6 | -6.1% | 3/6 |
| GET | 16 | 0.821 | 2.955 | 0.241 | 0.251 | 0.260 | 0.298 | +18.9% | 1/6 | +14.5% | 1/6 |
| SET | 16 | 0.879 | 5.365 | 0.277 | 0.293 | 0.350 | 0.314 | +7.3% | 2/6 | -10.2% | 3/6 |
| MSET overlap | 16 | 0.892 | 3.649 | 0.745 | 0.295 | 0.633 | 0.352 | +19.1% | 2/6 | -44.5% | 6/6 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | RedisIO4 | Shared | Hybrid | Balanced | Locks | vs Hybrid | Wins | vs Balanced | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 1.323 | 4.091 | 1.291 | 1.535 | 1.311 | 1.315 | -14.3% | 5/6 | +0.3% | 3/6 |
| MSET hot | 16 | 2.971 | 6.175 | 3.787 | 1.947 | 4.011 | 2.151 | +10.5% | 3/6 | -46.4% | 6/6 |
| MSET skew | 16 | 3.115 | 7.099 | 3.087 | 2.095 | 3.567 | 1.779 | -15.1% | 5/6 | -50.1% | 6/6 |
| MSET colocated | 16 | 2.631 | 5.107 | 2.299 | 1.471 | 2.343 | 2.079 | +41.3% | 0/6 | -11.3% | 4/6 |
| MSET split | 16 | 3.571 | 3.871 | 2.343 | 1.663 | 2.011 | 1.763 | +6.0% | 2/6 | -12.3% | 3/6 |
| MSET cross | 16 | 2.599 | 5.007 | 4.387 | 3.931 | 3.899 | 3.823 | -2.7% | 3/6 | -1.9% | 3/6 |
| GET | 16 | 2.487 | 4.875 | 1.511 | 1.511 | 1.587 | 2.007 | +32.8% | 2/6 | +26.5% | 2/6 |
| SET | 16 | 2.519 | 7.507 | 1.723 | 2.211 | 2.435 | 1.795 | -18.8% | 4/6 | -26.3% | 3/6 |
| MSET overlap | 16 | 2.383 | 4.379 | 2.403 | 1.347 | 3.483 | 1.551 | +15.1% | 3/6 | -55.5% | 6/6 |

## Checking the GET result

The first comparison placed Locks 27.3% behind Hybrid on random GET.
GET takes the same read path in both modes and does not consult the
writer directory. The [12-round check](locks-get.json) alternated just
these two modes, with 1,280,000 GET requests at depth 16 per sample.
The median difference reversed to a 20.8% lead for Locks. Neither run
establishes a causal effect of lock-aware placement on GET throughput.
Host load, thread scheduling and initial socket placement can all vary.

Host CPU utilization ranged from 35.4% to 88.2% with a median of 55.0%.

### Commands per second

| Workload | Depth | Hybrid | Locks | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|
| GET | 16 | 11,176,281 | 13,497,239 | +20.8% | 10/12 |

### Busiest thread share of server CPU

| Workload | Depth | Hybrid | Locks | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|
| GET | 16 | 31.0% | 30.3% | -2.2% | 6/12 |

### Server CPU in microseconds per command

| Workload | Depth | Hybrid | Locks | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|
| GET | 16 | 0.192 | 0.168 | -12.2% | 7/12 |

### Worst generator p99 in milliseconds

| Workload | Depth | Hybrid | Locks | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|
| GET | 16 | 0.411 | 0.311 | -24.3% | 7/12 |

## Repeat under lighter load

A [second six-round comparison](locks-repeat.json) used the same binary,
inputs, CPU assignments and schedule. Median host CPU utilization dropped
from 94.7% to 46.0%. The absolute rates varied considerably between runs.

- **Disjoint groups** reached 10.05M MSET/s against 2.97M for Hybrid,
  5.23M for Balanced and 1.42M for RedisIO4. Locks beat Hybrid in all
  twelve colocated comparisons across both runs. Its busiest thread
  accounted for about 26% of server CPU in both runs. The improvement
  in p99 in the repeat did not hold in the first comparison.
- **Identical keys** cost 45.7% less CPU per command on Locks than
  Balanced in the repeat. The CPU saving held in all twelve comparisons.
  Balanced still delivered 3.80M commands/s against 2.84M on Locks,
  winning all six repeat rounds. Keeping the sockets together can make
  one loop responsible for almost all network and command processing.
- **GET** changed direction again relative to the first six-round
  comparison, with a 13.4% lead over Hybrid. The separate GET check
  above shows why these rates need to be interpreted cautiously.
- Locks beat both Redis configurations in all 54 matched throughput
  comparisons of the repeat. The largest ratio of medians against
  RedisIO4 was 7.24× on split MSET. These measurements cover a subset of
  RESP2 commands in memory on loopback.

Host CPU utilization ranged from 17.0% to 98.3% with a median of 46.0%.

### Commands per second

| Workload | Depth | Redis | RedisIO4 | Shared | Hybrid | Balanced | Locks | vs Hybrid | Wins | vs Balanced | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 337,255 | 622,390 | 958,846 | 849,882 | 864,763 | 955,307 | +12.4% | 4/6 | +10.5% | 5/6 |
| MSET hot | 16 | 1,317,493 | 1,350,751 | 2,995,979 | 2,943,109 | 3,797,352 | 2,836,458 | -3.6% | 3/6 | -25.3% | 0/6 |
| MSET skew | 16 | 1,400,644 | 1,172,105 | 3,731,618 | 4,353,866 | 4,286,730 | 3,890,434 | -10.6% | 1/6 | -9.2% | 3/6 |
| MSET colocated | 16 | 1,433,498 | 1,420,923 | 5,358,215 | 2,965,477 | 5,230,170 | 10,054,333 | +239.0% | 6/6 | +92.2% | 6/6 |
| MSET split | 16 | 1,367,893 | 1,354,635 | 5,118,200 | 7,512,185 | 7,875,518 | 9,811,346 | +30.6% | 5/6 | +24.6% | 3/6 |
| MSET cross | 16 | 1,320,765 | 1,560,416 | 2,862,093 | 2,619,203 | 2,748,550 | 2,726,760 | +4.1% | 4/6 | -0.8% | 4/6 |
| GET | 16 | 2,444,931 | 3,320,310 | 10,901,828 | 9,855,231 | 10,619,389 | 11,173,984 | +13.4% | 5/6 | +5.2% | 4/6 |
| SET | 16 | 1,958,514 | 2,132,326 | 10,472,230 | 8,636,802 | 9,997,408 | 9,947,148 | +15.2% | 4/6 | -0.5% | 4/6 |
| MSET overlap | 16 | 1,447,778 | 1,491,817 | 3,028,004 | 2,762,577 | 2,871,154 | 3,104,348 | +12.4% | 6/6 | +8.1% | 4/6 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | RedisIO4 | Shared | Hybrid | Balanced | Locks | vs Hybrid | Wins | vs Balanced | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 100.0% | 25.6% | 32.6% | 33.7% | 30.5% | 29.9% | -11.4% | 5/6 | -1.9% | 5/6 |
| MSET hot | 16 | 100.0% | 26.7% | 27.0% | 99.6% | 26.1% | 99.5% | -0.0% | 4/6 | +281.3% | 0/6 |
| MSET skew | 16 | 100.0% | 27.3% | 27.9% | 74.1% | 30.4% | 74.6% | +0.7% | 2/6 | +145.0% | 0/6 |
| MSET colocated | 16 | 100.0% | 26.2% | 30.9% | 99.5% | 27.7% | 25.8% | -74.1% | 6/6 | -7.0% | 4/6 |
| MSET split | 16 | 100.0% | 25.3% | 27.9% | 26.2% | 26.4% | 25.7% | -2.1% | 5/6 | -2.8% | 5/6 |
| MSET cross | 16 | 100.0% | 25.8% | 27.1% | 27.0% | 27.5% | 28.0% | +3.6% | 3/6 | +1.7% | 3/6 |
| GET | 16 | 100.0% | 25.3% | 29.2% | 32.6% | 31.2% | 32.9% | +1.0% | 3/6 | +5.5% | 3/6 |
| SET | 16 | 100.0% | 25.7% | 32.0% | 31.1% | 32.8% | 29.8% | -4.3% | 3/6 | -9.1% | 4/6 |
| MSET overlap | 16 | 100.0% | 25.5% | 26.0% | 99.5% | 27.7% | 99.5% | -0.0% | 2/6 | +259.2% | 0/6 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | RedisIO4 | Shared | Hybrid | Balanced | Locks | vs Hybrid | Wins | vs Balanced | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 1.930 | 5.160 | 1.784 | 1.664 | 1.762 | 1.727 | +3.8% | 2/6 | -2.0% | 3/6 |
| MSET hot | 16 | 0.632 | 2.730 | 0.797 | 0.248 | 0.466 | 0.253 | +2.2% | 1/6 | -45.7% | 6/6 |
| MSET skew | 16 | 0.586 | 3.062 | 0.551 | 0.235 | 0.378 | 0.258 | +10.0% | 1/6 | -31.7% | 6/6 |
| MSET colocated | 16 | 0.572 | 2.583 | 0.394 | 0.262 | 0.283 | 0.252 | -3.8% | 3/6 | -10.9% | 6/6 |
| MSET split | 16 | 0.609 | 2.899 | 0.462 | 0.294 | 0.291 | 0.252 | -14.4% | 4/6 | -13.4% | 4/6 |
| MSET cross | 16 | 0.639 | 2.393 | 0.688 | 0.801 | 0.743 | 0.761 | -5.1% | 2/6 | +2.4% | 2/6 |
| GET | 16 | 0.324 | 1.082 | 0.159 | 0.184 | 0.162 | 0.153 | -17.2% | 5/6 | -5.7% | 5/6 |
| SET | 16 | 0.394 | 1.678 | 0.173 | 0.177 | 0.172 | 0.176 | -0.2% | 3/6 | +2.6% | 2/6 |
| MSET overlap | 16 | 0.591 | 2.466 | 0.711 | 0.250 | 0.470 | 0.237 | -5.3% | 4/6 | -49.6% | 6/6 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | RedisIO4 | Shared | Hybrid | Balanced | Locks | vs Hybrid | Wins | vs Balanced | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 0.799 | 0.463 | 0.255 | 0.107 | 0.283 | 0.383 | +257.9% | 3/6 | +35.3% | 5/6 |
| MSET hot | 16 | 2.199 | 5.547 | 2.399 | 1.059 | 1.695 | 1.287 | +21.5% | 3/6 | -24.1% | 5/6 |
| MSET skew | 16 | 3.531 | 8.811 | 2.367 | 0.455 | 2.299 | 0.695 | +52.7% | 1/6 | -69.8% | 4/6 |
| MSET colocated | 16 | 2.607 | 5.371 | 1.499 | 0.959 | 2.175 | 0.399 | -58.4% | 5/6 | -81.7% | 6/6 |
| MSET split | 16 | 3.203 | 2.071 | 1.243 | 1.283 | 0.587 | 0.359 | -72.0% | 5/6 | -38.8% | 5/6 |
| MSET cross | 16 | 2.619 | 3.759 | 1.859 | 2.183 | 2.115 | 1.943 | -11.0% | 4/6 | -8.1% | 5/6 |
| GET | 16 | 1.247 | 1.599 | 0.383 | 0.443 | 0.395 | 0.395 | -10.8% | 4/6 | +0.0% | 4/6 |
| SET | 16 | 1.471 | 1.975 | 0.767 | 0.883 | 0.723 | 0.331 | -62.5% | 5/6 | -54.2% | 5/6 |
| MSET overlap | 16 | 2.015 | 2.175 | 2.087 | 1.179 | 1.911 | 0.931 | -21.0% | 4/6 | -51.3% | 6/6 |

## Workloads and measurement

The [benchmark](../tests/owner_bench.py) rotates six modes so each
runs first once per case. It reverses case order every other round.
Each of the 324 samples per run gets a fresh server, a 10% warmup and a measured
run. The generators use separate connections for warmup and measurement.
Connection setup and initial placement therefore count toward elapsed time.

- Redis uses Redis OSS 7.2.4 on CPU 8. RedisIO4 uses four I/O threads
  with threaded reads enabled. Both run without persistence. Redis
  executes commands on its main thread.
- Shared keeps sockets on the accepting loop. Hybrid follows the
  original preferred loop. Balanced limits handoffs based on open socket
  counts. Locks uses the [lock-aware directory](../src/affinity.rt).
  All four run the same RattleKV binary with 64 stores.
- Four-thread configurations pin request threads individually to CPUs
  8–11. Four redis-benchmark processes use CPUs 12–15 with 16 clients
  each on loopback. CPU affinity does not reserve these cores on the
  Ryzen AI Max+ 395 host.
- Depth 1 uses 160,000 commands per sample. Depth 16 uses 640,000.
  Random GET and SET use 10,000 keys. Values are 64 bytes. The harness
  checks every random key, resetting the range after SET warmup. MSET
  uses four keys per command, in reverse order on two generators.
  Each group's final values must all come from one valid writer.

### Key placement

The [generator](../tests/shard_writes.py) builds keys with the same
wire length. The base group uses shard numbers 0, 16, 32 and 48.
Generator numbers i run from 0 through 3.

| MSET case | Keys | Shards | Mapping |
|---|---:|---:|---|
| hot | 4 | 4 | All generators write the base group |
| skew | 8 | 8 | Three use the base group, one adds 1 to each shard number |
| colocated | 16 | 16 | Each adds 4 × i, so all groups prefer loop zero |
| split | 16 | 16 | Each adds i, so each group prefers a different loop |
| cross | 4 | 4 | All use shards 0, 1, 2 and 3, forcing the shared path |
| overlap | 16 | 13 | As in colocated for the first three keys, with a distinct fourth key on shard 60 for each generator |

Each layout stays fixed during a measurement. The [live placement
tests](../tests/affinity.py) separately exercise changing groups without
reconnecting. They check reply order, reference counts through observed
placement and single execution of increments. They do not measure
throughput during those transitions.

### Startup and recovery

During round three of the first comparison a server answered PING before the harness could see
the expected number of request threads. The harness now waits up to
five seconds for them, then verifies each CPU assignment before warmup.
We kept the first two complete rounds and restarted the entire third
round with the same binary and schedule. No partial round is included.

## Reproduce

Follow the [build instructions](../README.md#run-locally) and choose
eight available CPUs. The [report tool](../tests/balance_report.py)
checks the schedule and sample counts before generating the tables.
If a run stops between checkpoints, repeat the benchmark command with
`--resume` and the same output path. The harness checks the server
binary hash, environment metadata, workload order and saved round count.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py --hybrid 4 --locks
python3 tests/affinity.py
python3 tests/test_routing_bench.py
python3 tests/owner_bench.py --locks --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --rounds 6 --output build/locks.json
python3 tests/balance_report.py build/locks.json
python3 tests/owner_bench.py --locks-get --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --rounds 12 --output build/locks-get.json
python3 tests/balance_report.py build/locks-get.json
```
