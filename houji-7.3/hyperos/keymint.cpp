// SPDX-License-Identifier: GPL-2.0-only
/*
 * Temporary software KeyMint for bring-up.
 *
 * HyperOS needs a TRUSTED_ENVIRONMENT KeyMint before keystore2 registers, and
 * 7.3 has no path to the real one. This registers the software implementation
 * the phone already ships in libkeymint_fake_latest.so. It has no access to
 * the TEE or the secure element; its keys only protect the RAM-backed /data
 * and mean nothing after a reboot. NOT secure, never for daily use.
 */
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

#include <memory>
#include <mutex>
#include <string>
#include <vector>

// SharedRefBase::init() is private and only reachable through make<T>(),
// which needs the platform's class definitions.
#define private public
#include <android/binder_interface_utils.h>
#undef private

using Ref = std::shared_ptr<ndk::ICInterface>;

#define SEC "_ZN4aidl7android8hardware8security"
#define DEV_REF "ERKNSt3__110shared_ptrINS2_7keymint20AndroidKeyMintDeviceEEE"
static const char kCreate[] = SEC "7keymint19CreateKeyMintDeviceENS3_13SecurityLevelE";
static const char kClock[] = SEC "11secureclock18AndroidSecureClockC1" DEV_REF;
static const char kSecret[] = SEC "12sharedsecret19AndroidSharedSecretC1" DEV_REF;

static void* sym(void* lib, const char* name) {
    void* p = dlsym(lib, name);
    if (!p) {
        printf("HOUJI-KEYMINT: missing %s\n", name);
        exit(1);
    }
    return p;
}

// Both classes are 0x58 bytes: BnCInterface plus one reference to the device.
static Ref construct(void* ctor, const Ref& device) {
    void* mem = calloc(1, 256);
    if (!mem) exit(1);
    reinterpret_cast<void (*)(void*, const Ref&)>(ctor)(mem, device);
    Ref ref(static_cast<ndk::ICInterface*>(mem), [](ndk::ICInterface*) {});
    ref->init(ref);
    return ref;
}

int main() {
    setvbuf(stdout, nullptr, _IOLBF, 0);
    void* km = dlopen("libkeymint_fake_latest.so", RTLD_NOW);
    void* ndk = km ? dlopen("libbinder_ndk.so", RTLD_NOW) : nullptr;
    if (!ndk) {
        printf("HOUJI-KEYMINT: %s\n", dlerror());
        return 1;
    }
    auto add = reinterpret_cast<int32_t (*)(AIBinder*, const char*)>(sym(ndk, "AServiceManager_addService"));
    auto start = reinterpret_cast<void (*)()>(sym(ndk, "ABinderProcess_startThreadPool"));
    auto join = reinterpret_cast<void (*)()>(sym(ndk, "ABinderProcess_joinThreadPool"));

    start();
    // 1 is SecurityLevel::TRUSTED_ENVIRONMENT.
    Ref device = reinterpret_cast<Ref (*)(int32_t)>(sym(km, kCreate))(1);
    if (!device) return 1;
    Ref clock = construct(sym(km, kClock), device);
    Ref secret = construct(sym(km, kSecret), device);

    const struct { Ref& ref; const char* name; } services[] = {
        {device, "android.hardware.security.keymint.IKeyMintDevice/default"},
        {clock, "android.hardware.security.secureclock.ISecureClock/default"},
        {secret, "android.hardware.security.sharedsecret.ISharedSecret/default"},
    };
    for (auto& s : services) {
        int32_t err = add(s.ref->asBinder().get(), s.name);
        printf("HOUJI-KEYMINT: %s: %d\n", s.name, err);
        if (err) return 1;
    }
    close(open("/dev/houji-keymint.ready", O_CREAT | O_WRONLY | O_CLOEXEC, 0644));
    join();
    return 1;
}
