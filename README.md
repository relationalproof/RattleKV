# RattleKV

An experimental in-memory RESP2 server in Rattle for x86-64 Linux. The reference
for this proof of concept is Redis OSS 7.2.4. Use only with trusted local
clients and disposable data. The Rattle toolchain is a research preview.

## Run locally

Use a bootstrapped Rattle checkout (tested at `3237c1496bb7566637d2bacf51c67d8c984d4e56`).
The default compiler directory is `../../rattle/rattle` relative to this repo.
Set `RATTLE_DIR` to the directory containing `build/rattle` to override it.
The build script uses that directory's `build/bazel` or Bazel on PATH.

```sh
./build.sh
./bazel-bin/rattlekv 6380
```

The server binds only to 127.0.0.1. The port argument defaults to 6380.
Stop with Ctrl+C. All data lives in memory. From a second terminal run

```sh
./build-redis.sh
build/redis-7.2.4/src/redis-cli -p 6380 SET greeting hello
build/redis-7.2.4/src/redis-cli -p 6380 GET greeting
```

## Scope

- RESP2 arrays of bulk strings, binary keys and values, pipelining and partial reads.
- `PING [message]`, `ECHO message`, `SET key value`, `GET key`, `DEL key [key ...]`.
- `CONFIG GET save` and `CONFIG GET appendonly` report disabled persistence for redis-benchmark.
- Maximum 32 arguments including the command and 1 MiB per encoded request.
  Invalid frames close that connection. Error text can differ from Redis.
- One level-triggered Linux [epoll loop](src/epoll.rt) owns all clients and the hash map.
  Each turn reads at most 16 KiB and stops dispatching after replies reach 64 KiB.
  A single reply can exceed that threshold. Partial writes resume on writable events
  before more input is read. Connection count and total memory are unbounded.
- No inline protocol, RESP3, conditional SET, expiration, authentication, persistence,
  replication, scripting or cluster support. Clients requiring other commands may fail.

## Verification

The O3 build checks the contracts in [bounds.rt](src/bounds.rt) using the AnTT
[default tactic](proofs/Lib.antt). Decimal accumulation accepts exactly ASCII
digits whose next value fits the 1 MiB bound. The bulk endpoint calculation
succeeds exactly when the payload fits with room for two delimiter bytes.
The parser checks their contents. Changing the latter guard to reserve just
one byte caused the build to reject the `valid` clause in a mutation test.

The network, command and framing code uses Rattle's Rust dialect. Full parser
and database semantics are covered only by examples and differential tests.
The two local proofs give no guarantee of full Redis compatibility.

## Reproduce the comparison

The reference build downloads a SHA-256-pinned source archive and runs make
locally under `build/`. It requires curl, tar, sha256sum, a C toolchain and
GNU make. Tests use Python 3.10+ with its standard library and Linux taskset.
No existing Redis instance is touched. Both scripts launch temporary servers.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py
python3 tests/bench.py --server-cpu 10 --client-cpu 12
```

Choose two available logical CPUs on separate physical cores. The benchmark
writes raw data to `build/bench.json`. Use `--output PATH` to save another run.
To include the original threaded server, pass `--baseline PATH` to the benchmark.
The [benchmark report](results/README.md) includes the build and comparison commands.
