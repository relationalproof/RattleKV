#!/usr/bin/env bash
# Use the same verified executable for Fixed, Auto and Burst.
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p build
pkg=$(mktemp -d build/polling_XXXXXXXX)
trap 'rm -rf -- "$pkg"' EXIT
cp -R BUILD.bazel src proofs "$pkg/"
git apply --directory "$pkg" experiments/polling/burst.patch
./build.sh "//$pkg:rattlekv"
cp "bazel-bin/$pkg/rattlekv" "$pkg/rattlekv-burst"
mv -f "$pkg/rattlekv-burst" build/rattlekv-burst
echo "Built build/rattlekv-burst"
