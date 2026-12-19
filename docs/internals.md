# RattleKV internals and testing

[Back to RattleKV](../README.md)

## Request handling

One level-triggered Linux [epoll loop](../src/epoll.rt) owns all clients and the hash map.
Each turn reads at most 64 KiB and stops dispatching after replies reach 64 KiB.
Complete requests are parsed directly from the shared read buffer. Only
incomplete requests and deferred pipeline tails need per-client input storage.
A single MGET reply can approach 31 MiB when a large key is requested repeatedly.
Partial writes resume on writable events before more input is read. Output
allocations above 1 MiB are released once drained. Connection count and
total memory are unbounded.

## String growth

APPEND and SETRANGE preserve a live deadline and update the value in place.
The checked `write_end` function returns the exact sum of offset and payload
size when it fits in 1 MiB. It rejects larger writes before allocation. An
empty SETRANGE only returns the previous length, even at a large offset.
The proof covers the endpoint calculation. Differential tests check the
resulting bytes, zero filling and deadline preservation.

## Expiration

The [expiry index](../src/expiry.rt) pairs a key-to-deadline map with an
ordered set of timers. Replacing a deadline removes its old timer, so an
earlier deadline cannot delete a newly written value. When the index is
empty, ordinary commands skip the clock read.

The loop wakes for the earliest deadline and collects at most 64 expired
keys before checking for ready sockets. While a backlog remains, commands
check the keys they access against a single timestamp. The
[backlog test](../tests/expiry_bench.py) exercises this behavior on a
disposable child process.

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

Set `RATTLEKV_POLL_BUDGET=auto` to try adaptive polling. It starts with one
probe. When a probe finds work, the next window doubles up to 128 attempts.
After blocking, the next window resets to one attempt for a single socket or
four for a batch. A zero timeout during expiry cleanup bypasses polling
retries. The `poll_window` contract checks the cap, doubling and reset rules.

## Verification

The O3 build checks the contracts in [bounds.rt](../src/bounds.rt) using the AnTT
[default tactic](../proofs/Lib.antt). Decimal accumulation accepts exactly ASCII
digits whose next value fits the 1 MiB bound. The bulk endpoint calculation
succeeds exactly when the payload fits with room for two delimiter bytes.
The parser checks their contents. Changing the latter guard to reserve just
one byte caused the build to reject the `valid` clause in a mutation test.

The `mset_pairs` contract accepts precisely those argument counts of the form
`2k + 1` for positive `k` and returns that pair count. The extra argument is
the command. Removing the parity check made the build reject the `valid`
clause in a mutation test. Tests separately exercise duplicate keys, malformed requests,
concurrent readers and writers, and large replies.

The server uses the verified [byte map](../src/kv.rt) for its storage operations.
Against Rattle's standard library map model, get returns the lookup result,
exists tests membership, put stores the supplied bytes, and remove returns
the previous value and leaves the key absent. Both mutations preserve lookups
of every other key. The overwrite proof covers buffer reuse and replacement.
Replacing the copy with a clear caused the build to reject this contract.

The network, command and framing code uses Rattle's Rust dialect. Full parser
and database semantics are covered only by examples and differential tests.
These local proofs give no guarantee of full Redis compatibility.

The [compatibility suite](../tests/check.py) compares raw RESP2 replies from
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

Run these commands from the repository root. The reference build downloads
a SHA-256-pinned source archive and runs make locally under `build/`. It requires curl, tar, sha256sum, a C toolchain and
GNU make. Tests use Python 3.10+ with its standard library and Linux taskset.
No existing Redis instance is touched. Both scripts launch temporary servers.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py
RATTLEKV_POLL_BUDGET=0 python3 tests/check.py
python3 tests/bench.py --server-cpu 9 --client-cpu 14
```

Choose two available logical CPUs on separate physical cores. The benchmark
writes raw data to `build/bench.json`. Use `--output PATH` to save another run.
Pass `--baseline PATH` to include an earlier binary. The optional
`--extra-client-cpu 11` runs two load-generator threads on two CPUs and
keeps the server on its original single CPU. Add `--split-clients` to
use two independent client processes with eight connections each. This
avoids the Redis 7.2.4 threaded client's 250 ms timer during shutdown.
Use `--deep` to add pipeline depths 32, 64, 128, 256 and 512, or select a
subset with `--pipelines 1 128 256 512`. After every case the
harness reads back all 10,000 keys and checks the Redis 7.2.4 benchmark
payload outside the timed interval. The benchmark also reports server CPU
time per command and the number of rounds won against Redis.
The [benchmark report](../results/README.md) includes the build and comparison commands.
