#pragma once
#include "relative-pointer-server.h"
#include <wayland-server-core.h>
#include <wayland-server-protocol.h>
#include <chrono>
#include <cstring>

namespace sober_motion {
// Bound to one checked Wayland client. Only use when exactly one wl_pointer
// and one relative pointer exist and this surface requests locked mode.
struct Relative {
    wl_resource* handle = nullptr;
    unsigned count = 0;
    void collect(wl_resource* res) {
        if (!strcmp(wl_resource_get_class(res), "zwp_relative_pointer_v1")) {
            ++count;
            handle = res;
        }
    }
    bool pulse(wl_resource* pointer) const {
        if (count != 1 || !handle || !pointer || wl_resource_get_version(pointer) < WL_POINTER_FRAME_SINCE_VERSION)
            return false;
        using namespace std::chrono;
        const uint64_t stamp = duration_cast<microseconds>(steady_clock::now().time_since_epoch()).count();
        // One batch, no timer or held state. The horizontal deltas cancel
        // exactly in both streams, including for raw-input clients.
        constexpr auto dx = 256; // one pixel in Wayland 24.8 format
        zwp_relative_pointer_v1_send_relative_motion(handle, stamp >> 32, uint32_t(stamp), dx, 0, dx, 0);
        wl_pointer_send_frame(pointer);
        zwp_relative_pointer_v1_send_relative_motion(handle, stamp >> 32, uint32_t(stamp), -dx, 0, -dx, 0);
        wl_pointer_send_frame(pointer);
        return true;
    }
};
} // namespace sober_motion
