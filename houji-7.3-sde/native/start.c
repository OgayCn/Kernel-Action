// SPDX-License-Identifier: GPL-2.0-only
/* Temporary PID 1 for a development vendor ramdisk. No adb, no daemon.
 * Only a clean exit from the one preparation child permits exec of /init.
 * The original /init and /first_stage_ramdisk are owned by Android.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static void record(const char *tag)
{
    static const char *const nodes[] = {"/dev/kmsg", "/dev/pmsg0", "/dev/console"};
    for (unsigned i = 0; i < sizeof(nodes)/sizeof(nodes[0]); ++i) {
        int fd = open(nodes[i], O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY);
        if (fd >= 0) {
            dprintf(fd, "%sHOUJI-NATIVE: %s\n", i ? "" : "<5>", tag);
            close(fd);
        }
    }
}

static _Noreturn void hold(const char *why)
{
    record(why);
    /* Returning from PID 1 would cause a panic. Do not reboot into another
     * unattended attempt, or keep mounting things after an error. */
    for (;;) {
        while (waitpid(-1, NULL, WNOHANG) > 0) {}
        sleep(2);
    }
}

static int mount_dir(const char *fs, const char *path, unsigned long flags)
{
    struct stat st;
    if (mkdir(path, 0755) && errno != EEXIST)
        return -1;
    if (lstat(path, &st) || !S_ISDIR(st.st_mode))
        return -1;
    return mount(fs, path, fs, flags | MS_NOSUID | MS_NOEXEC, NULL);
}

static int prepare(void)
{
    pid_t pid = fork();
    if (pid < 0)
        return -1;
    if (!pid) {
        if (setpgid(0, 0))
            _exit(126);
        execl("/houji/bin/busybox", "busybox", "sh", "/houji/prepare.sh", (char *)NULL);
        _exit(127);
    }

    for (int i = 0; i < 3600; i++) {
        int status;
        pid_t w = waitpid(pid, &status, WNOHANG);
        if (w == pid) {
            if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
                kill(-pid, SIGKILL);
                return -1;
            }
            /* A preparation process must not persist into the Android
             * namespace, including grandchildren left after a timeout. */
            /* BusyBox timeout can leave its monitor asleep for up to
             * one tick after the guarded command has finished. */
            for (int tick = 0; tick < 30; ++tick) {
                do {
                    w = waitpid(-1, &status, WNOHANG);
                } while (w > 0 || (w < 0 && errno == EINTR));
                if (w < 0)
                    return errno == ECHILD ? 0 : -1;
                usleep(100000);
            }
            kill(-pid, SIGKILL);
            return -1;
        }
        if (w < 0 && errno != EINTR) {
            kill(-pid, SIGKILL);
            return -1;
        }
        usleep(100000);
    }
    kill(-pid, SIGKILL);
    kill(pid, SIGKILL);
    return -1;
}

int main(void)
{
    if (getpid() != 1)
        return 1;
    umask(022);
    if (mount_dir("devtmpfs", "/dev", 0) ||
        mount_dir("proc", "/proc", MS_NODEV) ||
        mount_dir("sysfs", "/sys", MS_NODEV) ||
        mount_dir("pstore", "/sys/fs/pstore", MS_NODEV | MS_RDONLY))
        hold("mount-failed");
    record("preparing");
    if (prepare())
        hold("stopped");
    record("handoff");
    for (int i = 0; i <= 2; i++)
        close(i);
    if (chdir("/") || umount("/sys/fs/pstore") || umount("/sys") ||
        umount("/proc") || umount("/dev"))
        hold("cleanup-failed");
    execl("/init", "/init", (char *)NULL);
    /* Keep the failure observable even though devtmpfs was just removed. */
    (void)mount_dir("devtmpfs", "/dev", 0);
    hold("exec-failed");
}
