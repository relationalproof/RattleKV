# Experimental io_uring transport

The [epoll comparison](../../results/uring.md) covers the standalone
server and the epoll control. The [multishot comparison](../../results/multishot.md)
tests both receive modes against each other, epoll and Redis.
Use a disposable local dataset.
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

The command above uses one receive submission at a time. To enable
multishot receive with provided buffer rings, stop it and run the
following command. This requires kernel and liburing support for both
features. A buffer group is registered when a slot is first used.

```sh
./build/rattlekv-uring 6380 --multishot
```

For the epoll control in the same executable, stop the server and run
the following command.

```sh
./build/rattlekv-uring 6380 --epoll
```

All three modes ignore `RATTLEKV_POLL_BUDGET`. The control uses the default
four probes. The ordinary `./build.sh` target still produces the standalone
epoll server in `bazel-bin/rattlekv` with its existing polling settings.

## Ownership and limits

The [driver](driver.c) submits one accept at a time. Both io_uring
modes allow up to 512 active sockets. At capacity the driver stops
accepting until a slot becomes available. Each slot reserves 64 KiB
for input, for 32 MiB of virtual buffer space. Ring metadata, large
replies and database values allocate separately.

Single-shot mode alternates one receive and one send, with readiness
polls as needed. Multishot mode can keep a receive active during a send.
Each slot has a group of four 16 KiB input buffers. The kernel selects
a buffer per successful receive. The driver queues the buffer IDs in
arrival order while output is pending. It returns each buffer to the
kernel after the Rattle parser has consumed it or saved the unfinished
frame. A slow connection can exhaust only its own group.

The driver checks the completion flags even on errors. If a receive
terminates with `ENOBUFS`, it processes queued data and returns the
buffers before submitting another receive. A half-close still lets
queued replies drain. After a write failure or a final protocol error,
the driver cancels any active receive and waits for both its terminal
completion and the cancellation acknowledgement before reusing the slot.
The group stays registered for the next connection.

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
python3 tests/check.py --server Multishot
python3 tests/multishot.py
python3 tests/check.py --server JoinedEpoll
python3 tests/check.py
```

The ring-specific check fills every slot with a partially received binary
request and queues another client. It checks that freeing a slot admits
the waiting client with no data left over from its predecessor.

The [multishot stress test](../../tests/multishot.py) stalls a client
behind 16 MiB of replies and checks that a queued write stays invisible
until the earlier replies drain. It enables `RATTLEKV_URING_TRACE` on a
disposable process to confirm buffer exhaustion and cancellation.
Leave this variable unset for benchmarks.
