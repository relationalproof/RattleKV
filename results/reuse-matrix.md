# GET, writes and set operations with two benchmark clients

Using the experimental Reuse client, RattleKV led Redis 7.2.4 on
all eight workloads on both CPU placements. With stock redis-benchmark,
**SET, GET and SISMEMBER trailed on both placements**. No workload
trailed consistently across both clients. These are loopback results
at pipeline depth 1. Neither server changed during the study.

## Matched throughput

Each percentage is the median of same-round RattleKV/Redis
command rate ratios minus one. Parentheses give RattleKV wins. Each
pair used the same workload, client, seed and CPU placement. The
first two columns pool both placements. The final two show whether
the Reuse gains repeated on different cores.

| Command | Stock | Reuse | Reuse on CPU 14 | Reuse on CPU 4 |
|---|---:|---:|---:|---:|
| SET | -1.6% (6/16) | +35.5% (16/16) | +37.9% (8/8) | +33.1% (8/8) |
| GET | -4.7% (4/16) | +24.8% (14/16) | +21.3% (6/8) | +32.1% (8/8) |
| HSET | -0.1% (8/16) | +20.5% (15/16) | +21.0% (7/8) | +18.6% (8/8) |
| HGET | -0.2% (6/16) | +27.3% (16/16) | +30.1% (8/8) | +24.8% (8/8) |
| SADD | +1.4% (8/16) | +13.7% (15/16) | +18.0% (8/8) | +13.1% (7/8) |
| SISMEMBER | -2.1% (5/16) | +15.2% (16/16) | +14.7% (8/8) | +15.2% (8/8) |
| MSET × 4 | +30.4% (15/16) | +75.7% (16/16) | +75.5% (8/8) | +77.2% (8/8) |
| SINTERCARD LIMIT 10 | +1.9% (10/16) | +23.9% (14/16) | +28.5% (7/8) | +21.0% (7/8) |

## Rates, server CPU and tail latency

The following medians pool the 16 samples per cell. A p99 column
gives the median of the 16 client-reported p99s in µs. It describes
the benchmark's latency measurement on that client. It does not cover
the entire cycle through the next send. The server CPU columns use
main-thread execution time from Linux schedstat, in µs per command.

### Stock

| Command | RattleKV/s | Redis/s | RattleKV CPU | Redis CPU | RattleKV p99 | Redis p99 |
|---|---:|---:|---:|---:|---:|---:|
| SET | 161,657 | 168,972 | 2.980 | 3.418 | 439 | 651 |
| GET | 163,510 | 171,183 | 3.036 | 3.373 | 511 | 607 |
| HSET | 165,827 | 167,452 | 2.921 | 3.340 | 455 | 611 |
| HGET | 163,383 | 164,513 | 2.990 | 3.309 | 535 | 623 |
| SADD | 164,990 | 170,343 | 2.935 | 3.228 | 579 | 583 |
| SISMEMBER | 162,318 | 174,619 | 2.936 | 3.184 | 611 | 527 |
| MSET × 4 | 168,200 | 126,800 | 3.129 | 5.324 | 507 | 819 |
| SINTERCARD LIMIT 10 | 164,370 | 165,415 | 2.999 | 3.484 | 515 | 731 |

### Reuse

| Command | RattleKV/s | Redis/s | RattleKV CPU | Redis CPU | RattleKV p99 | Redis p99 |
|---|---:|---:|---:|---:|---:|---:|
| SET | 292,351 | 217,658 | 1.885 | 2.874 | 159 | 267 |
| GET | 289,020 | 220,604 | 1.876 | 2.749 | 191 | 255 |
| HSET | 275,501 | 232,874 | 1.916 | 2.603 | 235 | 211 |
| HGET | 290,016 | 224,535 | 1.923 | 2.718 | 167 | 263 |
| SADD | 271,365 | 239,536 | 1.869 | 2.417 | 351 | 239 |
| SISMEMBER | 280,448 | 240,165 | 1.853 | 2.375 | 179 | 263 |
| MSET × 4 | 248,592 | 136,986 | 2.259 | 5.078 | 255 | 639 |
| SINTERCARD LIMIT 10 | 277,080 | 222,978 | 1.971 | 2.902 | 215 | 163 |

## What still needs work

* **Stock client.** RattleKV won 62 of 128 pairs. It trailed on SET by
  2.7% and 0.9%, on GET by 6.1% and 1.8%, and on SISMEMBER by 2.0%
  and 2.1% on CPUs 14 and 4 respectively. Server CPU cost was lower
  for all three in the pooled medians. HSET and HGET were within 0.2%
  overall and changed direction across placements.
* **Reuse client.** RattleKV won 122 of 128 pairs. MSET had the largest
  lead and won every pair. SADD had the smallest lead. It is worth
  separating new insertions from duplicates in a follow-up, since
  seven of every eight requests here repeated an existing member.
* **SINTERCARD LIMIT 10.** With the tenth match fixed at position 21,
  the stock result varied from +2.4% on CPU 14 to −0.7% on CPU 4.
  With Reuse, RattleKV led on both and won 14 of 16 pairs. The two
  standalone Reuse p99 medians above favor Redis. Pairing within rounds
  gives a median RattleKV minus Redis p99 of −12 µs, with RattleKV
  slower in seven pairs. A consistent tail advantage remains unproven.

The four blocks had median host CPU utilization between 91.9% and
99.4%. The 512 timed runs covered 40,960,000 commands. A ratio of
two standalone medians can differ from the median paired change,
especially when the host load varies. The [GET timing study](get-immediate.md)
shows why the client matters. These measurements cannot isolate a
server-side cause for every gap or establish performance on an idle host.

## How to read the comparison

Both servers use the same client in each pair. Stock is the original
redis-benchmark 7.2.4. [Reuse](get-immediate.md) is a diagnostic build
of that client. After a reply it tries the next write immediately and
keeps the read event registered on success. It changes how traffic
arrives. The servers and polling settings are unchanged.

The [driver](../tests/reuse_matrix.py) pins a single generator and each
server in turn. It runs 16 persistent connections on loopback with
one request outstanding per connection. Redis 7.2.4 has persistence
disabled. Each timed command runs 80,000 times after a 16,000-request
warmup. The aggregate rate uses wall time from generator launch to
observed exit. The [report](../tests/reuse_matrix_report.py) also checks
the client's internal timing and reports client CPU costs.

We used two placements on the same AMD Ryzen AI MAX+ 395. The first
four rounds ran on [14/13](reuse-matrix-14.json) and then
[4/5](reuse-matrix-4.json) (server/client). The next four ran on
[4/5](reuse-matrix-repeat-4.json) and then
[14/13](reuse-matrix-repeat-14.json). Each server/client combination
occupies every position and follows each other combination once per
four rounds within each workload group. No runs were discarded.
Short development checks overlapped some samples. All results are
specific to this busy host and workload.

## Data and verification

The benchmark uses a different seed each round and the same seed
across both server and client choices. The eight seeds were selected
for full coverage of 10,000 indices within 80,000 draws using glibc
random(). Runs fail if the subsequent state checks find missing writes.
Each group uses a fresh server. A read follows its corresponding
verified write, with its own warmup. All data checks run outside timing.

| Group | Workload and checks |
|---|---|
| SET and GET | Overwrite 10,000 preloaded 16-byte keys with 64-byte strings. Reset after SET warmup. Check all values after each command run. |
| HSET and HGET | Overwrite 10,000 fields in one hash. Check every 64-byte value and the hash length. |
| SADD and SISMEMBER | Start the timed SADD with an empty set. Of 80,000 attempts, 10,000 insert distinct 64-byte members. Verify cardinality and every membership. SISMEMBER measures hits. |
| MSET × 4 | Each request contains four independently drawn keys with replacement and four 64-byte values. Reset after warmup and verify the final value of every key. The rate counts MSET commands. |
| SINTERCARD LIMIT 10 | Use sets of 10,000 and 1,000 members with 500 in common. [Control iteration order](../tests/limit_bench.py) so the tenth hit occurs at position 21. Check the small set's order, all 500 intersection members and the limited count before and after. |

[Integration tests](../tests/test_reuse_matrix.py) independently check
Redis command counters for 16,003 requests per workload and client,
including the partial final batch. The timing runs check final data
and do not record each individual reply.

## Reproduction

Use the [client build prerequisites](get-immediate.md#reproduction)
and choose two available CPU pairs on Linux. These clients use the
glibc random sequence and Linux pidfds.

```sh
set -eu
./build.sh
./build-redis.sh
./experiments/get/build.sh --reuse
unset RATTLEKV_POLL_BUDGET
python3 -m unittest discover -s tests -p 'test_reuse_matrix.py'
for cpu in 14 4
do
    client=13
    if [ "$cpu" = 4 ]; then client=5; fi
    python3 tests/reuse_matrix.py --server-cpu "$cpu" --client-cpu "$client" \
        --output "build/reuse-matrix-$cpu.json"
done
for cpu in 4 14
do
    client=13
    if [ "$cpu" = 4 ]; then client=5; fi
    python3 tests/reuse_matrix.py --repeat --server-cpu "$cpu" --client-cpu "$client" \
        --output "build/reuse-matrix-repeat-$cpu.json"
done
```

Validate the archived runs and print the pooled and per-placement comparisons.

```sh
python3 tests/reuse_matrix_report.py --combine results/reuse-matrix-*.json
for cpu in 14 4
do
    python3 tests/reuse_matrix_report.py --combine "results/reuse-matrix-$cpu.json" \
        "results/reuse-matrix-repeat-$cpu.json"
done
```
