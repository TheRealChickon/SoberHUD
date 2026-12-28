#pragma once
#include <cstdint>
#include <algorithm>
#include <ctime>

namespace qg {
inline int64_t millis() {
    timespec ts{};
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<int64_t>(ts.tv_sec) * 1000 + ts.tv_nsec / 1000000;
}
struct RGB {
    int r = 0, g = 0, b = 0;
    int y() const { return (r + 2 * g + b) / 4; }
    int spread() const { return std::max({r, g, b}) - std::min({r, g, b}); }
};
struct Frame {
    enum class Type { BGRA, RGBA, RGB, BGR10, RGB10, Strips };
    const uint8_t* buf{};
    int w{}, h{}, stride{};
    Type type{Type::BGRA};
    bool invert{false};
    const uint8_t* indicators{};
    RGB at(int x, int y) const {
        if (unsigned(x) >= unsigned(w) || unsigned(y) >= unsigned(h))
            return {};
        if (invert)
            y = h - 1 - y;
        if (type == Type::Strips) {
            // A packed replay reserves the last 32 rows of the right-hand
            // strip for the fixed scoreboard heading. Old strips have none.
            if (stride == 980 * 3 && x >= 1160 && x < 1400 && y >= 496 && y < 528) {
                const auto p = buf + (128 + y - 496) * stride + (740 + x - 1160) * 3;
                return {p[0], p[1], p[2]};
            }
            if (indicators && x >= 1160 && x < 1400) {
                int row = -1;
                if (y >= 1168 && y < 1200)
                    row = y - 1168;
                if (y >= 546 && y < 594)
                    row = y - 546 + 32;
                if (y >= 234 && y < 266)
                    row = y - 234 + 80;
                if (y >= 908 && y < 924)
                    row = y - 908 + 112;
                if (row >= 0) {
                    const auto p = indicators + (row * 240 + x - 1160) * 3;
                    return {p[0], p[1], p[2]};
                }
            }
            // The test runner packs six unscaled game regions into a smaller frame.
            if (y >= 1260 && y < 1420 && x >= 1020 && x < 1180) {
                x -= 1020;
                y -= 1260;
            } else if (y >= 1260 && y < 1420 && x >= 1360 && x < 1560) {
                x -= 1200;
                y -= 1260;
            } else if (y >= 796 && y < 836 && x >= 1190 && x < 1370) {
                x -= 830;
                y -= 796;
            } else if (y >= 692 && y < 748 && x >= 1190 && x < 1370) {
                x -= 830;
                y -= 652;
            } else if (y >= 1092 && y < 1188 && x < 200) {
                x += 540;
                y -= 1092;
            } else if (y >= 1304 && y < 1368 && x >= 170 && x < 550) {
                x += 190;
                y -= 1208;
            } else
                return {};
        }
        auto p = buf + y * stride + x * ((type == Type::RGB || type == Type::Strips) ? 3 : 4);
        if (type == Type::BGRA)
            return {p[2], p[1], p[0]};
        if (type == Type::BGR10 || type == Type::RGB10) {
            uint32_t v;
            __builtin_memcpy(&v, p, 4);
            int a = (v >> 2) & 255, b = (v >> 12) & 255, c = (v >> 22) & 255;
            return type == Type::BGR10 ? RGB{c, b, a} : RGB{a, b, c};
        }
        return {p[0], p[1], p[2]};
    }
};
} // namespace qg
