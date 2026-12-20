#!/usr/bin/env bash
# Relink the local Redis 7.2.4 benchmark, leaving the reference tools intact.
set -euo pipefail
cd "$(dirname "$0")/../../build/redis-7.2.4/src"
read -ra objects <<<"$(sed -n 's/^REDIS_BENCHMARK_OBJ=//p' Makefile)"
test "${#objects[@]}" -gt 0
gcc -O3 -flto -rdynamic -Wall -Wextra -Werror -o ../../get-stamps \
    -Wl,--wrap=send,--wrap=recv ../../../experiments/get/stamps.c "${objects[@]}" \
    ../deps/hiredis/libhiredis.a ../deps/hdr_histogram/libhdrhistogram.a \
    ../deps/jemalloc/lib/libjemalloc.a -lpthread -lm -ldl -lrt
