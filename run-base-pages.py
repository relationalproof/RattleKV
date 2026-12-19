#!/usr/bin/env python3
"""Launch one RattleKV server with Linux transparent huge pages disabled."""
import argparse
import ctypes
import os
from pathlib import Path

PR_SET_THP_DISABLE = 41


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path(__file__).resolve().parent / "bazel-bin/rattlekv")
    parser.add_argument("port", nargs="?", type=int, default=6380)
    args = parser.parse_args()
    # exec inherits the process flag. The parent and other servers keep their own policy.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_THP_DISABLE, 1, 0, 0, 0) != 0:
        parser.error(f"PR_SET_THP_DISABLE failed with {os.strerror(ctypes.get_errno())}")
    os.execv(args.binary, [str(args.binary), str(args.port)])


if __name__ == "__main__":
    main()
