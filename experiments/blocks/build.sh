#!/usr/bin/env bash
# Build an isolated server with the alternative list implementation.
set -euo pipefail
cd "$(dirname "$0")/../.."
case "$*" in
    "") patches=(verified-blocks); name=rattlekv-blocks ;;
    --prototype) patches=(list-blocks); name=rattlekv-prototype ;;
    --hybrid) patches=(hybrid-lists); name=rattlekv-hybrid-lists ;;
    --match) patches=(hybrid-lists list-match); name=rattlekv-match ;;
    --access|--scalar|--joined) patches=(hybrid-lists list-match list-access); name=rattlekv-${1#--} ;;
    *) echo "Usage: $0 [--prototype|--hybrid|--match|--access|--scalar|--joined]" >&2; exit 2 ;;
esac
mkdir -p build
pkg=$(mktemp -d build/blocks_XXXXXXXX)
trap 'rm -rf -- "$pkg"' EXIT
cp -R BUILD.bazel src proofs "$pkg/"
for patch in "${patches[@]}"; do
    git apply --directory "$pkg" "tests/$patch.patch"
done
if [[ $* == --scalar ]]; then
    git apply --directory "$pkg" experiments/blocks/list-arrays.patch
elif [[ $* == --joined ]]; then
    git apply --directory "$pkg" experiments/blocks/list-joined.patch
fi
./build.sh "//$pkg:rattlekv"
cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
mv -f "$pkg/$name" "build/$name"
echo "Built build/$name"
