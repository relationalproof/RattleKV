#!/usr/bin/env bash
# Build all policies in a comparison into one verified executable.
set -euo pipefail
cd "$(dirname "$0")/../.."
case "$*" in
    "") name=rattlekv-burst ;;
    --rate) name=rattlekv-rate ;;
    --rate64) name=rattlekv-rate64 ;;
    --stage) name=rattlekv-stage ;;
    --gap) name=rattlekv-gap ;;
    --gap-counts) name=rattlekv-gap-counts ;;
    --probes) name=rattlekv-probes ;;
    *) echo "Usage: $0 [--rate|--rate64|--stage|--gap|--gap-counts|--probes]" >&2; exit 2 ;;
esac
mkdir -p build
pkg=$(mktemp -d build/polling_XXXXXXXX)
trap 'rm -rf -- "$pkg"' EXIT
cp -R BUILD.bazel src proofs "$pkg/"
git apply --directory "$pkg" experiments/polling/burst.patch
if [[ $name == rattlekv-gap* ]]; then
    git apply --directory "$pkg" experiments/polling/gap.patch
    if [[ $name == rattlekv-gap-counts ]]; then
        git apply --directory "$pkg" experiments/polling/gap-counts.patch
    fi
elif [[ $name == rattlekv-probes ]]; then
    git apply --directory "$pkg" experiments/polling/probes.patch
elif [[ $name != rattlekv-burst ]]; then
    git apply --directory "$pkg" experiments/polling/rate.patch
fi
if [[ $name == rattlekv-rate64 || $name == rattlekv-stage ]]; then
    git apply --directory "$pkg" experiments/polling/rate64.patch
fi
if [[ $name == rattlekv-stage ]]; then
    git apply --directory "$pkg" experiments/polling/stage.patch
fi
./build.sh "//$pkg:rattlekv"
cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
mv -f "$pkg/$name" "build/$name"
echo "Built build/$name"
