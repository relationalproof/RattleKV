# LINDEX and RPOP on hybrid lists

**Keep Access opt-in.** LINDEX retired 13.9% fewer user instructions
than the previous hybrid build. RPOP saved 2.2%. The candidate beat
Redis in all 32 paired throughput comparisons, but the gains over
Hybrid did not repeat across CPU placements. LRANGE throughput fell
in both series.

## What changed

[Hybrid lists](hybrid-lists.md) store up to 512 elements in one deque.
A push past that threshold promotes the list into blocks. The
Access build combines the [matcher](../tests/list-match.patch) and
[short reply encoder](../tests/list-access.patch). It keeps the hybrid representation,
the existing index bounds checks and the verified push, pop and block
lookup operations.

- **Command matching.** The earlier handler compared the command with
  LPUSH and RPUSH before checking LINDEX. Access checks a six-byte
  command against two fixed three-byte ASCII fragments first. All 64
  ASCII casings work. The handler still checks the key and type before
  parsing the index.
- **Short replies.** The shared encoder stages small payloads and their
  headers in a temporary frame before copying that frame into the output
  buffer. For list elements shorter than 100 bytes, Access emits a
  one- or two-digit bulk header, the original payload and CRLF directly
  into the buffer. This removes one payload copy. Longer values use the
  shared encoder. The change covers scalar and counted pops, LINDEX and
  LRANGE.
- **Alternatives tested.** A direct index accessor compiled to a separate
  call. The existing block-and-offset lookup was already inlined.
  In a local depth-512 probe alternating positive and negative indexes
  on 4,096 elements, the accessor increased retired instructions.
  Extra inlining hints on pop methods also had little effect. Neither
  change is in the measured build.

The matcher and encoder are in the Rust-dialect handler, outside the
storage proofs. [Command tests](../tests/check.py) exercise each byte
at every LINDEX position and reject malformed lengths. We added 876
[Redis differential cases](../tests/lists.py) including every payload
length from 0 through 129, larger binary payloads, ranges and pops from
both ends. Access passed 46,976 RESP2 comparisons and the integration
suite under each of the five configurations below.

## Measurement

The [driver](../tests/block_bench.py) rotates the release (Flat),
previous Hybrid, Access and Redis 7.2.4 through all four positions.
Each run uses a single server loop on one core and four redis-benchmark
generators on four other cores over loopback TCP, 16 clients per
generator and pipeline depth 16. All RattleKV builds use base pages.
Redis runs without persistence.

Each trial pushes 1,280,000 values of 64 bytes and drains the list with
scalar RPOP. It then loads 4,096 distinct 64-byte values and checks
the exact replies before and after timing 640,000 LINDEX requests at
index 2048 and 1,280,000 LRANGE requests spanning indexes 2040–2055.
The range crosses a block boundary. These timings do not establish the
cost of arbitrary element lengths or pipeline depths.

## Retired instructions and cycles

Each figure divides total user-space events over the four rounds on
[CPU 10](list-access-10.json) by total timed requests. The percentage
compares instructions with Hybrid. Access used fewer instructions in
every paired round for all three commands. RPOP still needed about
seven more instructions than Flat. LINDEX used about 82 fewer than Flat.

| Command | Flat instructions | Hybrid instructions | Access instructions | Change | Hybrid cycles | Access cycles |
|---|---:|---:|---:|---:|---:|---:|
| RPOP | 606.2 | 627.4 | 613.5 | −2.2% | 244.9 | 229.5 |
| LINDEX | 758.1 | 785.2 | 676.2 | −13.9% | 222.0 | 184.4 |
| LRANGE | 3,281.0 | 3,283.1 | 2,937.2 | −10.5% | 940.7 | 837.5 |

## Throughput

Rates divide total requests by total elapsed seconds per command.
The percentage compares Access with Hybrid.

| CPU | Command | Flat/s | Hybrid/s | Access/s | Redis/s | Change | Access / Redis |
|---|---|---:|---:|---:|---:|---:|---:|
| 10 | LPUSH | 3,446,301 | 3,962,791 | 3,918,140 | 1,624,058 | -1.1% | 2.41× |
| 10 | RPOP | 3,754,564 | 4,138,671 | 4,211,912 | 1,468,875 | +1.8% | 2.87× |
| 10 | LINDEX | 3,517,714 | 4,218,530 | 4,301,260 | 1,098,604 | +2.0% | 3.92× |
| 10 | LRANGE | 1,407,885 | 1,896,617 | 1,698,743 | 622,527 | -10.4% | 2.73× |
| 2 | LPUSH | 2,761,126 | 3,096,506 | 2,754,740 | 1,064,764 | -11.0% | 2.59× |
| 2 | RPOP | 3,144,244 | 3,429,738 | 3,026,245 | 1,055,678 | -11.8% | 2.87× |
| 2 | LINDEX | 3,118,370 | 3,387,103 | 3,134,687 | 913,332 | -7.5% | 3.43× |
| 2 | LRANGE | 1,154,020 | 1,346,487 | 1,160,429 | 397,228 | -13.8% | 2.92× |

Median host utilization was 80.0% on CPU 10 and 99.4% on
[CPU 2](list-access-2.json). On CPU 2, even LPUSH, which used the
same push implementation, lost 11.0% against Hybrid. These two series
change CPU placement, background load and instrumentation together.
They do not identify the effect of any one factor on throughput.

Main-thread CPU and runnable queue wait in ns per command give more
detail. These come from Linux schedstat. Neither includes time asleep
waiting for a socket.

| CPU | Command | Hybrid CPU | Access CPU | Hybrid wait | Access wait |
|---|---|---:|---:|---:|---:|
| 10 | RPOP | 152.5 | 145.8 | 8.2 | 5.1 |
| 10 | LINDEX | 143.2 | 131.0 | 6.3 | 10.3 |
| 10 | LRANGE | 367.4 | 360.8 | 33.0 | 67.9 |
| 2 | RPOP | 165.1 | 178.7 | 31.3 | 49.9 |
| 2 | LINDEX | 158.3 | 153.3 | 36.3 | 60.0 |
| 2 | LRANGE | 430.3 | 423.3 | 160.3 | 213.0 |

LINDEX and LRANGE used less CPU per request in both series. For LRANGE
the extra runnable wait exceeded the CPU saving in each series. RPOP
lost all four throughput comparisons with Hybrid on CPU 2. The next
useful test is to measure command matching alone and separate scalar
replies from the repeated appends in LRANGE on quieter cores.

## Reproduction

The first run uses Linux perf to count user instructions and cycles in
the single RattleKV server thread. The benchmark excludes LPUSH, read
warmups and Redis from counter collection. The second run uses different
cores with counters off. Use the existing build setup at the repository
root and choose separate physical cores.

```sh
set -euo pipefail
./build-redis.sh
./experiments/blocks/build.sh --hybrid
./experiments/blocks/build.sh --access
python3 -m unittest discover -s tests
check=(python3 tests/check.py --baseline build/rattlekv-access)
"${check[@]}"
"${check[@]}" --dispatch 4 --buffers 2
"${check[@]}" --dispatch 4 --buffers rolling
"${check[@]}" --dispatch 4 --parse io --accept balanced --buffers adaptive
"${check[@]}" --workers 4
run=(python3 tests/block_bench.py --access build/rattlekv-access --hybrid build/rattlekv-hybrid-lists --long-range)
"${run[@]}" --server-cpu 10 --client-cpus 12 13 14 15 --counters --output build/list-access-10.json
"${run[@]}" --server-cpu 2 --client-cpus 4 5 6 7 --output build/list-access-2.json
```

Validate the archived rotations and print per-command summaries.

```sh
PYTHONPATH=tests python3 - <<'PY'
import json
from pathlib import Path
import block_bench
for cpu in (10, 2):
    block_bench.summarize(json.loads(Path(f"results/list-access-{cpu}.json").read_text()))
PY
```
