// SPDX-License-Identifier: Apache-2.0
// Narrow C++ portability layer for libmodprobe unit tests on a Linux guest.
// No module-loading policy here. The parser, dependency walk, file opens
// and finit_module call all come from the pinned AOSP implementation.
#pragma once
#include <algorithm>
#include <cerrno>
#include <cstring>
#include <cstdlib>
#include <fcntl.h>
#include <functional>
#include <iostream>
#include <sstream>
#include <string>
#include <sys/syscall.h>
#include <unistd.h>
#include <vector>
#ifndef TEMP_FAILURE_RETRY
#define TEMP_FAILURE_RETRY(expr) ([&]() { int result; do { result = (expr); } while (result < 0 && errno == EINTR); return result; }())
#endif

#define GUARDED_BY(...)
#define EXCLUDES(...)
#define REQUIRES(...)
#define LOG(x) std::cerr << "\n"
#define PLOG(x) std::cerr << "\n" << strerror(errno) << " "
#define CHECK(x) if (!(x)) std::abort(); else std::cerr

namespace android::base {
class unique_fd {
    int fd_;
public:
    explicit unique_fd(int fd) : fd_(fd) {}
    unique_fd(const unique_fd&) = delete;
    unique_fd& operator=(const unique_fd&) = delete;
    ~unique_fd() { if (fd_ >= 0) close(fd_); }
    int get() const { return fd_; }
    operator int() const { return fd_; }
};
struct Error { int number; int code() const {return number;} };
inline Error ErrnoError() { return {errno}; }
template<typename T> class Result;
template<> class Result<void> {
    Error error_;
public:
    Result() : error_{0} {}
    Result(Error e) : error_(e) {}
    bool ok() const { return error_.code() == 0; }
    Error error() const { return error_; }
};
inline bool ReadFileToString(const std::string& path, std::string* out, bool follow=false) {
    unique_fd fd(open(path.c_str(), O_RDONLY|O_CLOEXEC|(follow ? 0 : O_NOFOLLOW)));
    if (fd.get() < 0) return false;
    out->clear();
    char data[4096];
    while (true) {
        ssize_t n = read(fd.get(), data, sizeof(data));
        if (n == -1 && errno == EINTR) continue;
        if (n <= 0) return n == 0;
        out->append(data, static_cast<size_t>(n));
    }
}
inline std::string Basename(const std::string& s) { return s.substr(s.rfind('/')+1); }
inline bool EndsWith(const std::string& s, const std::string& suffix) {
    return s.size() >= suffix.size() && !s.compare(s.size()-suffix.size(), suffix.size(), suffix);
}
inline std::vector<std::string> Split(const std::string& s, const std::string& separators) {
    std::vector<std::string> result;
    size_t pos = 0;
    for (;;) {
        size_t end = s.find_first_of(separators, pos);
        result.emplace_back(s.substr(pos, end-pos));
        if (end == std::string::npos) return result;
        pos = end+1;
    }
}
template<typename C, typename D> std::string Join(const C& items, const D& delim) {
    std::ostringstream out;
    for (auto it=items.begin(); it!=items.end(); ++it) {
        if (it != items.begin()) out << delim;
        out << *it;
    }
    return out.str();
}
}  // namespace android::base

// External option handlers have no place in these fixed synthetic fixtures.
struct NoHandler {
    bool ok() const { std::abort(); }
    int error() const { std::abort(); }
    std::string operator*() const { std::abort(); }
};
template<typename... T> NoHandler RunExternalHandler(const T&...) { std::abort(); }
