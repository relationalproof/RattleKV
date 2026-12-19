# RattleKV

RattleKV is an experimental in-memory key-value server written in
[Rattle](https://github.com/anthropics/rattle). It supports strings, hashes
and sets over a subset of Redis's RESP2 protocol and runs on a single
Linux event loop. The project combines AnTT proofs of storage operations with
differential tests against Redis OSS 7.2.4.

[Run locally](#run-locally) · [Commands](#supported-commands) · [Verification](#what-is-verified) · [Benchmarks](results/sets.md)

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

## Supported commands

| Operation | Commands | Behavior |
| --- | --- | --- |
| Connection | `PING`, `ECHO` | Optional message for PING |
| Strings | `GET`, `SET`, `GETEX` | SET supports NX, XX, GET, KEEPTTL and the four expiry options. GETEX can set a deadline or clear it with PERSIST. |
| Hash writes | `HSET`, `HSETNX`, `HMSET`, `HDEL` | HSET accepts up to 15 pairs and counts new fields. Deleting the last field removes the key. |
| Hash reads | `HGET`, `HMGET`, `HGETALL`, `HLEN`, `HEXISTS`, `HSTRLEN` | HMGET accepts up to 30 fields. HGETALL returns field/value pairs in unspecified order. |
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
counter changes preserve them. Expiry applies to a whole hash or set.
Field and member updates preserve the deadline. Removing the last field
or member deletes the key. GET on either type returns WRONGTYPE, while
MGET returns a null entry for that key.

The [RESP2 parser](src/resp.rt) accepts arrays of bulk strings, including
binary keys and values, fragmented requests and pipelines. Each encoded
request is limited to 1 MiB and 32 arguments including the command.
Stored strings also have a 1 MiB limit, including after APPEND or SETRANGE.
HGETALL and set operations can buffer large replies. Sets can grow
across many requests, and a large intersection or union can delay other clients.
Invalid frames close the connection. Error text can differ from Redis.

Only `CONFIG GET save` and `CONFIG GET appendonly` are implemented for
`redis-benchmark`. Inline commands, RESP3, other Redis data types, scripting,
replication and clustering are outside the current scope.

## What is verified

- [Storage contracts](src/kv.rt) prove lookup, membership, overwrite and
  removal against Rattle's standard library map model. Updating or removing
  one key preserves the values of all other keys. Hash contracts cover
  installing a hash and distinguishing a new field from an overwrite.
  Set contracts cover installing a set, adding a member and reporting
  whether the member was previously absent.
- [Bounds and command contracts](src/bounds.rt) cover decimal length parsing,
  bulk payload endpoints, string growth, MSET pair counts, the NX/XX decision
  and the adaptive polling window.
- [Differential and integration tests](tests/check.py) exercise the full server.
  The suite compares 37,179 RESP2 replies with Redis. For unordered replies,
  it validates framing and compares hash pairs or set members. Tests cover
  concurrent writes, backpressure, expiration and pipelines up to depth 512.

The proofs cover specific functions. Network handling, complete command
semantics and Redis compatibility rely on tests. See the
[internals and testing guide](docs/internals.md) for proof boundaries,
memory behavior and polling controls.

### Run the checks

After building RattleKV, the following commands build the pinned Redis
reference locally, run both servers on temporary ports and check eleven
deliberately broken implementations against their expected proof failures.
You need Python 3.10+, curl, tar, sha256sum, GNU make and a C toolchain.

```sh
./build-redis.sh
python3 tests/check.py
python3 tests/proofs.py
```

## Performance

The [set benchmark report](results/sets.md) compares RattleKV with Redis
OSS 7.2.4 on a shared host. Each server ran on one CPU with persistence
disabled, 16 loopback connections and 64-byte members. The table shows
median requests per second. Set membership tests used six rounds and
intersection tests used four.

| Command | Pipeline depth | RattleKV mode | Redis/s | RattleKV/s | Change |
| --- | ---: | --- | ---: | ---: | ---: |
| SADD | 16 | Adaptive | 2,766,781 | 4,430,119 | +60.1% |
| SISMEMBER | 16 | Adaptive | 2,747,880 | 4,429,657 | +61.2% |
| SINTER | 1 | Default | 20,408 | 29,851 | +46.3% |
| SINTERCARD | 1 | Default | 35,336 | 77,221 | +118.5% |
| SINTERCARD LIMIT 10 | 1 | Default | 356,507 | 346,622 | −2.8% |

Each SADD pass started empty and drew from 10,000 possible members, so
most requests were duplicates. SISMEMBER measured hits. Without pipelining,
both commands showed substantial variation across runs. The intersection
tests used fixed inputs with 500 shared members. SINTER had higher p99
latency on RattleKV despite the throughput gain.

String GET throughput was within 0.4% of the build before set support at
both depths. See the [GET profile](results/get.md) for polling costs and
the [earlier hash comparison](results/README.md) for HSET and HGET results.
RattleKV defaults to four nonblocking epoll probes during bursts.

To try adaptive polling, start the server with the following setting.

```sh
RATTLEKV_POLL_BUDGET=auto ./bazel-bin/rattlekv 6380
```

To compare polling modes locally, install Linux `taskset` and select two
logical CPUs on separate physical cores. The harness starts its own servers.

```sh
python3 tests/get_bench.py --server-cpu 9 --client-cpu 14 --poll-budgets 8 auto
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --set --compare-auto --rounds 6
python3 tests/intersection_bench.py --server-cpu 9 --client-cpu 14
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --hash --compare-auto --rounds 6
```
