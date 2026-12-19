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
build/redis-7.2.4/src/redis-cli -p 6380 MSET first hello second world
build/redis-7.2.4/src/redis-cli -p 6380 MGET second missing first second
```

## Polling and CPU usage

The event loop probes for ready sockets once before sleeping. When a probe
finds work or a wakeup returns multiple sockets, the next wait allows up
to four nonblocking epoll calls before sleeping. This can avoid a sleep and
wakeup between adjacent requests at the cost of CPU time under load.

Set `RATTLEKV_POLL_BUDGET=128` for the previous polling behavior,
`RATTLEKV_POLL_BUDGET=0` for blocking waits, or use a decimal count up to
65535. This is a count of attempts, so its duration depends on the host.
For example, on a shared machine you can start the server with

```sh
RATTLEKV_POLL_BUDGET=0 ./bazel-bin/rattlekv 6380
```

## Scope

- RESP2 arrays of bulk strings, binary keys and values, pipelining and partial reads.
- `PING [message]`, `ECHO message`, `GET key`, `DEL key [key ...]`.
- SET supports NX or XX, GET, and one of EX, PX, EXAT, PXAT or KEEPTTL.
  GETEX returns the value and optionally updates its deadline with EX, PX,
  EXAT or PXAT, or clears it with PERSIST.
- EXPIRE and PEXPIRE set relative deadlines in seconds and milliseconds.
  EXPIREAT and PEXPIREAT take Unix timestamps in the same units. All four
  accept NX, XX, GT and LT conditions. TTL and PTTL report remaining time,
  EXPIRETIME and PEXPIRETIME report absolute deadlines, and PERSIST removes
  a deadline without deleting the value. By default, successful
  SET and MSET discard the deadline. Failed conditional writes and INCR/DECR
  preserve it. The event loop wakes for the next deadline and collects up
  to 64 expired keys per turn. While collection is behind, commands also
  check the keys they access against a single timestamp.
- INCR and DECR operate on signed 64-bit decimal strings. A missing key starts at zero.
- `EXISTS key [key ...]` counts each occurrence of an existing key.
- `MSET key value [key value ...]` validates the whole request before writing.
  Up to 15 pairs are applied in order in one event loop turn. The last value
  wins if a key occurs more than once.
- `MGET key [key ...]` returns up to 31 items in the requested order, including
  duplicates. Missing keys return RESP2 null bulk strings.
- `CONFIG GET save` and `CONFIG GET appendonly` report disabled persistence for redis-benchmark.
- Maximum 32 arguments including the command and 1 MiB per encoded request.
  Invalid frames close that connection. Error text can differ from Redis.
- One level-triggered Linux [epoll loop](src/epoll.rt) owns all clients and the hash map.
  Each turn reads at most 64 KiB and stops dispatching after replies reach 64 KiB.
  Complete requests are parsed directly from the shared read buffer. Only
  incomplete requests and deferred pipeline tails need per-client input storage.
  A single MGET reply can approach 31 MiB when a large key is requested repeatedly.
  Partial writes resume on writable events before more input is read. Output
  allocations above 1 MiB are released once drained. Connection count and
  total memory are unbounded.
- No inline protocol, RESP3, authentication, persistence,
  replication, scripting or cluster support. Clients requiring other commands may fail.

## Verification

The O3 build checks the contracts in [bounds.rt](src/bounds.rt) using the AnTT
[default tactic](proofs/Lib.antt). Decimal accumulation accepts exactly ASCII
digits whose next value fits the 1 MiB bound. The bulk endpoint calculation
succeeds exactly when the payload fits with room for two delimiter bytes.
The parser checks their contents. Changing the latter guard to reserve just
one byte caused the build to reject the `valid` clause in a mutation test.

The `mset_pairs` contract accepts precisely those argument counts of the form
`2k + 1` for positive `k` and returns that pair count. The extra argument is
the command. Removing the parity check made the build reject the `valid`
clause in a mutation test. Tests separately exercise duplicate keys, malformed requests,
concurrent readers and writers, and large replies.

The server uses the verified [byte map](src/kv.rt) for its storage operations.
Against Rattle's standard library map model, get returns the lookup result,
exists tests membership, put stores the supplied bytes, and remove returns
the previous value and leaves the key absent. Both mutations preserve lookups
of every other key. The overwrite proof covers buffer reuse and replacement.
Replacing the copy with a clear caused the build to reject this contract.

The network, command and framing code uses Rattle's Rust dialect. Full parser
and database semantics are covered only by examples and differential tests.
These local proofs give no guarantee of full Redis compatibility.

The [compatibility suite](tests/check.py) compares raw RESP2 replies from
isolated servers, including binary data, signed integer boundaries, invalid
options, and seeded mixes of reads, writes and expiry changes. It also
checks slow readers, pipelined replies through depth 512, idle expiration
and concurrent updates. Twelve clients contend for a single SET NX. Eight
clients share a counter and must collectively receive each integer from
1 through 4,096 exactly once. The suite checks behavior without measuring
line or branch coverage.

Run `python3 tests/proofs.py` to check the proofs against deliberate
implementation mistakes. This builds a temporary Bazel package under
`build/` and checks that each mutation fails the intended obligation.
The working source files are left untouched.

## Reproduce the comparison

The reference build downloads a SHA-256-pinned source archive and runs make
locally under `build/`. It requires curl, tar, sha256sum, a C toolchain and
GNU make. Tests use Python 3.10+ with its standard library and Linux taskset.
No existing Redis instance is touched. Both scripts launch temporary servers.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py
RATTLEKV_POLL_BUDGET=0 python3 tests/check.py
python3 tests/bench.py --server-cpu 10 --client-cpu 12
```

Choose two available logical CPUs on separate physical cores. The benchmark
writes raw data to `build/bench.json`. Use `--output PATH` to save another run.
Pass `--baseline PATH` to include an earlier binary. The optional
`--extra-client-cpu 14` runs two load-generator threads on two CPUs and
keeps the server on its original single CPU. Add `--split-clients` to
use two independent client processes with eight connections each. This
avoids the Redis 7.2.4 threaded client's 250 ms timer during shutdown.
Use `--deep` to add pipeline depths 32, 64, 128, 256 and 512, or select a
subset with `--pipelines 1 128 256 512`. After every case the
harness reads back all 10,000 keys and checks the Redis 7.2.4 benchmark
payload outside the timed interval. The benchmark also reports server CPU
time per command and the number of rounds won against Redis.
The [benchmark report](results/README.md) includes the build and comparison commands.
