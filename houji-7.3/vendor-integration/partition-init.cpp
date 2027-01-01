
// SPDX-License-Identifier: Apache-2.0
// Only appended to AOSP toolbox by toolbox-loader.py for a disposable virt guest.
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/statvfs.h>
#include <sys/wait.h>
#include <set>
#include <sstream>

namespace replay {
using std::string;
static int logfd = -1;
[[noreturn]] static void stop(int line) {
    dprintf(logfd < 0 ? 2 : logfd, "<3>PARTITION fail line=%d errno=%d\n", line, errno);
    reboot(RB_POWER_OFF);
    _exit(1);
}
#define ENSURE(x) do { if (!(x)) stop(__LINE__); } while (0)
static string read_file(const string& path) {
    string data;
    ENSURE(android::base::ReadFileToString(path, &data));
    return data;
}

static void finish(pid_t child, const string& name) {
    int status = 0;
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) {
        dprintf(logfd, "<3>PARTITION request failed %s status=%d\n", name.c_str(), status);
        stop(__LINE__);
    }
}

// Separate process per module. Only PID 1 in the test VM can start this code.
static void batch(string dir, bool board) {
    std::istringstream input(read_file(dir + "/modules.load"));
    std::vector<std::pair<pid_t, string>> jobs;
    string item;
    bool first = true;
    while (std::getline(input, item)) {
        ENSURE(item.ends_with(".ko") && !item.starts_with("/") && !item.starts_with("-") &&
               item.find("..") == string::npos && item.find_first_of(" \t\r") == string::npos);
        pid_t child = fork();
        ENSURE(child >= 0);
        if (child == 0) {
            int sink = open("/dev/null", O_WRONLY);
            if (sink < 0 || dup2(sink, 1) < 0 || dup2(sink, 2) < 0) _exit(126);
            char cmd[] = "modprobe", b[] = "-b", s[] = "-s", d[] = "-d", a[] = "-a";
            char* quiet[] = {cmd, b, s, d, dir.data(), a, item.data(), nullptr};
            char* normal[] = {cmd, b, d, dir.data(), a, item.data(), nullptr};
            _exit((first || !board) ? modprobe_main(7, quiet) : modprobe_main(6, normal));
        }
        if (first) finish(child, item);
        else jobs.emplace_back(child, item);
        first = false;
    }
    ENSURE(!first);
    for (auto& job : jobs) finish(job.first, job.second);
}

static void verify(const string& stage) {
    std::set<string> expected, actual;
    string name, row;
    std::istringstream wants(read_file("/expected-" + stage));
    while (wants >> name) ENSURE(expected.insert(name).second);
    std::istringstream live(read_file("/proc/modules"));
    while (std::getline(live, row)) {
        name = row.substr(0, row.find(' '));
        ENSURE(actual.insert(name).second);
        ENSURE(read_file("/sys/module/" + name + "/initstate") == "live\n");
    }
    for (auto& mod : expected)
        if (!actual.count(mod)) dprintf(logfd, "<3>PARTITION missing %s\n", mod.c_str());
    ENSURE(expected == actual);
    dprintf(logfd, "<5>PARTITION %s live=%zu\n", stage.c_str(), actual.size());
}

static void attach(const string& disk, std::set<string>& mounted) {
    string sys = "/sys/class/block/" + disk;
    string dev = "/dev/" + disk;
    for (int i = 0; access(dev.c_str(), F_OK) && i < 100; i++) usleep(50000);
    ENSURE(read_file(sys + "/ro") == "1\n");
    string label = read_file(sys + "/serial");
    if (label.ends_with('\n')) label.pop_back();
    ENSURE(label == "system_dlkm" || label == "vendor_dlkm");
    string path = "/" + label;
    ENSURE(mounted.insert(path).second);
    unsigned long flags = MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC;
    ENSURE(!mount(dev.c_str(), path.c_str(), "erofs", flags, nullptr));
    struct statvfs fs {};
    ENSURE(!statvfs(path.c_str(), &fs) && (fs.f_flag & flags) == flags);
}
} // namespace replay

int main() {
    using namespace replay;
    if (getpid() != 1) return 2;
    ENSURE(!mount("proc", "/proc", "proc", 0, nullptr));
    ENSURE(!mount("sysfs", "/sys", "sysfs", 0, nullptr));
    ENSURE(!mount("devtmpfs", "/dev", "devtmpfs", 0, nullptr));
    logfd = open("/dev/kmsg", O_WRONLY);
    utsname u {};
    ENSURE(logfd >= 0 && !uname(&u) && sysconf(_SC_PAGESIZE) == 4096);
    ENSURE(string(u.release).starts_with("7.3.6-android18-houji-"));
    ENSURE(read_file("/sys/firmware/devicetree/base/compatible") == string("linux,dummy-virt\0",17));
    ENSURE(read_file("/proc/modules").empty());
    long start = std::stol(read_file("/proc/sys/kernel/tainted"));
    batch(string("/lib/modules/") + u.release, false);
    verify("early");
    ENSURE(read_file("/sys/block/zram0/disksize") == "0\n");
    batch("/transport", false);
    std::set<string> mounted;
    attach("vda", mounted);
    attach("vdb", mounted);
    ENSURE(!symlink("/vendor_dlkm/lib/modules", "/vendor/lib/modules"));
    batch(string("/system_dlkm/lib/modules/") + u.release, false);
    verify("system");
    string path = read_file("/use-alias") == "yes" ? "/vendor/lib/modules" : "/vendor_dlkm/lib/modules";
    batch(path, true);
    verify("board");
    ENSURE(!access("/sys/bus/slimbus", F_OK));
    ENSURE(!access("/sys/bus/platform/drivers/bam-dma-engine", F_OK));
    ENSURE(!access("/sys/bus/platform/drivers/qcom,slim-ngd", F_OK));
    ENSURE(!access("/sys/bus/platform/drivers/qcom,slim-ngd-ctrl", F_OK));
    ENSURE(access("/dev/btfmslim", F_OK) == -1 && errno == ENOENT);
    ENSURE(!access("/sys/bus/rpmsg/drivers/qcom,fastrpc", F_OK));
    ENSURE(!access("/sys/bus/rpmsg/drivers/houji-gpr", F_OK));
    ENSURE(!access("/sys/bus/i2c/drivers/houji-cs35l41", F_OK));
    ENSURE(!access("/sys/bus/platform/drivers/msm-ext-disp", F_OK));
    ENSURE(read_file("/sys/kernel/snd_card/card_state") == "0");
    ENSURE(access("/dev/xiaomi-touch", F_OK) == -1 && errno == ENOENT);
    ENSURE((std::stol(read_file("/proc/sys/kernel/tainted")) & ~(1L << 12)) == (start & ~(1L << 12)));
    dprintf(logfd, "<5>PARTITION PASS\n");
    reboot(RB_POWER_OFF);
    return 1;
}
