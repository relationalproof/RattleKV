#!/usr/bin/env bash
# Build the reference server and its matching client tools locally.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
cd build
archive=redis-7.2.4.tar.gz
if [[ ! -f "$archive" ]]; then
    curl -fLSs "https://download.redis.io/releases/$archive" -o "$archive.tmp"
    mv "$archive.tmp" "$archive"
fi
# https://github.com/redis/redis-hashes
echo "8d104c26a154b29fd67d6568b4f375212212ad41e0c2caa3d66480e78dbd3b59  $archive" | sha256sum -c -
if [[ ! -f redis-7.2.4/Makefile ]]; then
    tar -xzf "$archive"
fi
# Keep Redis release metadata independent of the parent project.
export GIT_CEILING_DIRECTORIES="$PWD"
make -C redis-7.2.4 -j"${JOBS:-8}"
