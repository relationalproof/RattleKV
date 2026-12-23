# RattleKV

RattleKV is an experimental in-memory key-value server written in
[Rattle](https://github.com/anthropics/rattle). It supports strings, hashes,
sets and lists over a subset of Redis's RESP2 protocol. It defaults to
one Linux event loop and has experimental multi-core modes. The project
combines AnTT proofs of storage operations with differential tests against
Redis OSS 7.2.4.

[Run locally](#run-locally) · [Commands](#supported-commands) · [Verification](#what-is-verified) · [Benchmarks](#performance)

> [!WARNING]
> Use only with trusted local clients and disposable data. RattleKV listens on
> `127.0.0.1`, has no authentication or persistence, and loses all data on exit.
> Memory use and connection count are unbounded.

## Run locally

You need x86-64 Linux with AVX2 and a bootstrapped Rattle checkout. The
tested [Rattle revision](https://github.com/anthropics/rattle/commit/3237c1496bb7566637d2bacf51c67d8c984d4e56)
is `3237c149`. If you need to build the compiler,
[follow the bootstrap instructions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md#building-from-source)
first. This can take several hours.

Set `RATTLE_DIR` to the directory containing `build/rattle`. The build uses
`$RATTLE_DIR/build/bazel` or `bazel` on your PATH.

```sh
git clone https://github.com/relationalproof/RattleKV.git
cd RattleKV
export RATTLE_DIR="$HOME/Projects/rattle/rattle"
./build.sh
./bazel-bin/rattlekv 6380
```

In a second terminal, use `redis-cli` in RESP2 mode. The default server port
is 6380. Stop the server with Ctrl+C.

```sh
redis-cli -2 -p 6380 SET job pending NX EX 60
redis-cli -2 -p 6380 SET job running XX GET KEEPTTL
redis-cli -2 -p 6380 INCR attempts
redis-cli -2 -p 6380 MGET job attempts
```

On an empty server, the second SET returns `pending` and keeps the original
deadline. MGET then returns `running` and `1`. If you need a client, run
`./build-redis.sh` and use `build/redis-7.2.4/src/redis-cli`.

### Try base pages on Linux

To test LPUSH latency under memory pressure, start a fresh server with
[transparent huge pages disabled for this process](results/lpush-latency.md).
The Python 3 launcher preserves the server's environment and leaves the
host configuration unchanged.

```sh
./run-base-pages.py 6380
```

### Try hybrid lists

The [hybrid experiment](results/hybrid-lists.md) keeps a single deque
until a push takes the list past 512 elements. It moves the full deque
into [segmented storage](results/verified-blocks.md) and reads ranges
one block at a time. A promoted list stays segmented until deletion.
Build it separately and use a different port to keep the default server
running.

```sh
./experiments/blocks/build.sh --hybrid
./run-base-pages.py --binary build/rattlekv-hybrid-lists 6381
```

The optional [Access variant](results/list-access.md) uses the same
storage with a fixed-length LINDEX matcher and direct short replies.
It reduced LINDEX user instructions by 13.9% and RPOP by 2.2% in one
instrumented run. LRANGE throughput fell in both comparisons with
Hybrid.

```sh
./experiments/blocks/build.sh --access
./run-base-pages.py --binary build/rattlekv-access 6382
```

The [Joined experiment](results/list-replies.md) keeps the Access
scalar path. For LRANGE and counted pops it writes each separator
with the following bulk header. Across two runs, it used 16.1% less
server CPU time than Hybrid on a 16-element uniform range and 14.7%
less with mixed element sizes. Throughput varied on a busy shared
host. The `--match` and `--scalar` builds isolate the earlier changes.

```sh
./experiments/blocks/build.sh --joined
./run-base-pages.py --binary build/rattlekv-joined 6383
```

### Try multiple workers

To try [sharded epoll](docs/internals.md#experimental-epoll-workers),
stop the first server and start a fresh process. Use multiple connections
to exercise more than one worker.

```sh
RATTLEKV_WORKERS=4 ./bazel-bin/rattlekv 6380
```

The experimental mode accepts 1–64 workers sharing 64 key shards. Each
connection stays on one worker. A multi-key command locks all the shards
it touches. Integration tests cover locking and scheduling. The AnTT
proofs cover individual storage operations.

To try [shard ownership](docs/internals.md#experimental-shard-owners),
start the server with only `RATTLEKV_OWNERS` set. A connection can move to
the loop responsible for the keys it repeatedly writes in a pipeline.

```sh
RATTLEKV_OWNERS=4 ./bazel-bin/rattlekv 6380
```

[Hybrid sharding](docs/internals.md#experimental-hybrid-sharding) keeps 64
shared shards and can move a connection after repeated writes to the
same shards. Lock contention lowers the handoff threshold.

```sh
RATTLEKV_HYBRID=4 ./bazel-bin/rattlekv 6380
```

[Single-store dispatch](docs/internals.md#experimental-single-store-dispatch)
keeps sockets on their accepting loops by default. With four threads, three handle
network I/O and one executes every command, including reads.

```sh
RATTLEKV_DISPATCH=4 ./bazel-bin/rattlekv 6380
```

To let the owner execute the first half of a ready list while the I/O
loop reads the second, enable [double buffering](docs/internals.md#double-buffered-dispatch).

```sh
RATTLEKV_DISPATCH=4 RATTLEKV_DISPATCH_BUFFERS=2 ./bazel-bin/rattlekv 6380
```

To read another ready list while one batch is still with the owner,
set [`RATTLEKV_DISPATCH_BUFFERS=rolling`](docs/internals.md#rolling-dispatch).
This experiment keeps the same two-buffer limit.

To try the same overlap only for larger batches when the owner has
no reply ready, set [`RATTLEKV_DISPATCH_BUFFERS=adaptive`](docs/internals.md#adaptive-dispatch).

To assign new clients to the loop with the fewest open connections,
add [`RATTLEKV_DISPATCH_ACCEPT=balanced`](docs/internals.md#dispatch-connection-placement).
Existing connections stay on their assigned loops.

To try [RESP parsing on I/O threads](docs/internals.md#parsing-on-io-threads),
add `RATTLEKV_DISPATCH_PARSE=io` to any Dispatch configuration.
The owner still executes all commands. Parsing on the owner remains
the default.

Choose one mode at a time. Unset all four counts and their optional
settings to return to the default single loop.

To limit handoffs to loops that already have many clients, enable
[load-aware handoff](docs/internals.md#load-aware-handoff) with Hybrid.
The experiment counts open sockets, including idle clients.

```sh
RATTLEKV_HYBRID=4 RATTLEKV_HYBRID_BALANCE=1 ./bazel-bin/rattlekv 6380
```

For sustained writes, [lock-aware routing](docs/internals.md#lock-aware-routing)
groups clients using overlapping shards and spreads independent writers
across loops. This policy can put all traffic for a hot shard on one loop.

```sh
RATTLEKV_HYBRID=4 RATTLEKV_HYBRID_BALANCE=locks ./bazel-bin/rattlekv 6380
```

### Try a hash

Store related fields under one key. On a fresh key HSET returns `2`.
HMGET returns `pending`, a null entry and `alice` in the requested order.

```sh
redis-cli -2 -p 6380 HSET job:42 owner alice state pending
redis-cli -2 -p 6380 HMGET job:42 state missing owner
redis-cli -2 -p 6380 HSETNX job:42 owner bob
redis-cli -2 -p 6380 HGET job:42 owner
```

The conditional write returns `0` because the field exists. HGET still
returns `alice`.

### Try a set

Track which workers are online and which are idle. On fresh keys the
first SADD returns `2` because it counts `alice` only once.

```sh
redis-cli -2 -p 6380 SADD online alice bob alice
redis-cli -2 -p 6380 SADD idle bob chris
redis-cli -2 -p 6380 SINTER online idle
redis-cli -2 -p 6380 SINTERCARD 2 online idle LIMIT 1
redis-cli -2 -p 6380 SDIFFSTORE busy online idle
redis-cli -2 -p 6380 SMEMBERS busy
```

Only `bob` is both online and idle. SDIFFSTORE saves the online workers
who are absent from idle, so the last command returns `alice`.

### Try a list

Use LPUSH and RPOP as a FIFO queue. LPUSH inserts each argument at the
front, so the first range returns `third`, `second`, `first` in that order.

```sh
redis-cli -2 -p 6380 LPUSH jobs first second third
redis-cli -2 -p 6380 LRANGE jobs 0 -1
redis-cli -2 -p 6380 RPOP jobs 2
redis-cli -2 -p 6380 RPUSH jobs fourth
redis-cli -2 -p 6380 LPOP jobs
redis-cli -2 -p 6380 LLEN jobs
```

RPOP returns `first` and `second`. After the next push, LPOP returns
`third` and only `fourth` remains.

## Supported commands

| Operation | Commands | Behavior |
| --- | --- | --- |
| Connection | `PING`, `ECHO` | Optional message for PING |
| Strings | `GET`, `SET`, `GETEX` | SET supports NX, XX, GET, KEEPTTL and the four expiry options. GETEX can set a deadline or clear it with PERSIST. |
| Hash writes | `HSET`, `HSETNX`, `HMSET`, `HDEL` | HSET accepts up to 15 pairs and counts new fields. Deleting the last field removes the key. |
| Hash reads | `HGET`, `HMGET`, `HGETALL`, `HLEN`, `HEXISTS`, `HSTRLEN` | HMGET accepts up to 30 fields. HGETALL returns field/value pairs in unspecified order. |
| List writes | `LPUSH`, `RPUSH` | Insert up to 30 binary elements at one end and return the new length. |
| List reads | `LLEN`, `LINDEX`, `LRANGE` | Ranges include both endpoints. Negative indexes count from the tail. |
| List pops | `LPOP`, `RPOP` | Return one bulk string or, with a count, an array in removal order. Removing the last element deletes the key. |
| Set writes | `SADD`, `SREM`, `SMOVE` | Add or remove up to 30 members. SMOVE transfers one member atomically. |
| Set reads | `SISMEMBER`, `SMISMEMBER`, `SCARD`, `SMEMBERS` | SMISMEMBER follows argument order. SMEMBERS returns unique members in unspecified order. |
| Set operations | `SINTER`, `SUNION`, `SDIFF`, `SINTERCARD` | Missing keys act as empty sets. SINTERCARD accepts LIMIT. Zero means unlimited. |
| Store a set | `SINTERSTORE`, `SUNIONSTORE`, `SDIFFSTORE` | Replace the destination and clear its TTL. An empty result deletes the destination. |
| Byte reads | `STRLEN`, `GETRANGE`, `SUBSTR` | Ranges include both endpoints. Negative offsets count from the end. |
| Byte writes | `APPEND`, `SETRANGE` | Preserve the deadline. SETRANGE fills gaps with zero bytes. |
| Read and modify | `GETDEL`, `GETSET` | Return the previous value and delete or replace it in one command. |
| Timed writes | `SETEX`, `PSETEX` | Set a value with a positive lifetime in seconds or milliseconds. |
| Conditional writes | `SETNX`, `MSETNX` | All keys must be absent. A single conflict prevents every write. |
| Multiple keys | `MGET`, `MSET` | Up to 31 reads or 15 key-value pairs. MSET validates all pairs before writing. The last duplicate wins. |
| Counters | `INCR`, `DECR`, `INCRBY`, `DECRBY` | Signed 64-bit decimal values. A missing counter starts at zero. |
| Keys | `TYPE`, `EXISTS`, `DEL` | EXISTS counts duplicate arguments. DEL counts actual removals. |
| Expiry | `EXPIRE`, `PEXPIRE`, `EXPIREAT`, `PEXPIREAT`, `PERSIST` | Relative or absolute deadlines in seconds or milliseconds. The four expiry setters accept NX, XX, GT and LT conditions. |
| Time queries | `TTL`, `PTTL`, `EXPIRETIME`, `PEXPIRETIME` | Remaining time or an absolute timestamp. Missing keys return `-2` and persistent keys return `-1`. |

The four expiry options for SET and GETEX are `EX`, `PX`, `EXAT` and `PXAT`.
Plain SET and MSET clear old deadlines. Failed conditional writes and
counter changes preserve them. Expiry applies to a whole key.
Field updates, member changes and list pushes or pops preserve its
deadline. Removing the last item deletes the key. GET on a collection
returns WRONGTYPE, while MGET returns a null entry for that key.

The [RESP2 parser](src/resp.rt) accepts arrays of bulk strings, including
binary keys and values, fragmented requests and pipelines. Each encoded
request is limited to 1 MiB and 32 arguments including the command.
Stored strings also have a 1 MiB limit, including after APPEND or SETRANGE.
Collections can grow across many requests. Large ranges, counted pops,
HGETALL and set operations can buffer a full reply and delay other clients.
Invalid frames close the connection. Error text can differ from Redis.
Command names must match in full, ignoring ASCII case. RattleKV rejects
a trailing NUL byte even when Redis 7.2.4 accepts the command.

Only `CONFIG GET save` and `CONFIG GET appendonly` are implemented for
`redis-benchmark`. Blocking list commands, inline commands, RESP3, other
Redis data types, scripting, replication and clustering are outside the current scope.

## What is verified

- [Storage contracts](src/kv.rt) prove lookup, membership, overwrite and
  removal against Rattle's standard library map model. Updating or removing
  one key preserves the values of all other keys. Hash contracts cover
  installing a hash and distinguishing a new field from an overwrite.
  Set contracts cover installing a set, adding a member and reporting
  whether the member was previously absent. List contracts cover installing
  a deque and the element order and length after a single push or pop.
- The experimental [block list](experiments/blocks/src/lib.rt) proves
  push, pop, length, promotion and range lookup against one sequence.
  [AnTT lemmas](experiments/blocks/proofs/Lib.antt) connect the physical
  blocks to the sequence. Run `python3 tests/proofs.py --blocks` to check
  13 deliberately broken implementations.
- [Bounds and command contracts](src/bounds.rt) cover decimal length parsing,
  bulk payload endpoints, string growth, MSET pair counts, the NX/XX decision,
  the bounds and update rules for both adaptive polling modes, and the
  admission threshold and loop ranking for hybrid handoffs.
- [Differential and integration tests](tests/check.py) exercise the full server.
  The suite compares 46,976 RESP2 replies with Redis. For unordered replies,
  it validates framing and compares hash pairs or set members. Tests cover
  concurrent writes, backpressure, expiration and pipelines up to depth 512.

The proofs cover specific functions. Network handling, complete command
semantics and Redis compatibility rely on tests. See the
[internals and testing guide](docs/internals.md) for proof boundaries,
memory behavior and polling controls.

### Run the checks

After building RattleKV, the following commands build the pinned Redis
reference locally, run both servers on temporary ports and check twenty-one
deliberately broken implementations against their expected proof failures.
You need Python 3.10+, curl, tar, sha256sum, GNU make and a C toolchain.

```sh
./build-redis.sh
python3 tests/check.py
python3 tests/proofs.py
```

## Performance

[SISMEMBER with stock redis-benchmark](results/sismember-wait.md)
trailed Redis 7.2.4 by 2.9% with one generator (3/16 wins). Splitting
the same 16 connections over two generator CPUs at pipeline depth 1
put RattleKV 14.4% ahead (15/16 wins). The second process increased
total client CPU per request and reduced server context switches.

[Small reply scheduling](results/ready-flush.md) tested two ways to
defer writes across ready sockets with stock redis-benchmark. At
pipeline depth 1, only 6.8–7.8% of GET events shared a write phase.
The initial 9.3% GET gain became a 6.3% loss on repeat. The release
keeps immediate delivery.

[Eight P1 workloads with two clients](results/reuse-matrix.md) compared
RattleKV and Redis 7.2.4 over 16 loopback connections. With stock
redis-benchmark, SET, GET and SISMEMBER lagged on both CPU placements.
With the experimental Reuse client, RattleKV led on all eight workloads
by 13.7–75.7% in the pooled comparisons. SINTERCARD LIMIT 10 led by
1.9% with Stock and 23.9% with Reuse. The host was heavily loaded.

[Client event registration](results/get-immediate.md) changed the GET
comparison at pipeline depth 1. With 16 connections on a busy host,
RattleKV trailed Redis 7.2.4 by 4.4–5.0% using stock redis-benchmark.
An experimental client that kept read events registered gave
RattleKV a 29.2–31.5% lead. Both servers used the same client in
each comparison. The server code stayed unchanged.

[GET packet timestamps](results/get-stamps.md) showed 6.51–12.10 µs
shorter mean loopback turnaround than Redis with one generator and
16 connections. The generator then took 6.71–13.09 µs longer to read
the reply and send the next request on the sampled connection. In
stock runs RattleKV trailed by 3.1–5.3% with one generator and led by
1.6–17.9% with two on a heavily loaded host.

[GET with one or two load generators](results/get-wait.md) kept 16
connections at pipeline depth 1. With one generator RattleKV trailed
Redis 7.2.4 by 4.6–6.1% on a busy host. With two generators on separate
CPUs it led by 14.5–20.6% and won all 16 pairs. Both servers used
one logical CPU at a time.

[Profiling GET](results/get-stages.md) found that a 64-byte hit spent
about 145 instructions on lookup and 137 on encoding the reply in
replay. Direct writes saved 17 instructions but lost throughput at
pipeline depth 1 in both trials. On the busy test host the default
beat Redis 7.2.4 in all 12 rounds at depth 16 and 4 of 12 at depth 1.

[Spacing epoll checks with PAUSE](results/gap.md) cut calls per ready
return by 45–59% versus Burst in PING and SINTERCARD diagnostics.
Server CPU per command rose about 1–2% across four continuous trials.
Fixed remains the default.

[Two-stage polling](results/stage.md) kept the first 96 checks and
shortened follow-up windows to 80–88. Against Burst it saved 8.8–9.4%
CPU per command and lost 4.2–8.3% throughput in two continuous trials
with Redis. Stage exceeded Redis throughput by 21.8–29.4% in those
trials. Fixed remains the default.

[Shortening the polling window](results/poll-rate.md) saved 17–22% of
CPU per command versus Burst under continuous load. Three of four
trials lost throughput. Only 15–18% of initial sampling windows found
work within 64 checks, compared with 82–88% within 96.

[Experimental burst polling](results/burst.md) improved throughput
by 6.2–14.6% over the default for a single client issuing continuous
requests. It cost 21–30% more server CPU per request and improved
p99.9 in 5 of 10 pairs. The default stays unchanged.

[Tracing millisecond replies](results/list-wakeup.md) linked 91.4% of
2,327 slow loopback replies to runnable threads waiting for CPU time
on a busy host. With tracing off, the release had lower p99.9 than
Redis 7.2.4 in 11 of 12 comparisons across PING and three list commands.

[Complete list reply latency](results/list-tail.md) compares p99 and
p99.9 at pipeline depths 1 and 16. With a pause between requests,
Joined had lower p99.9 than Redis in 17 of 20 pairs and lower p99.9
than the release in 9 of 20. Host utilization varied throughout the
runs. Joined remains opt-in.

[Hybrid lists](results/hybrid-lists.md) saved 47.2 MiB at 1,280,000
elements and matched the release within 4 KiB for 65,536 one-item
lists. LPUSH, RPOP, LINDEX and cross-block LRANGE reached 1.94–4.16×
Redis 7.2.4 throughput on a busy shared host. RPOP and LINDEX used
more CPU per command than the release in both runs. The release
keeps its single deque.

[LPUSH with base pages](results/lpush-latency.md) reached 2.70–2.87
million commands/s on one CPU at pipeline depth 16, or 2.61–2.72× Redis
7.2.4. Its worst-generator p99 was lower than Redis in all 16 pairs.
The shared host was over 99% busy at the median. A separate comparison
showed a p99 increase against the default, so the launcher is opt-in.

[Direct RESP count encoding](results/collection-counts.md) reduced
store-owner instructions by 16–18% for HSET, SADD and LPUSH. At
pipeline depth 16, aggregate single-core throughput reached 1.79×,
1.65× and 1.34× Redis 7.2.4 respectively. LPUSH still had higher
tail latency than Redis. Host utilization exceeded 97% at the median
in both the single-core and four-core comparisons.

[Checking for a byte vector first](results/bytes-first.md) improved
aggregate throughput by 5.7% and 6.3% on two CPU groups. Four-key
MSET with 64-byte values over 262,144 resident keys reached
2.03–2.20 million commands/s, or 5.30–5.51× Redis 7.2.4 IO4 at
pipeline depth 16. The new server won eight of nine pairs against
the previous build. One round regressed by 35.5%.

[Adding an unused string variant](results/unused-short.md) increased
median paired cycles by 3.0–5.7% on two CPUs for four-key MSET
over 262,144 keys. Restoring the 64-bit tag load still cost
6.3–6.6% against the original build. All three stored 64-byte
values as vectors with the same 56-byte map entry stride.

[Fixed-input MSET replay](results/short-replay.md) reproduced a
3.3–5.9% increase in user cycles for the short-string prototype
with 262,144 keys and 64-byte values. Bypassing the length check
saved about 10 instructions per command but did not recover the
lost cycles. The isolated lookup and copy stages showed no
consistent regression.

[Storing short strings in the map](results/short-values.md) saved
about 4 MiB for 262,144 resident 16-byte values. Paired four-key MSET
throughput was flat on one CPU group and rose 13.4% on another. At
64 bytes it fell by 16.4% and 5.8%. The prototype remains a test
patch. The retained server reached 3.50× and 5.34× Redis 7.2.4 IO4
for 16-byte and 64-byte values respectively at pipeline depth 16.

[Random four-key MSET](results/mset-cache.md) over 262,144 resident
keys reached 891,068 commands/s at the median and 6.21× Redis 7.2.4
IO4 by paired throughput. Both servers used four CPUs and pipeline
depth 16. In isolated replay, visiting those keys in insertion order
reduced user cycles by 29.9% compared with a strided sweep. This
measures the effect of workload order. Server behavior is unchanged.

[Long four-core MSET tests](results/mset-expiry.md) measured 5.47×
and 6.45× Redis 7.2.4 with threaded reads on two CPU groups. Each
command wrote four keys at pipeline depth 16. The previous 8.1%
increase in owner cycles did not repeat consistently. We reverted
an experimental deadline check that saved instructions but lost
7.3% and 7.6% of paired throughput in longer trials.

[SET GET and its NX and XX forms](results/set-get.md) now use
24.3–26.6% fewer user instructions than the previous build. At
pipeline depth 16, median paired throughput was 2.80×, 2.55× and
2.82× Redis 7.2.4 respectively. Changes against the previous build
were +7.2%, +0.1% and +8.1%. Plain GET lost 15.2% in the same run.
No round met the low-interference criteria on this shared host.
A longer GET repeat on another CPU group showed +3.0% paired
throughput at depth 16 and −3.8% at depth 1.

[Reusing string lookups](results/lookup-reuse.md) and handling
standalone SET KEEPTTL directly reduced user instructions by 24.2%
for GETEX and 31.4% for SET KEEPTTL on resident keys. In six
single-thread rounds at depth 16, their median paired throughput
reached 1.94× and 3.33× Redis respectively. Compared with the
baseline, SET GET lost 7.0% and plain GET lost 2.6%. Median host
CPU usage reached 94.1%.

A [GET recheck](results/get-recheck.md) found that CPU scheduling
contributed to earlier losses at depth 1. Sharing the two-digit
decoder with GET saved about 19 instructions per request in replay.
In nine single-thread trials on a shared host, median paired throughput
was 1.20× Redis at depth 1 and 2.67× at depth 16. The revised server
beat the previous build in 5/9 rounds at each depth.

[Two-digit RESP bulk lengths](results/mset-owner.md) are decoded
directly in the argument loop. On four-key MSET with disjoint keys,
the store owner executed 10.4% and 10.9% fewer instructions in two
runs. The isolated handler used 5.7% fewer cycles. End-to-end MSET
throughput varied across runs, and single-threaded GET at depth 1
slowed by 2.9% and 5.4% on the shared host.

[Adaptive dispatch](results/adaptive-dispatch.md) checks batch size
and reply availability before polling again. In an eight-round control,
median matched throughput on SINTERCARD LIMIT 10 was 1.71× Redis IO4
at depth 1 and 3.58× at depth 16. The default single-threaded server
reached 1.26× and 2.51× single-threaded Redis in the same experiment.
Adaptive did not consistently beat both fixed buffering policies.
It remains opt-in.

[Combining ready clients](results/batch-dispatch.md) reduced handoffs
by 20.4% on split MSET at depth 16. The extra poll found new input
only 14.2% of the time. Median matched throughput fell 6.2% relative
to Rolling, so both new variants remain in the test build.

A [reply channel experiment](results/reply-check.md) held the batch
thresholds fixed. Skipping the early reply check raised median matched
throughput by 4.7% on long split MSET pipelines at depth 16. Owner
scheduling delays also tracked the earlier regressions. The two
additional policies are available only in the test build.

[Rolling dispatch](results/rolling.md) raised median SINTERCARD LIMIT 10
throughput by 23.3% and 15.0% over double buffering on the same build
at depth 16. Worst-generator p99 fell 34.3% and 20.1%. Both runs had
heavy CPU contention. MSET throughput changed direction between runs
and GET p99 rose at depth 1. Rolling remains opt-in.

[Counting intersections separately](results/card.md) cut isolated
SINTERCARD LIMIT 10 user cycles by 14.0% with the tenth match at
position 21. RattleKV beat Redis 7.2.4 in 24 of 24 paired trials on
a busy host. At depth 16 it reached 2.87× Redis on one CPU and
5.11× on four. Four-CPU throughput against the previous RattleKV
build fell 5.6% in one run and rose 11.1% in another.

[Balancing dispatch connections](results/placement.md) kept all 64 clients
within one connection of an even split across three I/O loops. Median
throughput rose 16.7% on disjoint MSET and 21.5% on shared-key MSET.
Worst-generator p99 rose about 17% on GET and SINTERCARD LIMIT 10.
The eight-round comparison ran at 96.7% median host CPU utilization.
Placement remains opt-in. A [separate version comparison](results/placement.md#checking-the-default-against-earlier-builds)
also found a 21.8% drop in SINTERCARD throughput with the original
policy. Owner wait increased and CPU cycles per command rose 3.4%.

[GET framing and equal-length writes](results/pair.md) cut server CPU
per pipelined GET by 4.5% and 8.4% in two comparisons with the previous
build. GET reached 2.28× and 2.47× Redis on one CPU. Both runs had
heavy contention. GET tail latency rose and four-CPU split MSET
throughput fell by 0.3% and 16.4%. The report includes the earlier
parsing trials and separate storage measurements.

[Short RESP headers and argument reuse](results/parser.md) reduced
main thread cycles by 8.7% on pipelined four-key MSET with disjoint
keys. Random GET used 4.1% more cycles. In an eight-round comparison,
RattleKV reached 2.38× Redis on single-threaded GET and 6.29× Redis
with four I/O threads on split MSET. Other CPU placements showed
smaller gains over Redis and mixed changes against the previous build.

[Counter and command dispatch changes](results/execution.md) raised
single-threaded INCR throughput from 2.92M to 3.87M/s at pipeline depth
16. Redis OSS 7.2.4 reached 2.26M/s on the same CPU. RattleKV also
reached 3.33× Redis on shared-key MSET and 2.46× on SINTERCARD LIMIT 10.
Only INCR beat the previous build in all six longer rounds. The shared
host was heavily loaded, and shorter tests showed regressions on
random GET and some four-thread workloads.

[Moving RESP parsing to the I/O threads](results/parse.md) reduced
the store owner's user-space instruction count by 27.6% on shared-key
MSET while raising the server total by 11.4%. At depth 16, median MSET
throughput rose 4.2% over double buffering with owner parsing. Random
GET and SET fell 16.3% and 13.2%. The report includes both Redis modes,
a longer comparison and a separate trial with narrower offsets.

[Double-buffered dispatch](results/double.md) overlapped socket writes
with command execution. On four shared keys at depth 16, it beat the
original Dispatch in 14 of 16 rounds with 640,000 MSET commands per
sample. Median throughput reached 5.41× and 6.43× Redis with four I/O
threads in two runs. In longer comparisons against single buffering,
the gains narrowed to 19.9% and 1.4%. Tail latency and CPU cost varied
by workload, so the second buffer remains optional.

[Single-store dispatch](results/dispatch.md) reached 4.89–4.90M INCR/s
on one counter and 3.50–4.34M MSET/s on four shared keys at pipeline
depth 16. These medians from two six-round runs were 1.66–2.50× and
3.59–3.99× the corresponding four-thread Redis 7.2.4 results. The
default RattleKV loop used less CPU per command and had lower median
worst-generator p99 on both workloads. Hybrid workers led on random
GET and SET. The host was shared and CPU availability varied.

In [two six-round comparisons](results/locks.md), lock-aware routing
beat Hybrid in all 12 rounds of depth-16 MSET for independent shard
groups that originally preferred one loop. Median throughput rose 66%
and 239% in the two runs. For the same four hot keys, it used 43–46%
less CPU per command than the socket-count policy. That policy still
led on hot-key throughput in the lighter-load run. The report includes
both Redis configurations and a separate GET repeat.

The [load-aware handoff experiment](results/balance.md) compares two
ways that traffic can concentrate on one loop. At depth 16, separate
groups of MSET keys on disjoint shards gained 49.2% and 79.6% over
Hybrid in two runs when all groups preferred the same loop. When
every client wrote the same four keys, the busiest thread's CPU share
fell from 99.4% to about 28%, but total CPU per command rose 85–88%.
The option remains off by default.

The [hybrid experiment](results/hybrid.md) compares four routing and
server configurations over eight rounds. At pipeline depth 16, random
SET reached 9.76M commands/s with Hybrid, 4.08M with shard owners and
10.91M with shared workers. Hybrid beat shared workers by 55.2% for
four independent groups of MSET keys but trailed by 14.3% when every
connection wrote the same group. A separate comparison with Redis on
equal CPU allocations includes SINTERCARD LIMIT 10 and tail latency.

The [shard ownership experiment](results/owners.md) compares two routing
thresholds with shared workers and Redis. At pipeline depth 16, owner
routing used less CPU per four-key MSET when all four keys belonged to
one owner. Throughput varied with host load and request placement.
For random SET at the same depth, owner routing lost all eight adjacent
throughput comparisons with shared workers. The mode remains opt-in.

[Cross-shard MSET](results/shard-writes.md) now updates the locked
stores in place. With four workers and pipeline depth 16, throughput
rose 80–94% across two runs on split and hot keys. On the same four
hot keys, the six-round comparison reached 2.26M commands/s with four
workers, 2.88M with one sharded worker and 1.52M with Redis 7.2.4.
Unpipelined throughput and p99 varied across runs.

The [multi-core comparison](results/shards.md) uses four load generators
and 64 connections. Across GET, SET and SINTERCARD LIMIT 10 at depths 1
and 16, four workers served 1.66–2.20× as many requests per second as
default RattleKV in the six-round run. They also used more CPU per request.
The report includes both default Redis and Redis with four I/O threads,
tail latency and the effect of changing host load. In a
[separate SINTERCARD run](results/shards.md#sintercard-repeat-under-lighter-load),
four workers reached 2.83× default Redis throughput at depth 1 and 5.45×
at depth 16.

An [optional io_uring build](experiments/uring/README.md) runs the same
Rattle command engine behind a C driver. The [RPOP comparison](results/uring.md)
includes Redis and an epoll control in the experimental executable.
Without pipelining, io_uring beat the standalone epoll server in 8 of
16 rounds. The default remains epoll. The experimental binary has a
512-client limit and no end-to-end proof.

The [multishot follow-up](results/multishot.md) adds `--multishot` to
the experimental executable. With no pipeline, this mode used 3.2%
and 6.9% less main-thread CPU per RPOP than single-shot io_uring in
two runs. It won 8 of 16 throughput comparisons against single-shot.

The [RPOP profile](results/rpop.md) separates TCP reply time from command
processing. Earlier list dispatch and a direct scalar pop reduced user
instructions per RPOP by about 30% at depth 1 and 36% at depth 16.
Against Redis 7.2.4 the updated build won 8 of 18 unpipelined rounds
and all 18 pipelined rounds. Median server CPU cost fell in both
comparisons with the previous build.

The [wakeup comparison](results/wakeup.md) measures unpipelined
SINTERCARD LIMIT 10 with a fixed scan length. Adaptive polling (`auto`)
led Redis by 3.0% and 1.4% in two runs, winning five of eight rounds in
each. It used 14–21% more server CPU per query than the default. The
experimental `credit` mode reduced voluntary switches with a smaller
CPU increase, but its throughput gains varied.

The [List benchmark](results/lists.md) compares a FIFO queue with Redis
OSS 7.2.4. With 16 loopback connections and pipeline depth 16, RattleKV
served 43.5% more LPUSH and 68.5% more RPOP requests per second. At
depth 1, default RPOP trailed by 10.0% in the first run and led by
4.3% in a repeat. The report includes CPU costs and latency.

The [SINTERCARD LIMIT investigation](results/limit.md) shows how the
position of the tenth match, client load and polling affect a short
intersection query. With 16 total connections and 21 membership checks
per query, using a second load generator raised the original RattleKV
rate by 47.0% and Redis by 24.1%.

Earlier measurements cover [set operations](results/sets.md),
[GET profiling](results/get.md) and [hashes](results/README.md).
These runs share a host with other workloads. RattleKV defaults to
four nonblocking epoll probes during bursts.

To try adaptive polling, choose one of the following settings. The
`auto` mode doubles its probe limit after a hit. The experimental
`credit` mode carries unused probes forward and adds six per ready
socket, up to 32. Both modes sleep when they exhaust their probes.

```sh
RATTLEKV_POLL_BUDGET=auto ./bazel-bin/rattlekv 6380
# Or run the server with a smaller cap
RATTLEKV_POLL_BUDGET=credit ./bazel-bin/rattlekv 6380
```

To compare polling modes locally, install Linux `taskset` and select two
logical CPUs on separate physical cores. The harness starts its own servers.

```sh
python3 tests/wakeup_bench.py --server-cpu 9 --client-cpu 14
python3 tests/list_bench.py --server-cpu 9 --client-cpu 14
python3 tests/get_bench.py --server-cpu 9 --client-cpu 14 --poll-budgets 8 auto
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --set --compare-auto --rounds 6
python3 tests/intersection_bench.py --server-cpu 9 --client-cpu 14
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --hash --compare-auto --rounds 6
```

## License

RattleKV is licensed under the [Apache License, Version 2.0](LICENSE), except for
[immediate.patch](experiments/get/immediate.patch) and
[reuse.patch](experiments/get/reuse.patch). These two patches are derived from
`redis-benchmark.c` in Redis 7.2.4 and are covered by the
[Redis BSD 3-Clause license](third_party/redis/COPYING).
