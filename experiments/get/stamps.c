// Linux loopback diagnostic for single-threaded redis-benchmark GET, P1.
// Timestamp one connection. All other sockets use the usual send and recv.
#include <errno.h>
#include <linux/net_tstamp.h>
#include <netinet/in.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <linux/errqueue.h>

ssize_t __real_send(int, const void *, size_t, int);
ssize_t __real_recv(int, void *, size_t, int);

struct event { uint64_t start, tx, rx, end; };
static struct event events[131072];
static unsigned count, pending;
static int target = -1;
static FILE *trace;

static void require(int ok, const char *what) {
    if (!ok) {
        fprintf(stderr, "GET trace failed at %s\n", what);
        _Exit(2);
    }
}

static void finish(void) {
    require(!pending && count > 1, "incomplete trace");
    require(fwrite(events, sizeof *events, count, trace) == count, "write");
    require(fclose(trace) == 0, "close");
}

static uint64_t ns(struct timespec t) {
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static uint64_t now(void) {
    struct timespec t;
    require(clock_gettime(CLOCK_REALTIME, &t) == 0, "clock");
    return ns(t);
}

static uint64_t timestamp(int fd, void *buf, size_t size, int tx) {
    union { struct cmsghdr align; char bytes[256]; } control;
    struct iovec iov = {buf, size};
    struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1,
                         .msg_control = control.bytes, .msg_controllen = sizeof control.bytes};
    ssize_t n = recvmsg(fd, &msg, tx ? MSG_ERRQUEUE | MSG_DONTWAIT : 0);
    require(n == (tx ? 0 : 71) && !(msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)), "recvmsg");
    uint64_t stamp = 0;
    int id = 0;
    for (struct cmsghdr *c = CMSG_FIRSTHDR(&msg); c; c = CMSG_NXTHDR(&msg, c)) {
        if (c->cmsg_level == SOL_SOCKET && c->cmsg_type == SCM_TIMESTAMPING) {
            struct scm_timestamping t;
            require(!stamp && c->cmsg_len >= CMSG_LEN(sizeof t), "timestamp size");
            memcpy(&t, CMSG_DATA(c), sizeof t);
            stamp = ns(t.ts[0]);
        }
        if (c->cmsg_level == IPPROTO_IP && c->cmsg_type == IP_RECVERR) {
            struct sock_extended_err e;
            require(tx && !id && c->cmsg_len >= CMSG_LEN(sizeof e), "TX metadata");
            memcpy(&e, CMSG_DATA(c), sizeof e);
            require(e.ee_errno == ENOMSG && e.ee_origin == SO_EE_ORIGIN_TIMESTAMPING &&
                    e.ee_info == SCM_TSTAMP_SND && e.ee_data == (count + 1) * 36 - 1, "TX byte ID");
            id = 1;
        }
    }
    require(stamp && id == tx, "missing timestamp");
    return stamp;
}

static void select_socket(int fd) {
    static int seen[16];
    static unsigned used;
    for (unsigned i = 0; i < used; i++) if (seen[i] == fd) return;
    require(used < 16 && getenv("GET_LANE") && getenv("GET_TRACE"), "trace configuration");
    seen[used++] = fd;
    if (used - 1 != strtoul(getenv("GET_LANE"), NULL, 10)) return;
    target = fd;
    trace = fopen(getenv("GET_TRACE"), "wbx");
    require(trace && atexit(finish) == 0, "trace file");
    int mask = SOF_TIMESTAMPING_SOFTWARE | SOF_TIMESTAMPING_TX_SOFTWARE |
               SOF_TIMESTAMPING_RX_SOFTWARE | SOF_TIMESTAMPING_OPT_ID |
               SOF_TIMESTAMPING_OPT_TSONLY | SOF_TIMESTAMPING_OPT_ID_TCP;
    require(setsockopt(fd, SOL_SOCKET, SO_TIMESTAMPING, &mask, sizeof mask) == 0, "setsockopt");
}

ssize_t __wrap_send(int fd, const void *buf, size_t size, int flags) {
    static const char prefix[] = "*2\r\n$3\r\nGET\r\n$16\r\nkey:";
    if (target < 0 && size == 36 && !memcmp(buf, prefix, sizeof prefix - 1)) select_socket(fd);
    if (fd != target) return __real_send(fd, buf, size, flags);
    require(!pending && count < sizeof events / sizeof *events && size == 36 &&
            !memcmp(buf, prefix, sizeof prefix - 1), "P1 GET");
    pending = 1;
    events[count].start = now();
    ssize_t n = __real_send(fd, buf, size, flags);
    require(n == 36, "short send");
    // Drain before polling so EPOLLERR cannot masquerade as a reply.
    char dummy;
    events[count].tx = timestamp(fd, &dummy, 1, 1);
    return n;
}

ssize_t __wrap_recv(int fd, void *buf, size_t size, int flags) {
    if (fd != target) return __real_recv(fd, buf, size, flags);
    require(pending && !flags && size >= 71, "unexpected read");
    struct event *e = &events[count];
    e->rx = timestamp(fd, buf, size, 0);
    e->end = now();
    static const char reply[] = "$64\r\n" "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
                                "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" "\r\n";
    require(!memcmp(buf, reply, sizeof reply - 1), "GET value");
    require(e->start <= e->tx && e->tx <= e->rx && e->rx <= e->end, "clock order");
    pending = 0;
    count++;
    return 71;
}
