#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <optional>

namespace afk {
// Milliseconds on CLOCK_MONOTONIC. Late ticks never cause catch-up bursts.
constexpr int64_t quietMs = 60000;
constexpr int64_t periodMs = 180000;
constexpr int64_t retryMs = 2000;
struct Schedule {
    int64_t quietUntil = 0, next = 0;
    unsigned failures = 0;
    void activity(int64_t now) { quietUntil = now + quietMs; }
    void focus(int64_t now) { quietUntil = std::max(quietUntil, now + 500); }
    void sent(int64_t now) {
        failures = 0;
        next = now + periodMs;
    }
    void interrupted(int64_t now) {
        next = now + std::min<int64_t>(retryMs << failures, 30000);
        failures = std::min(4u, failures + 1);
    }
    int64_t remaining(int64_t now) const { return std::max<int64_t>(0, std::max(quietUntil, next) - now); }
};

struct Path {
    int32_t x, y, out;
};
// Coordinates are Wayland 24.8 fixed point. Stay inside the surface even
// at a fractional right edge. Motion is absolute, never a camera delta.
inline std::optional<Path> makePath(double w, double h, double x, double y) {
    if (!(w >= 16 && h >= 16 && w <= 65536 && h <= 65536 && x >= 0 && x < w && y >= 0 && y < h))
        return {};
    auto fixed = [](double n) { return static_cast<int32_t>(std::round(n * 256)); };
    Path p{fixed(x), fixed(y), 0};
    p.out = p.x + (x < w * .5 ? 4 : -4) * 256;
    if (p.x >= fixed(w) || p.y >= fixed(h) || p.out < 0 || p.out >= fixed(w))
        return {};
    return p;
}
} // namespace afk
