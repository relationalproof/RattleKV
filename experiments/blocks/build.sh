#!/usr/bin/env bash
# Build an isolated server with the alternative list implementation.
set -euo pipefail
cd "$(dirname "$0")/../.."
case "$*" in
    "") patch=verified-blocks; name=rattlekv-blocks ;;
    --hybrid) patch=hybrid-lists; name=rattlekv-hybrid-lists ;;
    --prototype) patch=list-blocks; name=rattlekv-prototype ;;
    *) echo "Usage: $0 [--prototype|--hybrid]" >&2; exit 2 ;;
esac
mkdir -p build
pkg=$(mktemp -d build/blocks_XXXXXXXX)
trap 'rm -rf -- "$pkg"' EXIT
cp -R BUILD.bazel src proofs "$pkg/"
git apply --directory "$pkg" "tests/$patch.patch"
./build.sh "//$pkg:rattlekv"
cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
mv -f "$pkg/$name" "build/$name"
echo "Built build/$name"
