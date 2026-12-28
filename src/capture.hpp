#pragma once
#include "frame.hpp"
#include <wayland-client.h>
#include "export.h"
namespace qg {
class Capture {
    using Handle = hyprland_toplevel_export_manager_v1;
    using Shot = hyprland_toplevel_export_frame_v1;
    wl_display* dpy{};
    Handle* manager{};
    wl_shm* shm{};
    wl_buffer* buffer{};
    uint8_t* data{};
    size_t size{};
    uint32_t handle{}, format{}, w{}, h{}, stride{}, flags{};
    bool done{}, error{}, available{};
    Frame::Type type{};
    void release();
    bool initBuffer(uint32_t fmt, uint32_t width, uint32_t height, uint32_t row);
    bool dispatchUntil(int64_t deadline, int watchdog);

  public:
    const char* cause = "ok";
    int64_t presentation = 0;
    bool connect(uint32_t window);
    bool next(Frame& image, int watchdog = -1, int timeout = 500);
    Capture() = default;
    Capture(const Capture&) = delete;
    ~Capture();
};
} // namespace qg
