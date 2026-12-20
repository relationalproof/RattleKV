#!/usr/bin/env bash
# Build all policies in a comparison into one verified executable.
set -euo pipefail
cd "$(dirname "$0")/../.."
case "$*" in
    "") name=rattlekv-burst ;;
    --rate) name=rattlekv-rate ;;
    *) echo "Usage: $0 [--rate]" >&2; exit 2 ;;
esac
mkdir -p build
pkg=$(mktemp -d build/polling_XXXXXXXX)
trap 'rm -rf -- "$pkg"' EXIT
cp -R BUILD.bazel src proofs "$pkg/"
git apply --directory "$pkg" experiments/polling/burst.patch
if [[ $name == rattlekv-rate ]]; then
    git apply --directory "$pkg" experiments/polling/rate.patch
fi
./build.sh "//$pkg:rattlekv"
cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
mv -f "$pkg/$name" "build/$name"
echo "Built build/$name"
