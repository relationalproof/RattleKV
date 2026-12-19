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

enum { SLOTS = 512, BATCH = 128, ACCEPT = SLOTS };
struct peer {
    int fd;
    bool polling;
    uint8_t input[65536];
    const uint8_t *output;
    size_t left;
};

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

// At most one operation is outstanding per slot. The kernel has finished
// with both buffers before we reuse a slot or release the Rattle client.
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

static void serve(uint16_t port) {
    struct io_uring ring;
    int rc = io_uring_queue_init(1024, &ring, IORING_SETUP_SINGLE_ISSUER | IORING_SETUP_DEFER_TASKRUN);
    if (rc < 0) fail("io_uring_queue_init", -rc);
    struct peer *peers = calloc(SLOTS, sizeof(*peers));
    if (!peers) fail("allocate receive buffers", ENOMEM);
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
    printf("RattleKV io_uring listening on 127.0.0.1:%u\n", port);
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
            } else {
                if (id >= SLOTS) fail("invalid completion token", EIO);
                if (!advance(db, id, &peers[id], result)) {
                    drop_client(db, id);
                    available[count++] = id;
                    continue;
                }
            }
            schedule(&ring, id, &peers[id]);
        }
        io_uring_cq_advance(&ring, n);
    }
}

int main(int argc, char **argv) {
    char *end;
    if (argc < 2 || argc > 3) return 2;
    long port = strtol(argv[1], &end, 10);
    if (*end || port < 1 || port > 65535) return 2;
    if (argc == 3) {
        if (strcmp(argv[2], "--epoll")) return 2;
        return run_epoll((uint16_t)port);
    }
    serve((uint16_t)port);
}
