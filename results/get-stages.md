# Where GET spends its instructions

The [direct encoder](../tests/get-direct.patch) saves 17 user instructions
on a 64-byte hit. It costs 10 more on each tested length of 100 bytes
or more. Its CPU cycle and TCP results do not support changing the
default. The experiment uses the server sources at `442e7d9`.

## In-memory replay

The [probe](../tests/get-stages.patch) builds 10,000 RESP2 requests for
16-byte keys. It inserts and reads every key in the same order, advancing
by 7,919 modulo 10,000. Before measurement it checks the entire response
of every batch against an independently formatted reply, then warms the
selected stage for one sweep. Each sample counts 500,000 hits in a fresh
process, between two pipe barriers. There are no sockets or expiring keys.
The [driver](../tests/get_stages.py) rotates the four stages and alternates
the order of the two builds over four rounds per CPU.

The table shows cumulative median retired user instructions per GET for
64-byte values. [CPU 14](get-stages-14.json) and [CPU 4](get-stages-4.json)
agree to the precision shown.

| Work included | Default P1 | Direct P1 | Default P16 | Direct P16 |
|---|---:|---:|---:|---:|
| Replay loop, RESP dispatch and GET check | 176.0 | 176.0 | 129.1 | 129.1 |
| Add expiry check and store lookup | 321.1 | 321.1 | 274.3 | 274.3 |
| Add value handling and reply encoding | 458.1 | 441.1 | 411.3 | 394.3 |
| Independent run through production dispatch | 470.1 | 453.1 | 397.9 | 380.9 |

At both depths, lookup adds about 145 instructions. The default reply
adds 137. These differences include probe branches and compiler barriers.
Production dispatch takes a different path through command recognition
and can inline different code. Its total can be lower than the third row.

The default stages values up to 128 bytes with their RESP header and
terminator, then appends the frame once. Direct appends the three pieces
separately for GET and GETDEL below 100 bytes. It avoids a payload copy
and simplifies decimal formatting, but requires more vector operations.
For larger values it calls the existing encoder after the length check.

| P16 value bytes | Change in production-path instructions per GET |
|---|---:|
| 0, 9 | −11 |
| 10, 16 | −7 |
| 64 | −17 |
| 99 | −13 |
| 100, 128, 129, 256 | +10 |

For a 64-byte hit, Direct retired four fewer branches per command.
The paired median change in production-path cycles was −4.4% at P1
and +22.1% at P16 on CPU 14. On CPU 4 it was +9.5% and −4.1%.
Even the unchanged lookup stage showed large swings in cycles.
Instruction counts were much more repeatable on this shared host.

## TCP comparison

[redis-benchmark](../tests/get_bench.py) ran 16 clients against one
loopback server at a time. Each of six rounds rotated Redis 7.2.4,
the release and Direct. All servers used 10,000 preloaded keys and
64-byte values. Each sample warmed up with 20% of the measured request
count, then ran 400,000 requests at P1 or 2,000,000 at P16. The driver
checked all keys after each sample. The table gives medians, with
server CPU time including kernel time and instructions limited to user
space.

| Server/client CPU | Depth | Server | GET/s | CPU µs/GET | Instructions/GET |
|---|---:|---|---:|---:|---:|
| [14/13](get-direct-14.json) | 1 | Redis | 185,453 | 3.188 | 5179.7 |
|  | 1 | RattleKV | 178,579 | 2.775 | 679.7 |
|  | 1 | Direct | 174,979 | 2.725 | 663.2 |
|  | 16 | Redis | 920,172 | 0.860 | 3179.1 |
|  | 16 | RattleKV | 2,064,031 | 0.320 | 407.0 |
|  | 16 | Direct | 1,854,862 | 0.343 | 389.5 |
| [4/5](get-direct-4.json) | 1 | Redis | 169,127 | 3.338 | 5240.9 |
|  | 1 | RattleKV | 164,897 | 3.062 | 685.4 |
|  | 1 | Direct | 162,536 | 3.037 | 668.6 |
|  | 16 | Redis | 807,422 | 0.975 | 3179.5 |
|  | 16 | RattleKV | 1,753,830 | 0.355 | 406.5 |
|  | 16 | Direct | 1,786,035 | 0.360 | 389.3 |

Pairing the GET/s measurements by round gives the following median
changes and wins. Ratios of the separate medians above can differ.

| Server CPU | Depth | RattleKV vs Redis | Direct vs RattleKV |
|---:|---:|---:|---:|
| 14 | 1 | -3.9% (2/6) | -3.1% (3/6) |
| 14 | 16 | +140.3% (6/6) | -3.8% (3/6) |
| 4 | 1 | -4.9% (2/6) | -2.9% (1/6) |
| 4 | 16 | +117.9% (6/6) | +3.2% (4/6) |

RattleKV won all twelve P16 rounds and four of twelve P1 rounds.
Median host CPU utilization including the benchmark was 88.5% on
the first run and 99.0% on the second. The P16 ratios varied from
1.01× to 2.84×. Both trials used the same AMD Ryzen AI MAX+ 395
machine. These results describe this busy host and this GET workload.

At P1 the default used less server CPU per request than Redis on both
placements but lost throughput. Direct saved about 17 instructions per
GET on the live server and lost ground at P1 on both placements.
A useful next measurement is a paired P1 run tracking *both* client
and server time spent executing, runnable and waiting for a CPU, or
asleep. That would help explain where the extra elapsed time goes.

## Reproduction

Use the [project build and Redis setup](../README.md), Linux perf access
for the grouped user counters, and two available pairs of logical CPUs.
The following commands run from the repository root. Each patch applies
only to a disposable build package. The uninstrumented Direct server
passed the Redis differential suite including 46,976 RESP2 comparisons
and the new binary GET and GETDEL pipeline checks.

```sh
set -eu
./build.sh
mkdir -p build
out=$(mktemp -d build/get_results_XXXXXXXX)
for name in before after direct
do
    work=$(mktemp -d build/get_trial_XXXXXXXX)
    cp -R src proofs BUILD.bazel "$work/"
    if [ "$name" != before ]; then
        git apply --directory "$work" tests/get-direct.patch
    fi
    if [ "$name" != direct ]; then
        git apply --directory "$work" tests/get-stages.patch
    fi
    ./build.sh "//$work:rattlekv"
    cp "bazel-bin/$work/rattlekv" "$out/$name"
    rm -rf -- "$work"
done
python3 tests/check.py --baseline "$out/direct"
for cpu in 14 4
do
    python3 tests/get_stages.py --cpu "$cpu" --builds "$out/before" "$out/after" \
        --output "$out/get-stages-$cpu.json"
done
for cpu in 14 4
do
    client=13
    if [ "$cpu" = 4 ]; then client=5; fi
    python3 tests/get_bench.py --server-cpu "$cpu" --client-cpu "$client" \
        --baseline "$out/direct" --rounds 6 --pipelines 1 16 --perf \
        --output "$out/get-direct-$cpu.json"
done
```

Print the archived stage reports without starting servers or perf.

```sh
python3 tests/get_stages.py --output results/get-stages-14.json
python3 tests/get_stages.py --output results/get-stages-4.json
```
