#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
rattle=${RATTLE_DIR:-../../rattle/rattle}
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
exec "$bazel" build --override_module="rattle=$(realpath "$rattle")" //:rattlekv "$@"
