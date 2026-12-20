"""Relate slow loopback replies to Linux socket timestamps and runnable delay."""
import argparse
import hashlib
import json
import os
import socket
import struct
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from bench import host_ticks
from block_bench import READS, load_list
from get_bench import switches
from list_bench import KEY, VALUE
from list_tail import BUILDS, distribution, topology
from lpush_bench import exchange, fill, rotation
from support import bulk, connect, frame, running_server

# Linux 64-bit UAPI: asm-generic/socket.h, linux/net_tstamp.h and errqueue.h.
SO_TIMESTAMPING = 37
TX_SOFTWARE, RX_SOFTWARE, SOFTWARE = 1 << 1, 1 << 3, 1 << 4
OPT_ID, OPT_TSONLY, OPT_ID_TCP = 1 << 7, 1 << 11, 1 << 16
IP_RECVERR, ORIGIN_TIMESTAMP = 11, 4
MODES = ("Flat", "Joined", "Sleep", "Redis")
CASES = ("PING", "LINDEX", "LRANGE", "RPOP 16")
SLOW = 1_000_000
WARM = 256
BLOCK = 512
# Stored in ns for each slow reply. The first three fields partition the RTT.
FIELDS = ("send", "turnaround", "receive", "server_wait", "client_wait", "bracket")


def stamp(ancillary, flags, expected_id=None):
    if flags & (socket.MSG_CTRUNC | socket.MSG_TRUNC):
        raise ValueError("truncated timestamp message")
    timestamp = None
    tx_id = None
    for level, kind, data in ancillary:
        if (level, kind) == (socket.SOL_SOCKET, SO_TIMESTAMPING):
            sec, ns = struct.unpack_from("=qq", data)
            timestamp = sec * 1_000_000_000 + ns
        if (level, kind) == (socket.IPPROTO_IP, IP_RECVERR):
            _, origin, _, _, _, info, tx_id = struct.unpack_from("=IBBBBII", data)
            if origin != ORIGIN_TIMESTAMP or info != 0:
                raise ValueError("unexpected TX event")
    if not timestamp or tx_id != expected_id:
        raise ValueError(f"missing timestamp or unexpected TX byte id {tx_id}, expected {expected_id}")
    return timestamp


def enable_timestamps(sock):
    if sys.platform != "linux" or struct.calcsize("l") != 8:
        raise RuntimeError("this probe requires a 64-bit Linux socket ABI")
    sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPING,
                    TX_SOFTWARE | RX_SOFTWARE | SOFTWARE | OPT_ID | OPT_TSONLY | OPT_ID_TCP)


def request(sock, wire, reply, server, client, byte_id):
    # Keep parsing and error-queue reads outside the measured interval.
    outer = time.perf_counter_ns()
    s0 = os.pread(server, 128, 0)
    c0 = os.pread(client, 128, 0)
    start = time.time_ns()
    sock.sendall(wire)
    data, rx, flags, _ = sock.recvmsg(len(reply), 256, socket.MSG_WAITALL)
    end = time.time_ns()
    c1 = os.pread(client, 128, 0)
    s1 = os.pread(server, 128, 0)
    # schedstat covers a slightly wider window. Keep its excess for filtering.
    bracket = time.perf_counter_ns() - outer - (end - start)
    if data != reply:
        raise ValueError("incorrect or incomplete reply")
    _, tx, tx_flags, _ = sock.recvmsg(1, 256, socket.MSG_ERRQUEUE | socket.MSG_DONTWAIT)
    sent = stamp(tx, tx_flags, byte_id)
    arrived = stamp(rx, flags)
    if not start <= sent <= arrived <= end or bracket < 0:
        raise ValueError("inconsistent clocks or packet timestamps")
    sw = int(s1.split()[1]) - int(s0.split()[1])
    cw = int(c1.split()[1]) - int(c0.split()[1])
    if sw < 0 or cw < 0:
        raise ValueError("scheduler counters moved backwards")
    return sent - start, arrived - sent, end - arrived, sw, cw, bracket


def setup(sock, label, n):
    if label == "PING":
        return frame(b"PING"), b"+PONG\r\n"
    if label == "RPOP 16":
        fill(sock, 0, 16 * n)
        return frame(b"RPOP", KEY, b"16"), b"*16\r\n" + bulk(VALUE) * 16
    values = [b"%064d" % i for i in range(4096)]
    load_list(sock, values)
    reply = bulk(values[2048]) if label == "LINDEX" else b"*16\r\n" + b"".join(map(bulk, values[2040:2056]))
    return frame(label.encode(), KEY, *READS[label]), reply


def run_case(servers, label, blocks, idle_us, control, *, prepare=setup, track_switches=False):
    modes = tuple(servers)
    if len(modes) != 4:
        raise ValueError("balanced rotation requires four servers")
    rows = {m: dict(case=label, server=m, elapsed_ns=0, cpu_ns=0, batches=[], slow=[]) for m in modes}
    samples = {m: [] for m in modes}
    pause = idle_us / 1e6
    with ExitStack() as stack:
        client = stack.enter_context(open("/proc/thread-self/schedstat", "rb", buffering=0)).fileno()
        connections = {}
        for m, (port, pid) in servers.items():
            sock = stack.enter_context(connect(port))
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            wire, reply = prepare(sock, label, blocks * BLOCK + WARM)
            for _ in range(WARM):
                exchange(sock, wire, reply)
            # Use kernel timeouts so MSG_WAITALL is effective on a blocking socket.
            sock.settimeout(None)
            for opt in (socket.SO_RCVTIMEO, socket.SO_SNDTIMEO):
                sock.setsockopt(socket.SOL_SOCKET, opt, struct.pack("ll", 5, 0))
            if not control:
                enable_timestamps(sock)
            fd = stack.enter_context(open(f"/proc/{pid}/schedstat", "rb", buffering=0)).fileno()
            connections[m] = sock, wire, reply, fd

        before = host_ticks()
        for i, mode in rotation(blocks, modes):
            sock, wire, reply, fd = connections[mode]
            row = rows[mode]
            pos = (i - 1) * BLOCK
            if track_switches:
                pid = servers[mode][1]
                previous = switches(pid)
            cpu = int(os.pread(fd, 128, 0).split()[0])
            start = time.perf_counter_ns()
            for j in range(pos, pos + BLOCK):
                if pause:
                    time.sleep(pause)
                if control:
                    t = time.time_ns()
                    sock.sendall(wire)
                    data = sock.recv(len(reply), socket.MSG_WAITALL)
                    elapsed = time.time_ns() - t
                    if data != reply:
                        raise ValueError("incorrect control reply")
                else:
                    # OPT_ID_TCP numbers bytes from zero after warmup.
                    byte_id = (j + 1) * len(wire) - 1
                    event = request(sock, wire, reply, fd, client, byte_id)
                    elapsed = sum(event[:3])
                    if elapsed >= SLOW:
                        row["slow"].append((j, *event))
                samples[mode].append(elapsed)
            row["elapsed_ns"] += time.perf_counter_ns() - start
            row["cpu_ns"] += int(os.pread(fd, 128, 0).split()[0]) - cpu
            if track_switches:
                for key, value in switches(pid).items():
                    row[key] = row.get(key, 0) + value - previous[key]
            row["batches"].append(sum(t >= SLOW for t in samples[mode][pos:]))
        after = host_ticks()
        for m, (sock, _, _, _) in connections.items():
            if not control:
                sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPING, 0)
            exchange(sock, frame(b"PING"), b"+PONG\r\n")
            if label in READS:
                exchange(sock, frame(b"DEL", KEY), b":1\r\n")
            exchange(sock, frame(b"TYPE", KEY), b"+none\r\n")
            rows[m]["latency_ns"] = distribution(samples[m])
    busy = (after[0] - before[0]) / (after[1] - before[1])
    return dict(case=label, busy=busy, rows=list(rows.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--blocks", type=int, default=32)
    parser.add_argument("--idle-us", type=int, default=0)
    parser.add_argument("--control", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    server, client = args.server_cpu, args.client_cpu
    if not {server, client} <= os.sched_getaffinity(0) or topology(server) & topology(client):
        parser.error("choose different physical cores")
    if args.blocks < 4 or args.blocks % 4 or args.idle_us < 0 or "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("choose whole rotations, nonnegative pacing and unset RATTLEKV_POLL_BUDGET")
    paths = {m: BUILDS["Joined" if m == "Sleep" else m] for m in MODES}
    report = dict(server_cpu=server, client_cpu=client, blocks=args.blocks, block_size=BLOCK,
                  idle_us=args.idle_us, control=args.control, fields=["index", *FIELDS], cases=[],
                  sha256={m: hashlib.sha256(b.read_bytes()).hexdigest() for m, b in paths.items()})
    os.sched_setaffinity(0, {client})
    with ExitStack() as stack:
        servers = {}
        for m, path in paths.items():
            kind = "Redis" if m == "Redis" else "Baseline"
            servers[m] = stack.enter_context(running_server(kind, server, path, base_pages=m != "Redis",
                                                           poll_budget="0" if m == "Sleep" else None))
            if os.sched_getaffinity(servers[m][1]) != {server}:
                raise RuntimeError(f"unexpected CPU affinity for {m}")
        for label in CASES:
            result = run_case(servers, label, args.blocks, args.idle_us, args.control)
            report["cases"].append(result)
            print(label, round(result["busy"], 2), [(r["server"], sum(r["batches"])) for r in result["rows"]], flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
