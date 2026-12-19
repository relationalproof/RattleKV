#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
rattle=${RATTLE_DIR:-../../rattle/rattle}
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
./build.sh
mkdir -p build
work=$(mktemp -d build/uring_XXXXXXXX)
trap 'rm -rf "$work"' EXIT
cp -r src proofs "$work/"
cp experiments/uring/BUILD.bazel.in "$work/BUILD.bazel"
cp experiments/uring/driver.c "$work/"
sed 's/^fn main()/fn standalone_main()/' src/main.rt >"$work/src/lib.rt"
cat experiments/uring/bridge.rt >>"$work/src/lib.rt"
rm "$work/src/main.rt"
"$bazel" build --override_module="rattle=$(realpath "$rattle")" "//$work:engine" "//$work:ring"
install -m 755 "bazel-bin/$work/ring" build/rattlekv-uring
