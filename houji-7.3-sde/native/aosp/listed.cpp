// SPDX-License-Identifier: Apache-2.0
// Solely a QEMU test client for Android 17 libmodprobe, never in a phone image.
#include <modprobe/modprobe.h>
#include <sys/utsname.h>

int main(int argc, char** argv) {
    struct utsname uts;
    std::string board;
    const bool drivers = (argc == 2 || argc == 3) && !strcmp(argv[1], "--drivers");
    const bool haptics = argc == 2 && !strcmp(argv[1], "--haptics");
    const bool system_modules = (argc == 2 || argc == 3) && !strcmp(argv[1], "--system");
    if ((argc != 1 && !drivers && !haptics && !system_modules) || getpid() == 1 || uname(&uts) ||
        strncmp(uts.release, "7.3.6-android18-houji-", strlen("7.3.6-android18-houji-")) ||
        !android::base::ReadFileToString("/sys/firmware/devicetree/base/compatible", &board) ||
        board != std::string("linux,dummy-virt\0",17)) return 2;
    std::string path = argc == 1 ? std::string("/lib/modules/") + uts.release : "/vendor/lib/modules";
    if (system_modules) path = std::string("/system_dlkm/lib/modules/") + uts.release;
    if (access((path+"/modules.options").c_str(), F_OK) == 0 || errno != ENOENT) return 2;
    Modprobe m(std::vector<std::string>{path}, "modules.load");
    if (argc == 3) {
        // Independent invocations may find that a dependency was inserted
        // concurrently. EEXIST is success with zero new modules in that case.
        std::string list;
        const std::string name = argv[2];
        if (name.empty() || name.find_first_of("\r\n") != std::string::npos ||
            !android::base::ReadFileToString(path + "/modules.load", &list) ||
            ("\n" + list).find("\n" + name + "\n") == std::string::npos) return 2;
        const bool ok = m.LoadWithAliases(name, true);
        std::cout << m.GetModuleCount() << std::endl;
        return ok ? 0 : 1;
    }
    bool ok = haptics ? m.LoadWithAliases("of:NhapticsT(null)Cqcom,hv-haptics", true)
                      : m.LoadListedModules(true);
    int count = m.GetModuleCount();
    std::cout << "\nAOSP17 " << (haptics ? "alias=" : "listed=") << ok
              << " inserted=" << count << std::endl;
    return ok && (argc == 1 ? count == 2 : count > 0) ? 0 : 1;
}
