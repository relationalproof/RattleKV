# RattleKV internals and testing

[Back to RattleKV](../README.md)

## Request handling

By default, one level-triggered Linux [epoll loop](../src/epoll.rt) owns
all clients and the keyspace. A vector indexed by socket descriptor holds
optional clients.
Closing a client clears the slot and drops its buffers. A new connection
reusing that descriptor starts with empty buffers. This avoids hashing on
each event. Slot storage remains allocated up to the highest descriptor
seen, including any gaps caused by inherited descriptors.

Each turn reads at most 64 KiB and stops dispatching after replies reach 64 KiB.
Complete requests are parsed directly from the shared read buffer. Only
incomplete requests and deferred pipeline tails need per-client input storage.
A single MGET reply can approach 31 MiB when a large key is requested repeatedly.
Partial writes resume on writable events before more input is read. Output
allocations above 1 MiB are released once drained. Connection count and
total memory are unbounded.

The [RESP parser](../src/resp.rt) decodes canonical two-digit bulk
lengths with [`bounds::two_digits`](../src/bounds.rt) in both the
argument loop and the short-pair path. The shared helper returns a
payload end relative to the start of the bulk. The argument loop
reserves room for the longest such bulk, 106 bytes, under the 1 MiB
frame limit. The helper checks the marker, both CRLF pairs and the
available payload before advancing. Keys and values remain opaque.

Fragments, other widths and bulks starting closer to the limit use the
general decoder. It checks one- and two-digit headers directly when
five bytes are available, passing each digit through `bounds::decimal`.
The original loop handles shorter fragments and longer lengths. See
the [MSET measurements](../results/mset-owner.md).

The default parser recognizes the exact RESP2 prefix `*2\r\n$3\r\n`
and verifies the CRLF after the three-byte verb. The second bulk
begins 13 bytes into the frame, so a two-digit length always fits
under the limit. Other lengths use the general decoder at offset 13.
See the [GET recheck](../results/get-recheck.md) for measurements.
GET, TTL, DEL, unknown verbs and arity errors all
go through normal command dispatch. Incomplete or mismatched prefixes
fall back to the general decoder. The optional I/O indexer continues
to use the general decoder for the frames it indexes.

The general decoder uses three argument slots for short commands. The
first command with more arguments initializes a 32-slot array on the
stack. Later wide commands in that input batch reuse it. The parser
overwrites the full requested prefix before dispatch, and the command
sees only that prefix. A partial or invalid frame never reaches the
command handler. No borrowed slice survives the batch. See the
[parser experiments](../results/parser.md) for costs by pipeline depth.

The [dispatcher](../src/main.rt) checks GET, SET, INCR, DECR and MSET
before scanning the remaining commands. It checks the exact length
before folding ASCII case. All five commands use the common parser and
expiry handling. For bulk replies
up to 128 bytes of payload, the encoder builds the header, payload and
trailing CRLF together on the stack and appends them in one operation.
Larger payloads bypass the extra stack copy.

[Counter updates](../src/integer.rt) validate the old bytes and check
for overflow before changing a row. An existing counter keeps its TTL
and uses the same mutable lookup for reading and writing. Signed values
and inputs longer than 18 digits go through the signed parser after
canonical spelling checks. Short nonnegative values use one ASCII pass.
A 23-byte stack buffer holds the full RESP integer reply, including
the marker, optional sign, up to 19 digits and CRLF. The store copies
just the signed digits. The AnTT contract for `kv::overwrite` covers
that copy. Differential tests exercise the surrounding arithmetic and
wire format. See the [per-step measurements](../results/execution.md).

The [optional io_uring driver](../experiments/uring/README.md) shares
the request parser and storage implementation. It has different buffer
ownership and connection limits. The standalone executable does not link
liburing. See the [transport comparison](../results/uring.md) for the two
builds and the epoll control. The [multishot experiment](../results/multishot.md)
also measures a receive that can deliver multiple buffers before being
submitted again.

The standalone modes below are mutually exclusive. Set at most one of
`RATTLEKV_DISPATCH`, `RATTLEKV_WORKERS`, `RATTLEKV_OWNERS` and `RATTLEKV_HYBRID`.

## Experimental single-store dispatch

Set `RATTLEKV_DISPATCH=N` for 2–64 total threads. The main thread owns one
store and the other N−1 threads run independent epoll loops on the same
listener. This [experiment](../src/dispatch.rt) separates socket work
from command execution when every connection writes the same key.

1. By default each loop accepts connections and keeps their registrations.
   It reads ready sockets and appends the bytes to each client's input
   buffer. This adds a copy even for complete frames.
2. By default the loop sends one batch of clients to the owner per
   nonempty read turn and waits for its return. Each loop can have one
   batch of at most 128 clients. The request channel holds N−1 batches
   and each reply channel has room for one. The owner never needs a
   socket to become writable to send back a batch.
3. The owner parses requests, executes all commands in order within
   each connection and builds replies using the default store. It checks
   expiry between batches and uses the next deadline to time out an idle
   receive. No shard locks or socket migrations are involved.
4. Each assigned loop flushes the replies. The usual writable events
   resume partial writes and remaining pipeline tails before another read.

A slow command delays every client waiting for the owner. Other sockets
on the same loop also wait for their batch to return. The channel bounds
limit outstanding work, while total connections and memory use remain
unbounded. Tests cover the scheduling protocol. The existing storage
proofs do not establish concurrency or liveness properties.

### Dispatch connection placement

By default, the first loop to accept a connection also handles its I/O
(`RATTLEKV_DISPATCH_ACCEPT=shared`). With
`RATTLEKV_DISPATCH_ACCEPT=balanced`, all loops still accept connections.
The accepting thread registers each new socket for reads on the loop with
the fewest live connections. Ties go to the lowest loop index. Placement
happens once, so a pipeline always returns to the same loop.

A mutex protects the live counts and pending clients. Registration and
insertion into the pending table share one critical section. If the
destination wakes immediately, its first lookup waits for publication.
A client in the loop's local descriptor array needs no shared lookup.
In rolling mode a readiness event for a client still with the owner can
find an empty slot and check the pending table again.
Both EOF during receive and closure during reply delivery release a live
slot. The count includes idle clients and clients in outstanding batches,
so an even count can still leave one loop with most of the traffic.

The [dispatch tests](../tests/dispatch.py) empty one loop, refill it
with idle sockets, close an unread socket and send tagged pipelines
through a burst of new connections. They inspect Linux epoll registrations
to check that all 64 live clients end up distributed 21, 21 and 22.

```sh
python3 tests/check.py --dispatch 4 --buffers 2 --accept balanced
python3 tests/check.py --dispatch 4 --buffers 2 --accept balanced --parse io
python3 tests/dispatch.py
```

### Double-buffered dispatch

Use `RATTLEKV_DISPATCH_BUFFERS=2` with `RATTLEKV_DISPATCH=N` to allow
two batches per loop. Omit the buffer setting or set it to `1` for the
original behavior. The optional `rolling` policy also uses two buffers.
Other values and a buffer setting without Dispatch are rejected.

For a list of at least eight ready events, the frontend sends the
first half to the owner before reading the second half. A turn with
fewer than eight events still uses one batch. The threshold is a
heuristic to avoid extra channel operations on small turns. The loop
never waits for more sockets to reach it.

One list still covers at most 128 events. A socket appears in at most
one batch and stays registered with its original loop. Two submissions
let the owner start on the first batch while the loop reads the second.
The loop can also flush the first reply batch while the owner executes
the second. Each reply channel has two slots and the request channel
has 2 × (N−1). Empty halves require no submission or corresponding
receive. The loop collects every submitted batch in order before
calling epoll again, including when clients disconnect.

The [test](../tests/dispatch.py) queues entire bursts while a temporary
server is paused. It covers both sides of the split threshold and the
128-event boundary, groups containing only closed connections, ordered
counter replies, and unchanged socket registrations across loops.

```sh
python3 tests/check.py --dispatch 4
python3 tests/check.py --dispatch 4 --buffers 2
python3 tests/dispatch.py
```

### Rolling dispatch

Set `RATTLEKV_DISPATCH_BUFFERS=rolling` to overlap two consecutive
epoll ready lists. The loop keeps the same two buffers and FIFO reply
channel as double-buffered dispatch. The store owner still executes all
commands. Each loop can hold at most one outstanding batch when entering
epoll.

- With both buffers available, the loop can block on epoll and split a
  ready list of at least eight events as before.
- With one batch away, the loop polls once with zero timeout. It can
  submit the newly ready clients as one batch. It must then receive and
  flush the oldest reply before polling again.
- With no new work, the loop receives the outstanding reply before
  returning to a blocking poll. An idle server can sleep.

A client leaves the loop's descriptor array until the owner returns
the batch and the loop delivers its reply. Level-triggered readiness
can recur during this time. An empty slot prevents a second read from
the same socket. A pipeline tail becomes eligible again after the client
returns. The [test](../tests/dispatch.py) queues 24 half-closed pipelines
with large replies, counters and binary tags to check resumption and
reply order.

```sh
RATTLEKV_DISPATCH=4 RATTLEKV_DISPATCH_BUFFERS=rolling ./bazel-bin/rattlekv 6380
python3 tests/check.py --dispatch 4 --buffers rolling
python3 tests/check.py --dispatch 4 --buffers rolling --parse io --accept balanced
python3 tests/dispatch.py
```

### Adaptive dispatch

With `RATTLEKV_DISPATCH_BUFFERS=adaptive`, each I/O loop decides whether
to overlap ready lists when submitting the last nonempty batch of a turn.
A split list can also send an earlier batch without making this decision.
The loop drains all replies when the final batch has fewer than four
clients and each client has fewer than 512 bytes buffered. Otherwise,
after collecting the oldest reply if both buffers are out, it checks
the one remaining reply with a single `try_recv`.

- If the reply is ready, the loop delivers it immediately. Both buffers
  are now available for the next blocking poll.
- If the channel is empty, the loop uses the other buffer for one
  zero-timeout poll as in Rolling. A turn without new work drains the
  outstanding reply.

The thresholds are experimental. Checking at most three input lengths
keeps the decision independent of command parsing. A partial frame or
one large value can cross the byte threshold. Client count can reflect
concurrency even when each client sends just one command at a time.
The [dispatch tests](../tests/dispatch.py) exercise three to five clients,
511 to 513 bytes with an incomplete frame, and repeated changes in size.

```sh
RATTLEKV_DISPATCH=4 RATTLEKV_DISPATCH_BUFFERS=adaptive ./bazel-bin/rattlekv 6380
python3 tests/check.py --dispatch 4 --buffers adaptive
python3 tests/check.py --dispatch 4 --buffers adaptive --parse io --accept balanced
python3 tests/dispatch.py
```

### Parsing on I/O threads

Set `RATTLEKV_DISPATCH_PARSE=io` with `RATTLEKV_DISPATCH=N` to parse
requests on the assigned loop. This works with either one or two buffers.
The default is `owner`. Each batch gets its own reusable [index](../src/parsed.rt).
The loop records offsets into the client's existing input allocation,
using the [same RESP checks](../src/resp.rt) as the owner. It never sends
borrowed slices across threads. The input stays with the batch and the
owner reconstructs slices for one command at a time. Command selection,
expiry checks, storage operations and reply encoding stay on the owner.

The index has a budget of 256 arguments per client per turn, including
command names. At 128 events this bounds the number of recorded arguments
at 32,768 per loop turn across both buffers. The budget is independent of
the wire limit of 32 arguments per command. It limits speculative work
when an early command produces a large reply. It does not limit the
number of commands the server can execute in one pipeline.

Only complete frames enter the index. On an incomplete or malformed
frame the loop discards its tentative offsets. The owner executes the
valid prefix and passes the remainder to the original parser, including
a frame that would exceed the budget. If replies already reached 64 KiB,
the client retains the input starting at the first unexecuted command.
The next writable turn drains replies before indexing that tail again.
This preserves ordering even when a protocol error follows a large reply.

```sh
python3 tests/check.py --dispatch 4 --buffers 2 --parse io
python3 tests/dispatch.py
```

## Experimental epoll workers

Set `RATTLEKV_WORKERS` to a count from 1 to 64 on the standalone server.
The [workers](../src/shards.rt) share a nonblocking TCP listener. Each
connection stays on the loop that accepted it. The kernel distributes
accepts, so a few busy clients may load one loop disproportionately.
Parallelism comes from separate connections. A pipeline on one socket
still executes sequentially.

The default server has one store and takes no shard locks. Even a single
experimental worker uses 64 stores, each protected by a read-write lock.
The low six bits of FNV-1a over the binary key select the store. This
mapping is local to one process and is unrelated to Redis Cluster slots.
Each loop has its own descriptor table, read buffer and polling budget.

The [key range](../src/expiry.rt) used for expiry also drives routing.
When adding a multi-key command, include every source and destination
there. A 64-bit mask deduplicates shards. Workers acquire locks in
ascending shard order regardless of key order and hold them until the
command completes. No lock is held during socket I/O.

- GET, MGET, EXISTS, SINTERCARD, SUNION, SINTER and SDIFF use shared
  locks. Readers check absolute deadlines against one timestamp taken
  after acquiring the locks. Set algebra builds an owned result and
  releases the locks before encoding the members.
- Other commands use exclusive locks. A single-shard request runs directly
  on that store. A cross-shard write uses the same command functions via
  a view of the locked stores. Keys, values and timers stay on their
  original shards. MSETNX checks every key before the first write.
  SMOVE validates both types before removing a member. Set STORE commands
  finish computing their result before replacing an overlapping source.
- Multi-key writers check expiry at one timestamp after locking. MSET
  unconditionally replaces each value and clears its deadline. No current
  multi-key command adds a timer. A new command that schedules a deadline
  must also arm the worker that scheduled it.
- A worker tracks shards with pending timers after single-shard exclusive
  commands. Its next epoll timeout includes those shards even after the
  client leaves. Several workers can wake for the same timer. Each holds
  one lock at a time during cleanup and processes at most 64 expired keys
  per shard per turn. Many active timer queues can increase lock traffic.

The locking protocol and concurrent execution are outside the AnTT proofs.
Run the [cross-worker tests](../tests/shards.py) on Linux with access to
`/proc`. They inspect epoll registrations to ensure that two loops each
serve a writer and a reader. They race opposite key orders, include both
colliding and distinct shards, and check deadlines after failed writes
and destination aliases.

```sh
python3 tests/check.py --workers 4
python3 tests/shards.py
```

## Experimental shard owners

`RATTLEKV_OWNERS=N` starts N epoll loops and N stores, with N between
1 and 64. The [owner implementation](../src/owners.rt) maps a
logical shard to `shard % N`. Each store has a preferred loop. The
owner can hold its write guard across adjacent commands in a single
input batch. A partition lock still protects remote accesses.

The default migration threshold is four. Set `RATTLEKV_OWNER_STREAK`
to 1–255 to override it. A threshold of one moves a connection on the
first eligible remote command.

- GET uses a shared lock on its target. Remote MGET, EXISTS, SINTERCARD,
  SUNION, SINTER and SDIFF can also use shared snapshots without moving
  the socket. Cross-owner writes take all participating locks in ascending
  order. The loop releases its local guard before acquiring any other lock.
- A command for one remote partition that cannot use a shared snapshot
  counts toward that destination's streak. Short runs execute directly
  under its lock. A different destination, a local command, a shared read,
  a cross-owner command or the end of this dispatch batch resets the run.
  A batch ends when the supplied input runs out, a frame needs more bytes,
  a handoff is requested or the reply buffer reaches 64 KiB. TCP can split
  a client pipeline into several batches.
- At the threshold, dispatch stops before executing the remote frame.
  The sender releases its guard, removes the descriptor from its epoll
  instance and puts the entire client in the target's pending map. It
  registers the socket for writable events on the target, which wakes
  even when the client has sent its last byte. The new loop continues
  parsing from the buffered frame and appends to any earlier replies.
  A cursor avoids repeatedly shifting a pipeline with many handoffs.
  Normal write backpressure applies when the output batch is drained.
- The loop that schedules a timer tracks its partition, including timers
  scheduled on short remote visits. It keeps the wakeup after the socket
  has moved or closed. Owner mode shares the bounded expiry collector
  with the existing worker implementation.

The [handoff tests](../tests/owners.py) use Linux epoll registrations in
`/proc` to check immediate and four-command migration. They also cover
half-closed pipelines, reply order, expiration and cross-owner races.
Concurrent execution and socket transfer are outside the AnTT proofs.

```sh
python3 tests/check.py --owners 4
python3 tests/check.py --owners 4 --owner-streak 1
python3 tests/owners.py
```

## Experimental hybrid sharding

With `RATTLEKV_HYBRID=N` the standalone server starts 1–64 epoll loops.
[Hybrid](../src/hybrid.rt) keeps all 64 shared stores. Each loop knows
which shards prefer it by computing `shard % N`. Data stays in place.

- A candidate run consists of SET, INCR, DEL, MSET or MSETNX frames with
  the same shard mask and a single preferred loop. Different keys can
  collide on a shard. The decision uses the command shape before execution,
  so a failed conditional write can count toward the threshold.
- A remote loop probes each required write lock in ascending order. If a
  probe fails, the loop waits for that lock and remembers contention for
  this run. The next eligible frame at or beyond the fourth moves the
  socket. A quiet run moves it on the eighth. The receiver executes that
  frame. Hybrid ignores `RATTLEKV_OWNER_STREAK`.
- The preferred loop reuses the exact set of write locks for at most 16
  commands. A change of mask, any other command or the end of dispatch
  releases all locks and clears the run. Each command checks expiry as
  usual. The duration of a batch depends on the cost of its commands.
- Reads and writes spanning multiple preferred loops follow the shared
  path. GET and shared snapshots cannot trigger migration. A pipeline
  provides no transaction guarantee across commands.

The [hybrid tests](../tests/hybrid.py) inspect epoll registrations while
two clients compete on the second shard of a write. They also test
changes of mask, reversed key order, snapshots, expiry and half-close.
Concurrency and the socket handoff protocol remain outside the AnTT proofs.

```sh
python3 tests/check.py --hybrid 4
python3 tests/hybrid.py
```

### Load-aware handoff

Set `RATTLEKV_HYBRID_BALANCE=1` together with `RATTLEKV_HYBRID=N` to
limit incoming handoffs according to the number of open clients. This
option leaves the initial accept policy and shard placement unchanged.

The [admission function](../src/bounds.rt) takes the destination count
and the mean client count rounded down across N loops. It allows a move
when the destination has fewer than `max(4, mean + floor(mean / 2))`
clients. With 64 connections and four loops, a destination with 23 clients
can accept one more handoff. The floor of four lets small groups move.

- For writes to multiple shards on one preferred loop, the source checks
  the destination on the first write. For one shard it waits for a second
  matching write to skip the extra work on random keys.
- At the normal four- or eight-command threshold the source checks again
  and reserves a slot by atomic compare-and-exchange. On success the
  source decrements its count before the receiver can resume the socket.
  An in-flight socket belongs to the destination. Only opening and closing
  sockets change the total.
- A full destination or a lost reservation race leaves the client on its
  current loop. The loop reuses ordered guards for the rest of the run
  within the usual 16-command limit. A later run can try again.
- This threshold governs migration decisions. Accepts can exceed it, the
  mean can change during a reservation, and idle sockets count as load.
  A loop that is already overloaded does not proactively shed clients.

AnTT proves the admission comparison for its input values. The relaxed
atomic counters guide scheduling only. The shard locks still protect the
data. The [placement tests](../tests/balance.py) exercise simultaneous
reservations, closure, expiry and a return to distributed writes on the
same connections.

```sh
python3 tests/check.py --hybrid 4 --balance
python3 tests/balance.py
```

### Lock-aware routing

Set `RATTLEKV_HYBRID_BALANCE=locks` together with `RATTLEKV_HYBRID=N`.
This policy uses overlap among write locks to decide which sockets
benefit from sharing a loop. Data stays in the same 64 stores.

The [directory](../src/affinity.rt) records each loop's writer count,
the union of its writers' shard masks and a reference count per shard.
A socket contributes at most one mask. Registration and removal share a
mutex, taken without any store lock. The steady path for a matching mask
skips that mutex and reuses ordered write locks for up to 16 commands.

1. A new mask must meet the normal eligibility and repetition rules.
   The loop probes locks even on the original preferred loop. A failed
   probe on an earlier command allows a decision on the fourth write.
   Otherwise it takes eight. Reads, short runs and writes across multiple
   original owners cannot establish or replace a mask.
2. On qualification, remove the socket's previous contribution. Choose
   the loop with the most shards in common. When all overlaps are zero,
   choose the loop with the fewest registered writers. Ties keep the
   original preferred loop if it is tied for best, then the lowest
   qualifying loop number. Record the new contribution atomically with
   the choice. The [AnTT contract](../src/bounds.rt) covers the pairwise
   ranking decision. Synchronization and socket lifetimes rely on tests.
3. If the loop changes, the socket carries its mask and unexecuted
   request to the destination. Closing it removes its contribution.
   Shards used by other writers retain their reference counts.

Two different keys can share a lock. An idle client retains its last
qualifying mask until it changes or disconnects. If a new writer overlaps
several existing groups, the policy picks one of them. It does not move
the other sockets or guarantee a globally optimal assignment.

The [integration tests](../tests/affinity.py) inspect epoll placement
through hot and disjoint phases without reconnecting. They also exercise
partial overlap, reversed keys, expiry, half-close, malformed frames and
concurrent increments.

```sh
python3 tests/check.py --hybrid 4 --locks
python3 tests/affinity.py
```

## One keyspace, four value types

Each top-level key maps to a single [value](../src/kv.rt). A string holds
a byte vector. Hashes and sets hold boxed maps to keep the maps out of the
storage for string entries. A hash maps byte vectors to byte vectors.
A set maps each binary member to the unit value `()`. The same lookup, membership and removal contracts apply at
both levels.

[String options](../src/strings.rt) reuse a borrowed value for GETEX
and a mutable reference for GETSET and SET GET on hits. The handler
copies the previous bytes into the output before replacing them. A
failed NX or XX condition leaves the deadline intact. SET validates
the duration before the old type, while GETEX checks the key and type
before validating the duration. A standalone SET KEEPTTL refreshes the key,
then writes without clearing its deadline. SET with GET alone or with
exactly one NX or XX token uses the GETSET handler in either option
order. All other SET option lists go through the general parser,
including tokens containing NUL. The contracts cover individual lookup,
condition and overwrite operations. Protocol tests check
their composition, including wrong types and competing clients.
See the [lookup measurements](../results/lookup-reuse.md) and
[SET GET comparison](../results/set-get.md).

[Hash writes](../src/hashes.rt) validate the full argument count before
touching the map. HSET applies its pairs in order within one command.
Only the first insertion of a previously absent field contributes to the
reply. Updating a field leaves the key deadline intact. Removing the final
field removes the key and cancels its deadline. SET and MSET replace a
hash with a string. GET returns WRONGTYPE for a hash, while MGET returns
a null bulk string in that position.

HGETALL builds a complete RESP2 array in memory. Each field name precedes
its value and pair order is unspecified. The server has no aggregate hash
size limit. A large HGETALL can therefore allocate a large reply and delay
other clients. Use HMGET to request a bounded set of fields.

## Lists

[Lists](../src/lists.rt) store boxed `VecDeque<Vec<u8>>` values. The ring
buffer allows pushes and pops at either end without shifting the other
elements. It can retain spare capacity until the key is removed. Pushes
process arguments left to right, so LPUSH reverses the argument order at
the head. A counted RPOP returns elements from the tail inward. Duplicate
and empty binary elements are preserved.

The dispatcher routes L and R commands after GET and SET. The four-byte
pop commands share an ASCII case-insensitive suffix check. A scalar pop
returns one bulk reply directly. When given a count, both commands
validate it as a nonnegative signed 64-bit integer before
looking up the key. On a missing key the scalar form returns a null bulk
string and the counted form returns a null array. For a present list,
zero returns an empty array and large counts are capped at its length.
The final pop removes the key and deadline. LINDEX reads one element at a
zero-based index or counts back from the tail for a negative index. Missing
keys and out-of-range indexes return a null bulk. Redis checks the type
before validating the index. LRANGE uses an inclusive
stop. It clamps a negative start before the head to zero, while a stop
before the head yields an empty range. Large replies are fully buffered.

The [storage contracts](../src/kv.rt) describe the logical deque as a
sequence from the head. Each push adds one element at the specified end.
Each pop returns that endpoint, or None for an empty deque. The remaining
sequence is the original with the endpoint removed and its length is
reduced by one, saturating at zero. Separate tests cover count parsing,
multi-element commands, key deletion, expiry and RESP encoding.

## Set operations

[Set commands](../src/sets.rt) validate arity and key types before writing.
SADD and SREM count only changes, including when an argument is repeated.
SMOVE first checks for a missing source and validates the destination
before removal. Moving to the same key becomes a membership check. A
destination that already contains the member still causes removal from
a different source. Each surviving key retains its deadline.

Set algebra resolves every input before computing the result. A missing
source acts as an empty set, but a later type error still aborts the
command. SINTER starts with the smallest input. SDIFF starts with the
first. SUNION visits every input.

SINTERCARD counts matches in a separate scan. A single key or any number
of repetitions of the same key can use the set length, capped at a positive
LIMIT. Two distinct inputs need only a reference to the smaller base and a
reference to the other set. For more inputs, each new smallest set takes
the place of the base and the old base joins the other sources. Repetitions
of the first key can be skipped because it stays represented in one of
those two places. Every member of the base is checked against the remaining
sources until the first miss. A positive LIMIT stops the scan when that
many members match. LIMIT 0 counts all matches.

The three STORE variants compute a temporary set before changing the
destination, so sources may overlap the destination. Empty results delete
the key. Nonempty results replace the previous value and cancel its TTL.
The expiry scan checks all source keys, even during a cleanup backlog.
For SINTERCARD, the parser and the expiry scan share the key count check.

Large set operations run to completion on the event loop. SINTER, SDIFF
and SUNION can hold both a temporary set and its encoded reply in memory.
Use SINTERCARD when only the count is needed.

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

The default loop wakes for the earliest deadline and collects at most 64 expired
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

The experimental `RATTLEKV_POLL_BUDGET=credit` mode starts with one
probe. Each nonblocking wait consumes one attempt and each ready socket
adds six, up to 32 total. A lone socket after a blocking wait therefore
starts with six. An expiry timeout resets the window to one. As in the
other modes, an immediate collector pass leaves the window unchanged.
The `poll_credit` contract checks the update and both bounds, including
when the caller supplies values larger than an epoll batch. The
[socket tests](../tests/check.py) alternate 16 partially written requests
with a single completed frame and verify that the server sleeps again.

## Verification

The O3 build checks the contracts in [bounds.rt](../src/bounds.rt) using the AnTT
[default tactic](../proofs/Lib.antt). Decimal accumulation accepts exactly ASCII
digits whose next value fits the 1 MiB bound. The two-digit decoder
accepts precisely an ASCII digit from 1 to 9 followed by one from 0 to
9 and returns the corresponding length from 10 to 99.
The bulk endpoint calculation
succeeds exactly when the payload fits with room for two delimiter bytes.
The parser checks their contents. Changing the latter guard to reserve just
one byte caused the build to reject the `valid` clause in a mutation test.

The `mset_pairs` contract accepts precisely those argument counts of the form
`2k + 1` for positive `k` and returns that pair count. The extra argument is
the command. Removing the parity check made the build reject the `valid`
clause in a mutation test. Tests separately exercise duplicate keys, malformed requests,
concurrent readers and writers, and large replies.

The [storage layer](../src/kv.rt) has contracts for both maps.
Against Rattle's standard library map model, get returns the lookup result,
exists tests membership, put stores the supplied bytes, and remove returns
the previous value and leaves the key absent. Both mutations preserve lookups
of every other key. The overwrite proof covers buffer reuse and replacement.
Both string keys and hash fields use this operation. It releases oversized
buffers first, copies directly when the lengths match and uses the resizable
copy otherwise. The [storage measurements](../results/pair.md#isolating-storage-work)
separate the costs of a read, an existing-key write and a copy into a
known slot. Mutation tests replace each copy path with a clear and
require the overwrite proof to fail.

The `put_hash` contract requires installing the supplied map with the hash
tag while preserving other lookups. The `put_field` contract requires that
a field stores the new bytes, that every other field remains unchanged,
and that the return value is true exactly when the field was absent.
The loop summing the HSET count is tested separately.

The `put_set` contract checks that the set is installed under the supplied
key and preserves other keys. The `add_member` contract checks membership
after insertion, preservation of other members and the boolean returned
for a new or existing member. Set algebra, TTL interactions and atomicity
are covered by tests.

The network, command and framing code uses Rattle's Rust dialect. Full parser
and database semantics are covered only by examples and differential tests.
These local proofs give no guarantee of full Redis compatibility.

The [compatibility suite](../tests/check.py) compares raw RESP2 replies from
isolated servers, including binary data, signed integer boundaries, invalid
options, and seeded mixes of reads, writes and expiry changes. It also
checks slow readers, pipelined replies through depth 512, idle expiration
and concurrent updates. For HGETALL the [comparison](../tests/hashes.py)
validates the array and bulk lengths, rejects duplicate fields and compares
sorted pairs. [Set tests](../tests/sets.py) reject duplicate members and
ignore order for SMEMBERS, SINTER, SUNION and SDIFF. SMISMEMBER must
match Redis byte for byte. Twelve clients compete to move the same member
to different destinations, or contend for one SET NX or HSETNX. Eight
clients share a counter and must collectively receive each integer from
1 through 4,096 exactly once. Counter tests compare replies and stored
strings around powers of ten and both signed 64-bit limits. They probe
all 256 byte values at selected positions in 1, 18 and 19-byte inputs.
The suite also checks all ASCII casings of GET, SET, INCR, DECR, MSET,
LINDEX, LPOP and RPOP. It checks single-byte substitutions in command
names and 160 clients holding partial requests across three waves of
reconnects. These checks exercise behavior without measuring line or
branch coverage.

Redis 7.2.4 accepted GET with a trailing NUL in one run and rejected it
in others. The extra length checks for NUL-suffixed GET, SET, INCR, DECR,
MSET, LINDEX, LPOP and RPOP run against each RattleKV transport independently.
They require an error and an unchanged value. These cases are separate from
the 46,976 differential replies.

The [experimental segmented queue](../results/verified-blocks.md)
models its two ends and full interior blocks as one list. Its separate
build applies the same storage contracts as the release. The
[hybrid variant](../results/hybrid-lists.md) stores either a boxed
deque or a boxed segmented queue in the list value. Moving a full
deque into the middle preserves its logical sequence, including a
wrapped head. For every valid index, the returned deque and offset
identify a nonempty run. The proof covers every element through the
end of that deque. Splitting the run into physical slices and writing
RESP remain in the Rust-dialect handler. Run
`python3 tests/proofs.py --blocks` to check 13 invalid mutations
of the two layouts and their index arithmetic.

The [list reply experiment](../results/list-replies.md) compares
command recognition, scalar replies and array encoding separately.
Its Joined encoder delays each CRLF until it can write the next
bulk header. It appends the last CRLF even for an empty counted pop.
A pipeline test compares the complete byte stream through a final
PONG. Payloads include embedded CRLF, empty strings and decimal
length boundaries up to 100,000 bytes.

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

With `--hash`, the benchmark preloads one hash with 10,000 fields and
uses custom HSET and HGET commands. The client replaces `__rand_int__` in
the field name independently on each request. The harness changes all
values after warmup and checks the final field values and count
after each case. Use `--compare-auto` to include an adaptive run of the
same binary.

Pass `--set` to measure SADD and SISMEMBER with 10,000 possible members.
The harness clears the set after warmup and verifies its cardinality and
all members after timing. The [intersection benchmark](../tests/intersection_bench.py)
checks the exact overlap and both counts before and after measurement.
See the [set report](../results/sets.md) for commands and raw samples.

The [RPOP benchmark](../tests/rpop_bench.py) uses Linux perf to compare
retired user instructions and records per-thread user, system and run
queue time. A [separate probe](../tests/rpop_probe.py) samples the event
loop in a temporary build. See the [RPOP report](../results/rpop.md).

The [List benchmark](../tests/list_bench.py) checks every pushed value
outside the timed interval and the absence of the key after the last pop.
The [LIMIT investigation](../results/limit.md) compares fixed match
positions and different numbers of load generators.

The [wakeup benchmark](../tests/wakeup_bench.py) runs each command across all
modes in rotating order, with 16 connections and a fixed stop for SINTERCARD
LIMIT 10. It reports throughput, p99, CPU per request, time waiting for a CPU
and voluntary context switches. See the [comparison](../results/wakeup.md).

The [GET benchmark](../tests/get_bench.py) runs reads alone. It verifies all
preloaded values before warmup and after each timed case. Multiple
`--baseline` arguments add named builds to the rotation. Pass `--poll-budgets 8 auto`
to compare two overrides with the default. Use `--perf` on a host
with access to the Linux user instruction counter. Without it, rates,
latencies, CPU time and context switches are still recorded. See the
[GET profile](../results/get.md) for measurements and reproduction steps.
The [benchmark report](../results/README.md) includes earlier comparisons.
