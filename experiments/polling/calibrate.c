// CPU time for a completely empty polling window on Linux x86-64.
// Run pinned to a single core. No server or client is involved.
#define _GNU_SOURCE
#include <errno.h>
#include <immintrin.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/epoll.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

enum { WINDOWS = 2000, ROUNDS = 30 };

static long now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t)) {
        perror("clock_gettime");
        exit(1);
    }
    return t.tv_sec * 1000000000L + t.tv_nsec;
}

static long measure(int fd, int checks, int spaced) {
    struct epoll_event events[128];
    long start = now();
    for (int i = 0; i < WINDOWS; i++) {
        int remaining = checks;
        while (remaining) {
            long n = syscall(SYS_epoll_wait, fd, events, 128, 0);
            if (n < 0 && errno == EINTR) continue;
            if (n != 0) {
                perror("epoll_wait");
                exit(1);
            }
            remaining--;
            if (spaced && remaining) {
                _mm_pause();
                _mm_pause();
                _mm_pause();
                _mm_pause();
            }
        }
    }
    return now() - start;
}

int main(void) {
    int fd = epoll_create1(EPOLL_CLOEXEC);
    if (fd < 0) {
        perror("epoll_create1");
        return 1;
    }
    // Rotate the three positions after three warmup rounds.
    puts("round,windows,burst_ns,short_ns,gap_ns");
    for (int r = 0; r < ROUNDS + 3; r++) {
        long times[3];
        for (int i = 0; i < 3; i++) {
            int mode = (r + i) % 3;
            times[mode] = measure(fd, mode == 0 ? 96 : 48, mode == 2);
        }
        if (r >= 3) printf("%d,%d,%ld,%ld,%ld\n", r - 2, WINDOWS, times[0], times[1], times[2]);
    }
    close(fd);
    return 0;
}
