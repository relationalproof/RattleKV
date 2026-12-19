# RattleKV

RattleKV is an experimental in-memory key-value server written in
[Rattle](https://github.com/anthropics/rattle). It speaks a subset of Redis's
RESP2 protocol and runs on a single Linux event loop. The project combines
AnTT proofs of storage operations with byte-for-byte comparisons against
Redis OSS 7.2.4.

[Run locally](#run-locally) · [Commands](#supported-commands) · [Verification](#what-is-verified) · [Benchmarks](results/README.md)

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

## Supported commands

| Operation | Commands | Behavior |
| --- | --- | --- |
| Connection | `PING`, `ECHO` | Optional message for PING |
| Strings | `GET`, `SET`, `GETEX` | SET supports NX, XX, GET, KEEPTTL and the four expiry options. GETEX can set a deadline or clear it with PERSIST. |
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
counter changes preserve them.

The [RESP2 parser](src/resp.rt) accepts arrays of bulk strings, including
binary keys and values, fragmented requests and pipelines. Each encoded
request is limited to 1 MiB and 32 arguments including the command.
Stored strings also have a 1 MiB limit, including after APPEND or SETRANGE.
Invalid frames close the connection. Error text can differ from Redis.

Only `CONFIG GET save` and `CONFIG GET appendonly` are implemented for
`redis-benchmark`. Inline commands, RESP3, other Redis data types, scripting,
replication and clustering are outside the current scope.

## What is verified

- [Storage contracts](src/kv.rt) prove lookup, membership, overwrite and
  removal against Rattle's standard library map model. Updating or removing
  one key preserves the values of all other keys.
- [Bounds and command contracts](src/bounds.rt) cover decimal length parsing,
  bulk payload endpoints, string growth, MSET pair counts, the NX/XX decision
  and the adaptive polling window.
- [Differential and integration tests](tests/check.py) exercise the full server.
  The suite compares 19,143 RESP2 replies with Redis and checks concurrent
  writes, backpressure, expiration and pipelines up to depth 512.

The proofs cover specific functions. Network handling, complete command
semantics and Redis compatibility rely on tests. See the
[internals and testing guide](docs/internals.md) for proof boundaries,
memory behavior and polling controls.

### Run the checks

After building RattleKV, the following commands build the pinned Redis
reference locally, run both servers on temporary ports and check six
deliberately broken implementations against their expected proof failures.
You need Python 3.10+, curl, tar, sha256sum, GNU make and a C toolchain.

```sh
./build-redis.sh
python3 tests/check.py
python3 tests/proofs.py
```

## Performance

RattleKV defaults to four nonblocking epoll probes during bursts. Try
adaptive polling for latency-sensitive clients on a dedicated core.

```sh
RATTLEKV_POLL_BUDGET=auto ./bazel-bin/rattlekv 6380
```

With one load generator and no pipelining, adaptive mode reduced the median
p99 from 39 to 31 µs for both commands at a 34.6% increase in server CPU time
per command over the default. With two load generators, both modes beat
Redis in all four rounds and performed similarly to each other.

| Pipeline depth | Server | SET/s | GET/s | CPU µs/command |
| ---: | --- | ---: | ---: | ---: |
| 1 | Redis 7.2.4 | 349,241 | 346,511 | 1.850 |
| 1 | RattleKV default | 340,136 | 343,938 | 1.425 |
| 1 | RattleKV adaptive | 357,304 | 358,423 | 1.919 |
| 16 | Redis 7.2.4 | 2,818,899 | 3,284,081 | 0.281 |
| 16 | RattleKV default | 4,561,152 | 4,571,434 | 0.125 |
| 16 | RattleKV adaptive | 4,750,594 | 4,705,882 | 0.158 |

The table shows medians from four rounds on a shared host. Each server ran
on one CPU with persistence disabled. One load generator used 16 loopback
connections, 10,000 preloaded keys and 64-byte values. The
[benchmark report](results/README.md) includes raw samples and the
[expiry backlog experiment](results/polling.md). To compare both polling
modes locally, install Linux `taskset` and select two logical CPUs on
separate physical cores.

```sh
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --compare-auto --rounds 4
```
