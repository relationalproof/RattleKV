# When to send small replies at pipeline depth 1

**Keep immediate delivery.** Sending small replies in a separate phase
improved GET by 9.3% in the first trial and lost 6.3% on repeat. Reversing
the order helped SET by 2.0% but cost GET 13.2% against the same release.
Only 6.8–7.8% of GET readiness events shared a write phase with another
client in a separate instrumented run.

## What changed

The release handles each ready client through delivery before moving
to the next. [FIFO](../tests/ready-flush.patch) processes the current
batch of ready sockets first, then writes eligible replies in event
order. [Reverse](../tests/reverse-flush.patch) drains the same list
from the end. Both preserve byte order within a connection. Neither
waits for extra events or combines writes across sockets. An early
reply can sit behind work on another connection.

Only batches with multiple events qualify. Replies must fit in 4,096
bytes. Clients with pending writes, more pipeline work or a pending
close keep the normal path. Both builds passed the Rattle build checks
and matched 46,976 RESP2 replies each against Redis 7.2.4.
The [socket test](../tests/test_ready_flush.py) queues 144 clients
before resuming the server, exceeding the 128-event buffer. It checks
binary replies of 4,095, 4,096 and 4,097 bytes, half-closes, fragmented
frames and follow-up pipelines on all three RattleKV builds.

## Paired throughput

All runs use stock Redis 7.2.4 redis-benchmark over loopback with 16
connections, one outstanding request per connection and one server
thread. Each sample measures 80,000 requests after 16,000 warmups.
The [workloads and checks](reuse-matrix.md#data-and-verification)
include 10,000 keys, 64-byte values, hit-only SISMEMBER and a fixed
tenth intersection hit at position 21.

Each entry gives the median of the first server's throughput divided by
the second's minus one, followed by wins. Pairs share a round, seed
and CPU placement. Rates use elapsed wall time including generator
startup and exit. The [report](../tests/ready_flush_report.py) also
compares the client's internal rates. Each column uses its own paired
ratios, so differences between columns need not match a third column.

### Trial 1 with all six server orders

[CPUs 14/13](ready-flush-14.json) ran first, then
[4/5](ready-flush-4.json), server CPU first.

| Command | Release vs Redis | FIFO vs release | FIFO vs Redis |
|---|---:|---:|---:|
| SET | -6.9% (4/12) | -0.3% (5/12) | -10.5% (2/12) |
| GET | -3.8% (5/12) | +9.3% (7/12) | -1.0% (6/12) |
| SADD | +1.6% (6/12) | +0.3% (6/12) | +0.4% (6/12) |
| SISMEMBER | -3.8% (6/12) | +0.9% (6/12) | +3.6% (6/12) |
| SINTERCARD LIMIT 10 | -3.1% (4/12) | +3.3% (9/12) | +4.0% (8/12) |

### Trial 2 with four balanced server orders

[CPUs 4/5](reverse-flush-4.json) ran first, then
[14/13](reverse-flush-14.json). Each server ran in each position
once and followed each other server once per workload and placement.

| Command | Release vs Redis | FIFO vs release | FIFO vs Redis | Reverse vs release | Reverse vs Redis |
|---|---:|---:|---:|---:|---:|
| SET | +8.3% (6/8) | -2.1% (3/8) | -1.4% (3/8) | +2.0% (5/8) | +14.2% (7/8) |
| GET | +16.2% (6/8) | -6.3% (2/8) | +4.2% (5/8) | -13.2% (2/8) | +7.5% (5/8) |
| SADD | +1.5% (6/8) | -7.9% (3/8) | +1.2% (4/8) | -5.5% (3/8) | +1.0% (4/8) |
| SISMEMBER | -2.5% (4/8) | +0.6% (4/8) | -7.6% (2/8) | +0.2% (4/8) | -8.1% (2/8) |
| SINTERCARD LIMIT 10 | +11.1% (8/8) | -5.2% (1/8) | +4.4% (5/8) | -8.3% (1/8) | +1.7% (5/8) |

Reverse reduced SET p99 by 112 µs and increased GET p99 by 124 µs
against the release, using median same-round differences. FIFO's GET
p99 changed by −208 µs in the first trial and +152 µs on repeat.

Host utilization was high. Median busy fractions on server placements
14 and 4 were 99.2% and 98.2% in trial 1 and 90.0% and 96.7% in trial 2.
The unchanged release swung from trailing Redis on GET to leading by
16.2%. These small samples cannot establish a stable advantage.

## Where the time went

SISMEMBER trailed Redis in both trials despite lower CPU use. These
are release minus Redis medians of paired differences in ns per command.
Residual time is wall time less server CPU and runnable queue time from
Linux scheduler counters. It includes blocking and measurement overhead.
It cannot identify a particular syscall. Medians are independent.

| SISMEMBER | Wall | Server CPU | Server run queue | Residual |
|---|---:|---:|---:|---:|
| Trial 1 | +235 | −304 | +101 | +325 |
| Trial 2 | +158 | −487 | +115 | +485 |

A useful follow-up is to measure both endpoints' wakeups on quieter
cores with this same client before tuning set lookup.

## How often could we group replies?

A [separate FIFO build](../tests/ready-counts.patch) counted events
across three runs per workload on [14/13](ready-counts-14.json) and
[4/5](ready-counts-4.json). Only complete intervals of 1,024 returns
from the server's poll wrapper enter the totals. Empty internal retries
do not count. The grouped share counts deferred clients in groups of
two or more divided by all returned events, including connection events.
A single event can process multiple commands.

| Command | Events per return on 14 | Grouped on 14 | Events per return on 4 | Grouped on 4 |
|---|---:|---:|---:|---:|
| SET | 1.09 | 13.2% | 1.09 | 13.9% |
| GET | 1.05 | 7.8% | 1.05 | 6.8% |
| SADD | 1.07 | 10.4% | 1.10 | 14.2% |
| SISMEMBER | 1.06 | 8.9% | 1.08 | 11.0% |
| SINTERCARD LIMIT 10 | 1.17 | 20.6% | 1.08 | 10.4% |

## Reproduction

Use the [project prerequisites](../README.md). Run from the repo root
and replace CPU pairs as needed. Each build works on a temporary copy.

```sh
set -eu
unset RATTLEKV_POLL_BUDGET
./build-redis.sh
for name in ready-flush reverse-flush ready-counts
do
    work=$(mktemp -d build/flush_XXXXXXXX)
    cp -R src proofs BUILD.bazel "$work/"
    git apply --directory "$work" tests/ready-flush.patch
    if [ "$name" != ready-flush ]; then
        git apply --directory "$work" "tests/$name.patch"
    fi
    ./build.sh "//$work:rattlekv"
    cp "bazel-bin/$work/rattlekv" "build/$name"
    rm -rf -- "$work"
done
for name in ready-flush reverse-flush
do
    python3 tests/check.py --baseline "build/$name"
done
python3 -m unittest discover -s tests -p 'test_ready*.py'

run_trial() {
    server=$1 client=$2 output="build/$3-$1.json"
    shift 3
    python3 tests/ready_flush.py --server-cpu "$server" --client-cpu "$client" \
        --candidate build/ready-flush --output "$output" "$@"
}
run_trial 14 13 ready-flush
run_trial 4 5 ready-flush
run_trial 4 5 reverse-flush --reverse build/reverse-flush
run_trial 14 13 reverse-flush --reverse build/reverse-flush
python3 tests/ready_counts.py --server-cpu 14 --client-cpu 13 \
    --binary build/ready-counts --output build/ready-counts-14.json
python3 tests/ready_counts.py --server-cpu 4 --client-cpu 5 \
    --binary build/ready-counts --output build/ready-counts-4.json
```

Read the archives below or replace `results` with `build` for local runs.

```sh
python3 tests/ready_flush_report.py results/ready-flush-*.json
python3 tests/ready_flush_report.py results/reverse-flush-*.json
for file in results/ready-counts-*.json
do
    python3 tests/ready_counts.py --output "$file"
done
```
