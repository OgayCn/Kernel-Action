// SPDX-License-Identifier: GPL-2.0-only
/* Synthetic bytes only in the diskless guest. Not a production input
 * reader. No evdev ioctls or actual events are needed for this fixture. */
#define main real_choice
#include "volume.c"
#undef main
#include <sys/stat.h>

int main(int argc, char **argv)
{
    struct stat st;
    if (argc != 2 || fstat(STDIN_FILENO, &st) || !S_ISREG(st.st_mode))
        return 1;
    if (!strcmp(argv[1], "idle")) {
        int pair[2];
        if (pipe(pair))
            return 2;
        int64_t before = now_ms();
        int rc = wait_choice(pair[0], false, 120);
        if (rc != 1 || now_ms()-before < 100)
            return 2;
        return 1;
    }
    return wait_choice(STDIN_FILENO, !strcmp(argv[1], "held"), 1000);
}
