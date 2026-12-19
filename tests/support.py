"""Run isolated, disposable loopback servers for compatibility and timing."""
import contextlib
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REDIS = ROOT / "build/redis-7.2.4/src"
URING = ROOT / "build/rattlekv-uring"
HOST = "127.0.0.1"


def bulk(data):
    return b"$%d\r\n" % len(data) + data + b"\r\n"


def frame(*args):
    return b"*%d\r\n" % len(args) + b"".join(map(bulk, args))


def connect(port):
    return socket.create_connection((HOST, port), timeout=5)


def receive(sock, n):
    data = bytearray()
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise EOFError(f"connection closed after {len(data)} of {n} bytes")
        data.extend(part)
    return bytes(data)


@contextlib.contextmanager
def running_server(name, cpu=None, baseline=None, *, poll_budget=None, workers=None, owners=None,
                   owner_streak=None, hybrid=None, balance=False, locks=False, dispatch=None, buffers=None,
                   parse=None, accept=None, stdout=subprocess.DEVNULL, base_pages=False):
    with socket.socket() as s:
        s.bind((HOST, 0))
        port = s.getsockname()[1]
    if name in ("Redis", "RedisIO4"):
        cmd = [REDIS / "redis-server", "--port", str(port), "--bind", HOST,
               "--save", "", "--appendonly", "no"]
        if name == "RedisIO4":
            cmd.extend(["--io-threads", "4", "--io-threads-do-reads", "yes"])
    elif name in ("Uring", "JoinedEpoll", "Multishot"):
        cmd = [URING, str(port)]
        if name == "JoinedEpoll":
            cmd.append("--epoll")
        elif name == "Multishot":
            cmd.append("--multishot")
    elif name in ("RattleKV", "Auto"):
        cmd = [ROOT / "bazel-bin/rattlekv", str(port)]
    elif name == "Baseline" and baseline is not None:
        cmd = [baseline.resolve(), str(port)]
    else:
        raise ValueError(name)
    if base_pages:
        if name not in ("Baseline", "RattleKV"):
            raise ValueError("base pages require a RattleKV executable")
        cmd = [ROOT / "run-base-pages.py", "--binary", *cmd]
    if cpu is not None:
        cmd = ["taskset", "-c", str(cpu), *cmd]
    with tempfile.TemporaryDirectory() as cwd:
        # A comparison must never change the environment of the next server.
        if name == "Auto":
            poll_budget = "auto"
        env = os.environ.copy()
        env.pop("RATTLEKV_WORKERS", None)
        env.pop("RATTLEKV_OWNERS", None)
        env.pop("RATTLEKV_OWNER_STREAK", None)
        env.pop("RATTLEKV_HYBRID", None)
        env.pop("RATTLEKV_HYBRID_BALANCE", None)
        env.pop("RATTLEKV_DISPATCH", None)
        env.pop("RATTLEKV_DISPATCH_BUFFERS", None)
        env.pop("RATTLEKV_DISPATCH_PARSE", None)
        env.pop("RATTLEKV_DISPATCH_ACCEPT", None)
        if accept is not None:
            if dispatch is None or accept not in ("shared", "balanced"):
                raise ValueError((dispatch, accept))
            env["RATTLEKV_DISPATCH_ACCEPT"] = accept
        if parse is not None:
            if dispatch is None or parse not in ("owner", "io"):
                raise ValueError((dispatch, parse))
            env["RATTLEKV_DISPATCH_PARSE"] = parse
        if buffers is not None:
            probe = name == "Baseline" and buffers in ("threshold", "deferred", "whole", "gather")
            if dispatch is None or (not probe and str(buffers) not in ("1", "2", "rolling", "adaptive")):
                raise ValueError((dispatch, buffers))
            env["RATTLEKV_DISPATCH_BUFFERS"] = str(buffers)
        if dispatch is not None:
            if (name not in ("RattleKV", "Baseline") or not 2 <= dispatch <= 64
                    or workers is not None or owners is not None or hybrid is not None):
                raise ValueError((name, workers, owners, hybrid, dispatch))
            env["RATTLEKV_DISPATCH"] = str(dispatch)
        if balance or locks:
            if hybrid is None or (balance and locks):
                raise ValueError("choose one hybrid routing policy")
            env["RATTLEKV_HYBRID_BALANCE"] = "locks" if locks else "1"
        if hybrid is not None:
            if (name not in ("RattleKV", "Baseline") or not 1 <= hybrid <= 64
                    or workers is not None or owners is not None):
                raise ValueError((name, workers, owners, hybrid))
            env["RATTLEKV_HYBRID"] = str(hybrid)
        if owner_streak is not None:
            if owners is None or not 1 <= owner_streak <= 255:
                raise ValueError((owners, owner_streak))
            env["RATTLEKV_OWNER_STREAK"] = str(owner_streak)
        if owners is not None:
            if workers is not None or name not in ("RattleKV", "Baseline") or not 1 <= owners <= 64:
                raise ValueError((name, workers, owners))
            env["RATTLEKV_OWNERS"] = str(owners)
        if poll_budget is not None:
            env["RATTLEKV_POLL_BUDGET"] = poll_budget
        if workers is not None:
            if name not in ("RattleKV", "Baseline") or not 1 <= workers <= 64:
                raise ValueError((name, workers))
            env["RATTLEKV_WORKERS"] = str(workers)
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=stdout, env=env)
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    raise RuntimeError(f"{name} exited with {proc.returncode}")
                try:
                    with connect(port) as client:
                        client.sendall(frame(b"PING"))
                        if receive(client, 7) != b"+PONG\r\n":
                            raise RuntimeError("unexpected PING response")
                    break
                except ConnectionRefusedError:
                    time.sleep(0.01)
            else:
                raise TimeoutError(name)
            yield port, proc.pid
            if proc.poll() is not None:
                raise RuntimeError(f"{name} exited with {proc.returncode}")
        finally:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


@contextlib.contextmanager
def server(name, cpu=None, baseline=None):
    with running_server(name, cpu, baseline) as (port, _):
        yield port


def bulk_array(reply):
    """Decode a non-null array of non-null bulk strings, checking RESP framing."""
    header, data = reply.split(b"\r\n", 1)
    count = int(header[1:])
    assert header == b"*%d" % count and count >= 0
    parts = []
    pos = 0
    for _ in range(count):
        end = data.index(b"\r\n", pos)
        length = int(data[pos + 1:end])
        assert length >= 0 and data[pos:end] == b"$%d" % length
        pos = end + 2
        parts.append(data[pos:pos + length])
        pos += length
        assert data[pos:pos + 2] == b"\r\n"
        pos += 2
    assert pos == len(data)
    return parts
