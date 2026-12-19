# Experimental io_uring transport

The [comparison](../../results/uring.md) covers the standalone RattleKV
server, the two modes below and Redis. Use a disposable local dataset.
This prototype has no authentication, durability or total memory limit.

## Run

Follow the [normal build instructions](../../README.md#run-locally).
The extra build needs a C toolchain, liburing headers and library, and
the Rust toolchain used by Rattle's Bazel foreign library rules. These
runs used liburing 2.15 on x86-64 Linux 7.2.15. The host must allow
io_uring and support SINGLE_ISSUER and DEFER_TASKRUN. If queue setup
fails the program exits with an error. There is no silent fallback.

Run from the repository root. The experimental executable takes a
required port from 1 to 65535 and binds to IPv4 loopback.

```sh
./experiments/uring/build.sh
./build/rattlekv-uring 6380
```

For the epoll control in the same executable, stop the first process
and run the following command.

```sh
./build/rattlekv-uring 6380 --epoll
```

Both modes ignore `RATTLEKV_POLL_BUDGET`. The control uses the default
four probes. The ordinary `./build.sh` target still produces the standalone
epoll server in `bazel-bin/rattlekv` with its existing polling settings.

## Ownership and limits

The [driver](driver.c) submits one accept at a time, and one receive,
send or readiness poll per active connection. Up to 512 sockets can be
active. At capacity it stops accepting until a slot becomes available.
Each slot reserves a stable 64 KiB receive buffer, for 32 MiB of virtual
buffer space. Large replies and database values allocate separately.

The [Rattle bridge](bridge.rt) takes ownership of each accepted descriptor
and stores the client in the engine. It uses the same RESP parser, command
dispatcher, data structures and expiry collector as the standalone build.
Only the driver thread enters the engine. The Rattle output vector stays
alive and unchanged while a send is pending. Partial sends advance the
pointer until the full reply has drained. A zero-length callback then
releases the reply and resumes any buffered pipeline tail. The driver
returns the slot to the free list only after the last operation completes
and Rattle drops the socket.

Each turn handles up to 128 completions. An expiry deadline bounds the
wait. A zero timeout advances pending I/O without blocking while the
collector works through an expiry backlog.

## Verification boundary

The [build script](build.sh) builds the standalone target first. It then
copies the sources and proofs into a temporary package, renames the CLI
entry point and appends the bridge. Bazel checks the Rattle library and
links the C executable using `rattle_exports` and `rattle_join`. The joined
executable has **no end-to-end proof**. The native driver, pointer lifetimes
across calls and kernel behavior rely on implementation review and tests.

```sh
./build-redis.sh
python3 tests/check.py --server Uring
python3 tests/check.py --server JoinedEpoll
python3 tests/check.py
```

The ring-specific check fills every slot with a partially received binary
request and queues another client. It checks that freeing a slot admits
the waiting client with no data left over from its predecessor.
