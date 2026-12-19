// Experimental single-owner TCP transport. All command processing stays in Rattle.
#include <arpa/inet.h>
#include <errno.h>
#include <liburing.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

struct engine;
extern int run_epoll(uint16_t port);
extern struct engine *new_store(void);
extern uint32_t next_timeout(struct engine *);
extern bool new_client(struct engine *, size_t, int);
extern void drop_client(struct engine *, size_t);
// A Rattle slice crosses this boundary as an address followed by a length.
extern size_t process_input(struct engine *, size_t, const uint8_t *, size_t, const uint8_t **);

enum { SLOTS = 512, BATCH = 128, ACCEPT = SLOTS, RECV = 2 * SLOTS, CANCEL = 3 * SLOTS };
enum { BUFFERS = 4, CAPACITY = 65536 / BUFFERS };
struct peer {
    int fd;
    bool polling;
    uint8_t input[65536];
    const uint8_t *output;
    size_t left;
};

// Optional diagnostics for exercising rare receive termination paths.
static bool trace;

static void record(const char *event) {
    if (trace) {
        puts(event);
        fflush(stdout);
    }
}

static void fail(const char *what, int error) {
    fprintf(stderr, "%s: %s\n", what, strerror(error));
    exit(EXIT_FAILURE);
}

static struct io_uring_sqe *request(struct io_uring *ring, unsigned id) {
    struct io_uring_sqe *sqe = io_uring_get_sqe(ring);
    if (!sqe) fail("submission queue full", ENOSPC);
    io_uring_sqe_set_data64(sqe, id);
    return sqe;
}

// Single-shot sockets alternate recv and send. Multishot sockets only
// use this helper for the send side, including retries on POLLOUT.
static void schedule(struct io_uring *ring, unsigned id, struct peer *p) {
    struct io_uring_sqe *sqe = request(ring, id);
    if (p->polling) {
        io_uring_prep_poll_add(sqe, p->fd, p->left ? POLLOUT : POLLIN);
    } else if (p->left) {
        size_t n = p->left > INT32_MAX ? INT32_MAX : p->left;
        io_uring_prep_send(sqe, p->fd, p->output, n, MSG_NOSIGNAL);
    } else {
        io_uring_prep_recv(sqe, p->fd, p->input, sizeof(p->input), 0);
    }
}

static bool advance(struct engine *db, unsigned id, struct peer *p, int result) {
    if (result == -EINTR) return true;
    if (result == -EAGAIN) {
        p->polling = true;
        return true;
    }
    if (result <= 0) return false;
    if (p->polling) {
        p->polling = false;
        return true;
    }
    size_t n = (size_t)result;
    if (p->left) {
        if (n > p->left) fail("oversized send completion", EIO);
        p->output += n;
        p->left -= n;
        if (p->left) return true;
        n = 0;  // Resume any buffered pipeline tail before another recv.
    }
    if (n > sizeof(p->input)) fail("oversized receive completion", EIO);
    p->left = process_input(db, id, p->input, n, &p->output);
    return p->left != SIZE_MAX;
}

// Each slot has a separate provided-buffer group. Slow readers can
// consume only their own buffers. The ring stays registered across reuse.
struct receiver {
    struct io_uring_buf_ring *buffers;
    struct { unsigned id, length; } pending[BUFFERS];
    unsigned head, count;
    bool active, eof, stopping, cancelling;
};

static uint8_t *buffer(struct peer *p, unsigned bid) {
    return p->input + bid * CAPACITY;
}

static void recycle(struct receiver *rx, struct peer *p, unsigned bid) {
    io_uring_buf_ring_add(rx->buffers, buffer(p, bid), CAPACITY, bid, BUFFERS - 1, 0);
    io_uring_buf_ring_advance(rx->buffers, 1);
}

static void arm(struct io_uring *ring, unsigned id, struct receiver *rx, int fd) {
    struct io_uring_sqe *sqe = request(ring, RECV + id);
    io_uring_prep_recv_multishot(sqe, fd, NULL, 0, 0);
    sqe->flags |= IOSQE_BUFFER_SELECT;
    sqe->buf_group = id;
    rx->active = true;
}

static void start_receiver(struct io_uring *ring, unsigned id, struct receiver *rx, struct peer *p) {
    if (!rx->buffers) {
        int err;
        rx->buffers = io_uring_setup_buf_ring(ring, BUFFERS, id, 0, &err);
        if (!rx->buffers) fail("io_uring_setup_buf_ring", -err);
        for (unsigned i = 0; i < BUFFERS; ++i) recycle(rx, p, i);
    }
    rx->stopping = rx->eof = false;
    arm(ring, id, rx, p->fd);
}

static void received(struct receiver *rx, struct peer *p, const struct io_uring_cqe *cqe) {
    int result = cqe->res;
    rx->active = (cqe->flags & IORING_CQE_F_MORE) != 0;
    if (cqe->flags & IORING_CQE_F_BUFFER) {
        unsigned bid = cqe->flags >> IORING_CQE_BUFFER_SHIFT;
        if (bid >= BUFFERS || result > CAPACITY) fail("invalid selected buffer", EIO);
        if (result > 0 && !rx->stopping) {
            if (rx->count == BUFFERS) fail("duplicate buffer completion", EIO);
            unsigned tail = (rx->head + rx->count++) % BUFFERS;
            rx->pending[tail].id = bid;
            rx->pending[tail].length = result;
        } else {
            recycle(rx, p, bid);
        }
    } else if (result > 0) {
        fail("multishot receive without a buffer", EIO);
    }
    if (result == -EINVAL || result == -EOPNOTSUPP) fail("multishot recv", -result);
    // ENOBUFS ends a shot. Resume only after consuming queued data.
    if (result == -ENOBUFS) record("recv ENOBUFS");
    if (result <= 0 && result != -ENOBUFS && result != -EINTR && result != -EAGAIN)
        rx->eof = true;
}

static bool complete(struct io_uring *ring, struct engine *db, unsigned id, struct peer *p,
                     struct receiver *rx, const struct io_uring_cqe *cqe) {
    uint64_t tag = io_uring_cqe_get_data64(cqe);
    if (tag == RECV + id) {
        received(rx, p, cqe);
    } else if (tag == CANCEL + id) {
        if (cqe->res < 0 && cqe->res != -ENOENT && cqe->res != -EALREADY)
            fail("cancel recv", -cqe->res);
        record("cancel completed");
        rx->cancelling = false;
    } else if (!advance(db, id, p, cqe->res)) {
        // The write failed or the final protocol error has drained. Wait
        // for BOTH the cancel acknowledgement and the terminal receive.
        rx->stopping = true;
        if (rx->active) {
            io_uring_prep_cancel64(request(ring, CANCEL + id), RECV + id, 0);
            rx->cancelling = true;
        }
    } else if (p->left) {
        schedule(ring, id, p);
    }

    // While a send is pending its Rattle vector must stay unchanged.
    // EOF (including a half-close) still allows queued replies to drain.
    if (!rx->stopping && p->left) return true;
    while (rx->count) {
        unsigned bid = rx->pending[rx->head].id;
        unsigned length = rx->pending[rx->head].length;
        rx->head = (rx->head + 1) % BUFFERS;
        --rx->count;
        if (!rx->stopping)
            p->left = process_input(db, id, buffer(p, bid), length, &p->output);
        recycle(rx, p, bid);
        if (!rx->stopping && p->left) {
            schedule(ring, id, p);
            return true;
        }
    }
    if (rx->stopping || rx->eof) return rx->active || rx->cancelling;
    if (!rx->active) arm(ring, id, rx, p->fd);
    return true;
}

static void submit(struct io_uring *ring, uint32_t ms) {
    int result;
    if (ms == UINT32_MAX) {
        result = io_uring_submit_and_wait(ring, 1);
    } else if (ms == 0) {
        // A backlog of expired keys must not starve socket completions.
        result = io_uring_submit_and_get_events(ring);
    } else {
        struct io_uring_cqe *first;
        struct __kernel_timespec ts = { .tv_sec = ms / 1000, .tv_nsec = (ms % 1000) * 1000000LL };
        result = io_uring_submit_and_wait_timeout(ring, &first, 1, &ts, NULL);
    }
    if (result < 0 && result != -ETIME && result != -EINTR)
        fail("io_uring_submit_and_wait", -result);
}

static void serve(uint16_t port, bool multishot) {
    struct io_uring ring;
    // The multishot CQ has room for four buffers, terminal recv,
    // send and cancellation per slot, plus the listener.
    int rc = io_uring_queue_init(multishot ? 2048 : 1024, &ring, IORING_SETUP_SINGLE_ISSUER | IORING_SETUP_DEFER_TASKRUN);
    if (rc < 0) fail("io_uring_queue_init", -rc);
    struct peer *peers = calloc(SLOTS, sizeof(*peers));
    if (!peers) fail("allocate receive buffers", ENOMEM);
    struct receiver *receivers = multishot ? calloc(SLOTS, sizeof(*receivers)) : NULL;
    if (multishot && !receivers) fail("allocate receiver state", ENOMEM);
    struct engine *db = new_store();
    int listener = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (listener < 0) fail("socket", errno);
    struct sockaddr_in addr = { .sin_family = AF_INET, .sin_port = htons(port),
                                .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    if (bind(listener, (struct sockaddr *)&addr, sizeof(addr)) < 0 || listen(listener, SLOTS) < 0)
        fail("listen", errno);
    unsigned available[SLOTS], count = SLOTS;
    for (unsigned i = 0; i < SLOTS; ++i) available[i] = i;
    bool accepting = false;
    printf("RattleKV io_uring%s listening on 127.0.0.1:%u\n", multishot ? " multishot" : "", port);
    for (;;) {
        if (!accepting && count) {
            io_uring_prep_accept(request(&ring, ACCEPT), listener, NULL, NULL, SOCK_CLOEXEC);
            accepting = true;
        }
        submit(&ring, next_timeout(db));
        struct io_uring_cqe *events[BATCH];
        unsigned n = io_uring_peek_batch_cqe(&ring, events, BATCH);
        for (unsigned i = 0; i < n; ++i) {
            uint64_t id = io_uring_cqe_get_data64(events[i]);
            int result = events[i]->res;
            if (id == ACCEPT) {
                accepting = false;
                if (result == -EINTR || result == -ECONNABORTED || result == -EAGAIN) continue;
                if (result < 0) fail("accept", -result);
                id = available[--count];
                if (!new_client(db, id, result)) {
                    available[count++] = id;
                    continue;
                }
                peers[id].fd = result;
                peers[id].polling = false;
                peers[id].left = 0;
                if (multishot) start_receiver(&ring, id, &receivers[id], &peers[id]);
                else schedule(&ring, id, &peers[id]);
                continue;
            }
            if (multishot) {
                if ((id >= SLOTS && id < RECV) || id >= CANCEL + SLOTS)
                    fail("invalid multishot token", EIO);
                id %= SLOTS;
                if (complete(&ring, db, id, &peers[id], &receivers[id], events[i])) continue;
            } else {
                if (id >= SLOTS) fail("invalid completion token", EIO);
                if (advance(db, id, &peers[id], result)) {
                    schedule(&ring, id, &peers[id]);
                    continue;
                }
            }
            drop_client(db, id);
            available[count++] = id;
        }
        io_uring_cq_advance(&ring, n);
    }
}

int main(int argc, char **argv) {
    char *end;
    if (argc < 2 || argc > 3) return 2;
    long port = strtol(argv[1], &end, 10);
    if (*end || port < 1 || port > 65535) return 2;
    if (argc == 3 && !strcmp(argv[2], "--epoll")) return run_epoll((uint16_t)port);
    if (argc == 3 && strcmp(argv[2], "--multishot")) return 2;
    trace = getenv("RATTLEKV_URING_TRACE") != NULL;
    serve((uint16_t)port, argc == 3);
}
