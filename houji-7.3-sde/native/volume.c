// SPDX-License-Identifier: GPL-2.0-only
/* One boot choice on the dedicated volume-up gpio-keys device.
 * No output or persistent input service. */
#define _GNU_SOURCE
#include <errno.h>
#include <linux/input.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

static int64_t now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts))
        return -1;
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int wait_choice(int fd, bool held, int limit)
{
    struct pollfd p = {.fd = fd, .events = POLLIN};
    struct input_event event;
    bool down = false;
    int64_t start = now_ms();
    if (start < 0)
        return 1;
    for (;;) {
        int64_t now = now_ms();
        if (now < start || now - start >= limit)
            return 1;
        int n = poll(&p, 1, limit - (int)(now - start));
        if (n < 0 && errno == EINTR)
            continue;
        if (n != 1 || p.revents != POLLIN ||
            read(fd, &event, sizeof(event)) != (ssize_t)sizeof(event))
            return 1;
        if (event.type == EV_SYN && event.code == SYN_DROPPED)
            return 1;
        if (event.type != EV_KEY || event.code != KEY_VOLUMEUP)
            continue;
        if (held) {
            if (!event.value)
                held = false;
        } else if (event.value == 1) {
            down = true;
        } else if (!event.value && down) {
            return 0;
        }
    }
}

int main(void)
{
    char name[64] = {0};
    unsigned char bits[(KEY_CNT+7)/8] = {0};
    if (ioctl(STDIN_FILENO, EVIOCGNAME(sizeof(name)-1), name) < 0 ||
        strcmp(name, "gpio-keys") ||
        ioctl(STDIN_FILENO, EVIOCGKEY(sizeof(bits)), bits) <= KEY_VOLUMEUP/8)
        return 1;
    return wait_choice(STDIN_FILENO, bits[KEY_VOLUMEUP/8] & (1u << (KEY_VOLUMEUP%8)), 60000);
}
