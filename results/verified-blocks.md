# A verified segmented list for RattleKV

The experimental [block list](../experiments/blocks/src/lib.rt) passes
the original storage contracts and substantially reduces the cost of
growing a long list. **The single deque remains the default.** The new
layout needs 53.5% more anonymous memory for our one-item workload and
was slower on a range spanning two blocks in all three series.

## Proof boundary

The [AnTT model](../experiments/blocks/specs/Lib.antt) sees a single
sequence of byte strings. The first and last blocks may each hold zero
through 512 elements. Every block in the middle deque must hold exactly
512. The cached count must equal the length of the concatenation.
These conditions are fields of the Rattle type's invariant.

- Pushing an element onto either end of a full block transfers that
  block to the corresponding end of the middle deque. The resulting
  logical sequence must be the old sequence with one element prepended
  or appended.
- When removing from an empty end, the implementation takes the nearest
  full block, or transfers the opposite end if the middle is empty.
  The public pop methods prove both the returned option and the
  remaining sequence, including an empty list.
- For a valid zero-based index, `at` must return the same bytes as
  indexing the concatenation. The [proofs](../experiments/blocks/proofs/Lib.antt)
  establish the middle length and prove by induction that division by
  512 selects the block and the remainder selects the element.
- The library checks panic freedom under its contracts. Its allocation
  failure path can still terminate the server. The Rust-dialect command
  handlers validate signed indexes, normalize ranges and serialize
  replies. These steps rely on differential tests.

The [integration patch](../tests/verified-blocks.patch) changes the
queue type, construction and accessor calls. The original `kv::push`,
`kv::pop` and `kv::put_list` postconditions remain intact. The
[earlier prototype](lpush-latency.md) proved individual block operations
and relied on tests for the transitions between blocks.

Nine [negative tests](../tests/proofs.py) swapped the ends used to
transfer full blocks in both directions, returned the wrong end from
each public pop, broke the remainder and final-block indexes, or
returned just the first block's length. Each failed the intended
method's proof. The integrated server passed all 45,912 seeded Redis
comparisons and the integration suite in the default loop, four
sharded workers, two-buffer dispatch, rolling dispatch and adaptive
dispatch with balanced I/O parsing.

## Growth and memory

The [initial probe](blocklist-growth.json) at powers of two made the
new crossing at 1,048,576 elements look very cheap. The new layout
keeps its leading block outside the middle deque. The middle deque
therefore grows **512 elements later** for repeated LPUSH. The
[comparison](../tests/block_bench.py) measures both positions.

Each cell below gives median process CPU time in microseconds for
the 16 single-value pushes just after reaching the specified length.
One connection filled to 16 below each length in 16-value
commands and sent a pipeline ending exactly at the length before
the measured crossing. The driver checked every reply and the
complete final list. These isolated samples exclude scheduling delay.

| Server | CPU 10 at 1,048,576 | CPU 10 at 1,049,088 | CPU 2 at 1,048,576 | CPU 2 at 1,049,088 |
|---|---:|---:|---:|---:|
| Release | 5,340 | 5.1 | 4,857 | 4.2 |
| Prototype | 39.1 | 7.8 | 21.8 | 3.6 |
| Verified | 5.6 | 23.2 | 5.9 | 26.0 |
| Redis | 10.0 | 7.5 | 8.1 | 7.3 |

For a single 1,280,000-element list, median process anonymous memory
fell from 159,656 KiB to 111,308 KiB on both CPUs, a saving of 47.2 MiB.
For 65,536 separate keys with one 64-byte element each, the increase
over a fresh server was 17,260 KiB for the release, 29,576 KiB for
the prototype and 26,496 KiB for the verified implementation.
Each singleton now carries three deque headers and a count. Its
first element also uses the library's default growth policy. The
release allocates space for the exact initial argument count.

## Single-core throughput

Four rounds rotated the release, prototype, verified list and Redis
7.2.4 through all four positions and all ordered pairs of neighboring
servers. All three RattleKV builds used the [base-page launcher](../run-base-pages.py).
Redis ran with persistence disabled. Four pinned redis-benchmark
processes each used 16 clients at pipeline depth 16 over loopback TCP.
Rates are total commands divided by total timed seconds, including
client startup and exit. Median host utilization was 43.7% on
[CPU 10](blocklist-10.json) and 30.6% on [CPU 2](blocklist-2.json).

| CPU | Command | Release/s | Prototype/s | Verified/s | Redis/s | Verified vs release | Verified / Redis |
|---|---|---:|---:|---:|---:|---:|---:|
| 10 | LPUSH | 4,669,372 | 5,281,746 | 5,325,042 | 2,206,022 | +14.0% | 2.41× |
| 10 | RPOP | 5,367,344 | 5,481,633 | 5,819,899 | 1,886,809 | +8.4% | 3.08× |
| 10 | LINDEX | 5,239,198 | 5,465,754 | 5,795,886 | 1,733,162 | +10.6% | 3.34× |
| 10 | LRANGE | 2,105,956 | 1,876,559 | 2,078,588 | 830,348 | −1.3% | 2.50× |
| 2 | LPUSH | 4,640,654 | 4,722,741 | 4,392,583 | 2,290,478 | −5.3% | 1.92× |
| 2 | RPOP | 5,464,659 | 5,174,086 | 5,639,431 | 2,235,828 | +3.2% | 2.52× |
| 2 | LINDEX | 5,611,359 | 5,469,774 | 5,480,936 | 1,913,417 | −2.3% | 2.86× |
| 2 | LRANGE | 2,138,172 | 2,010,728 | 1,627,085 | 918,857 | −23.9% | 1.77× |

After a 128,000-push warmup and drain, LPUSH stored 1,280,000
64-byte values on one key. The driver verified length, type and every
payload before RPOP drained the queue. It then checked deletion and
loaded 4,096 distinct 64-byte strings. The read tests issued 640,000
LINDEX requests at position 2,048 and 128,000 LRANGE requests for
positions 2,040 through 2,055. Each read had a 10% warmup and a
byte-for-byte check before and after timing. Fixed positions make
these results specific to repeated reads across the middle boundary.

Two CPU 2 LRANGE samples took over 100 ms each, compared with 52–56 ms
for the other two verified samples. A [four-round repeat](blocklist-long.json)
on CPU 2 increased LRANGE to 1,280,000 requests. Median host utilization
was 24.5%. The verified build reached 2,325,557 ranges/s against
2,466,119 for the release and 881,226 for Redis. The gap to the
release narrowed to 5.7%. Disassembly shows a call to `Blocks::at`
per element in the range loop. These runs do not isolate its cost.

## Reproduce

Use Bash, Linux and the [build prerequisites](../README.md#run-locally).
The helper builds the server from a temporary package and leaves the
ordinary target intact. The random package names appear in the binaries'
source paths, so full file hashes can change. We compared the executable
`.text` sections of both helper builds with the measured binaries and
found them identical.

```sh
set -euo pipefail
./build-redis.sh
./experiments/blocks/build.sh
./experiments/blocks/build.sh --prototype
python3 tests/proofs.py --blocks
python3 -m unittest discover -s tests
check=(python3 tests/check.py --baseline build/rattlekv-blocks)
"${check[@]}"
"${check[@]}" --workers 4
"${check[@]}" --dispatch 4 --buffers 2
"${check[@]}" --dispatch 4 --buffers rolling
"${check[@]}" --dispatch 4 --parse io --accept balanced --buffers adaptive
python3 tests/lpush_bench.py --compare --boundaries --blocks build/rattlekv-blocks \
    --server-cpu 10 --client-cpus 12 13 14 15 --output build/blocklist-growth.json
run=(python3 tests/block_bench.py --prototype build/rattlekv-prototype --verified build/rattlekv-blocks)
"${run[@]}" --server-cpu 10 --client-cpus 12 13 14 15 --output build/blocklist-10.json
"${run[@]}" --server-cpu 2 --client-cpus 4 5 6 7 --output build/blocklist-2.json
"${run[@]}" --server-cpu 2 --client-cpus 4 5 6 7 --long-range --output build/blocklist-long.json
```

Validate and summarize the archived runs without launching servers.

```sh
PYTHONPATH=tests python3 - <<'PY'
import json
from pathlib import Path
import block_bench
import lpush_bench
for name in ("growth", "10", "2", "long"):
    driver = lpush_bench if name == "growth" else block_bench
    driver.summarize(json.loads(Path(f"results/blocklist-{name}.json").read_text()))
PY
```
