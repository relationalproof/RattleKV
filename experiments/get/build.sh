#!/usr/bin/env bash
# Relink the local Redis 7.2.4 benchmark, leaving the reference tools intact.
set -euo pipefail
cd "$(dirname "$0")/../../build/redis-7.2.4/src"
read -ra objects <<<"$(sed -n 's/^REDIS_BENCHMARK_OBJ=//p' Makefile)"
test "${#objects[@]}" -gt 0
libs=(../deps/hiredis/libhiredis.a ../deps/hdr_histogram/libhdrhistogram.a
      ../deps/jemalloc/lib/libjemalloc.a -lpthread -lm -ldl -lrt)
link=(gcc -O3 -flto -rdynamic)
stamps=(-Wall -Wextra -Werror -Wl,--wrap=send,--wrap=recv ../../../experiments/get/stamps.c)
"${link[@]}" -o ../../get-stamps "${stamps[@]}" "${objects[@]}" "${libs[@]}"
if [[ ${1:-} == --immediate ]]; then
    work=$(mktemp -d ../../get_client_XXXXXXXX)
    trap 'rm -rf -- "$work"' EXIT
    cp redis-benchmark.c "$work/"
    patch -s -d "$work" -p1 < ../../../experiments/get/immediate.patch
    read -ra flags <<<"$(sed -n 's/^PREV_FINAL_CFLAGS=//p' .make-settings)"
    test "${#flags[@]}" -gt 0
    gcc -iquote . "${flags[@]}" -c "$work/redis-benchmark.c" -o "$work/immediate.o"
    objects=("${objects[@]/redis-benchmark.o/$work\/immediate.o}")
    "${link[@]}" -o ../../get-immediate "${objects[@]}" "${libs[@]}"
    "${link[@]}" -o ../../get-immediate-stamps "${stamps[@]}" "${objects[@]}" "${libs[@]}"
fi
