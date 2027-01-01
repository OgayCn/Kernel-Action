// SPDX-License-Identifier: Apache-2.0
// Solely a QEMU test client for Android 17 libmodprobe, never in a phone image.
#include <modprobe/modprobe.h>
#include <sys/utsname.h>

int main(int argc, char**) {
    struct utsname uts;
    std::string board;
    if (argc != 1 || getpid() == 1 || uname(&uts) ||
        strncmp(uts.release, "7.3.6-android18-houji-", strlen("7.3.6-android18-houji-")) ||
        !android::base::ReadFileToString("/sys/firmware/devicetree/base/compatible", &board) ||
        board != std::string("linux,dummy-virt\0",17)) return 2;
    std::string path = std::string("/lib/modules/") + uts.release;
    if (access((path+"/modules.options").c_str(), F_OK) == 0 || errno != ENOENT) return 2;
    Modprobe m(std::vector<std::string>{path}, "modules.load");
    bool ok = m.LoadListedModules(true);
    int count = m.GetModuleCount();
    std::cout << "\nAOSP17 listed=" << ok << " inserted=" << count << std::endl;
    return ok && count == 2 ? 0 : 1;
}
