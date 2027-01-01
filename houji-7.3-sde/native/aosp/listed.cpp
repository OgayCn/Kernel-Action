// SPDX-License-Identifier: Apache-2.0
// Solely a QEMU test client for Android 17 libmodprobe, never in a phone image.
#include <modprobe/modprobe.h>
#include <sys/utsname.h>

int main(int argc, char** argv) {
    struct utsname uts;
    std::string board;
    const bool drivers = argc == 2 && !strcmp(argv[1], "--drivers");
    const bool haptics = argc == 2 && !strcmp(argv[1], "--haptics");
    if ((argc != 1 && !drivers && !haptics) || getpid() == 1 || uname(&uts) ||
        strncmp(uts.release, "7.3.6-android18-houji-", strlen("7.3.6-android18-houji-")) ||
        !android::base::ReadFileToString("/sys/firmware/devicetree/base/compatible", &board) ||
        board != std::string("linux,dummy-virt\0",17)) return 2;
    std::string path = argc == 1 ? std::string("/lib/modules/") + uts.release : "/vendor/lib/modules";
    if (access((path+"/modules.options").c_str(), F_OK) == 0 || errno != ENOENT) return 2;
    Modprobe m(std::vector<std::string>{path}, "modules.load");
    bool ok = haptics ? m.LoadWithAliases("of:NhapticsT(null)Cqcom,hv-haptics", true)
                      : m.LoadListedModules(true);
    int count = m.GetModuleCount();
    std::cout << "\nAOSP17 " << (haptics ? "alias=" : "listed=") << ok
              << " inserted=" << count << std::endl;
    return ok && (argc == 1 ? count == 2 : count > 0) ? 0 : 1;
}
