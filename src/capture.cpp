#include "capture.hpp"
#include <sys/mman.h>
#include <poll.h>
#include <cerrno>
#include <cstring>
#include <unistd.h>
namespace qg {
void Capture::release() {
    if (buffer)
        wl_buffer_destroy(buffer);
    buffer = nullptr;
    if (data)
        munmap(data, size);
    data = nullptr;
}
Capture::~Capture() {
    release();
    if (manager)
        hyprland_toplevel_export_manager_v1_destroy(manager);
    if (shm)
        wl_shm_destroy(shm);
    if (dpy) {
        wl_display_flush(dpy);
        wl_display_disconnect(dpy);
    }
}
bool Capture::connect(uint32_t window) {
    if (!window)
        return false;
    handle = window;
    dpy = wl_display_connect(nullptr);
    if (!dpy) {
        cause = "display";
        return false;
    }
    static const wl_registry_listener reg = {
        [](void* ptr, wl_registry* r, uint32_t name, const char* iface, uint32_t) {
            auto& c = *static_cast<Capture*>(ptr);
            if (!strcmp(iface, hyprland_toplevel_export_manager_v1_interface.name))
                c.manager =
                    static_cast<Handle*>(wl_registry_bind(r, name, &hyprland_toplevel_export_manager_v1_interface, 1));
            else if (!strcmp(iface, wl_shm_interface.name))
                c.shm = static_cast<wl_shm*>(wl_registry_bind(r, name, &wl_shm_interface, 1));
        },
        [](void*, wl_registry*, uint32_t) {}};
    auto r = wl_display_get_registry(dpy);
    wl_registry_add_listener(r, &reg, this);
    bool ok = wl_display_roundtrip(dpy) >= 0 && manager && shm;
    wl_registry_destroy(r);
    if (!ok)
        cause = "window export unavailable";
    return ok;
}
bool Capture::initBuffer(uint32_t fmt, uint32_t width, uint32_t height, uint32_t row) {
    if (buffer && w == width && h == height && stride == row && format == fmt)
        return true;
    if (!width || !height || width > 8192 || height > 8192 || row < width * 4 || row > 65536 ||
        uint64_t(row) * height > 200000000)
        return false;
    switch (fmt) {
    case WL_SHM_FORMAT_XRGB8888:
    case WL_SHM_FORMAT_ARGB8888:
        type = Frame::Type::BGRA;
        break;
    case WL_SHM_FORMAT_XBGR8888:
    case WL_SHM_FORMAT_ABGR8888:
        type = Frame::Type::RGBA;
        break;
    case WL_SHM_FORMAT_XRGB2101010:
    case WL_SHM_FORMAT_ARGB2101010:
        type = Frame::Type::BGR10;
        break;
    case WL_SHM_FORMAT_XBGR2101010:
    case WL_SHM_FORMAT_ABGR2101010:
        type = Frame::Type::RGB10;
        break;
    default:
        return false;
    }
    release();
    w = width;
    h = height;
    stride = row;
    format = fmt;
    size = row * height;
    int fd = memfd_create("sober-hud", MFD_CLOEXEC);
    if (fd < 0)
        return false;
    if (ftruncate(fd, size) < 0) {
        close(fd);
        return false;
    }
    void* m = mmap(nullptr, size, PROT_READ, MAP_SHARED, fd, 0);
    if (m == MAP_FAILED) {
        close(fd);
        return false;
    }
    data = static_cast<uint8_t*>(m);
    madvise(m, size, MADV_DONTDUMP);
    auto pool = wl_shm_create_pool(shm, fd, int(size));
    close(fd);
    if (!pool)
        return false;
    buffer = wl_shm_pool_create_buffer(pool, 0, w, h, stride, fmt);
    wl_shm_pool_destroy(pool);
    return buffer;
}
bool Capture::dispatchUntil(int64_t deadline, int watchdog) {
    while (!done && !error) {
        while (wl_display_prepare_read(dpy) != 0) {
            if (wl_display_dispatch_pending(dpy) < 0) {
                cause = "dispatch";
                return false;
            }
        }
        if (done || error) {
            wl_display_cancel_read(dpy);
            break;
        }
        int64_t remain = deadline - millis();
        if (remain <= 0) {
            wl_display_cancel_read(dpy);
            cause = "timeout";
            return false;
        }
        short want = POLLIN;
        if (wl_display_flush(dpy) < 0) {
            if (errno != EAGAIN) {
                wl_display_cancel_read(dpy);
                cause = "display disconnected";
                return false;
            }
            want |= POLLOUT;
        }
        pollfd fds[2] = {{wl_display_get_fd(dpy), want, 0}, {watchdog, 0, 0}};
        int n = poll(fds, 2, int(remain));
        if (n < 0 && errno == EINTR) {
            wl_display_cancel_read(dpy);
            continue;
        }
        if (n <= 0 || fds[1].revents || (fds[0].revents & (POLLERR | POLLNVAL | POLLHUP))) {
            wl_display_cancel_read(dpy);
            cause = n == 0 ? "timeout" : "disconnected";
            return false;
        }
        if (fds[0].revents & POLLIN) {
            if (wl_display_read_events(dpy) < 0 || wl_display_dispatch_pending(dpy) < 0) {
                cause = "read";
                return false;
            }
        } else
            wl_display_cancel_read(dpy);
    }
    return done && !error;
}
bool Capture::next(Frame& out, int watchdog, int timeout) {
    static const hyprland_toplevel_export_frame_v1_listener hooks = {
        [](void* p, Shot*, uint32_t f, uint32_t w, uint32_t h, uint32_t s) {
            auto& c = *static_cast<Capture*>(p);
            c.available = c.initBuffer(f, w, h, s);
        },
        [](void*, Shot*, uint32_t, uint32_t, uint32_t, uint32_t) {},
        [](void* p, Shot*, uint32_t flags) { static_cast<Capture*>(p)->flags = flags; },
        [](void* p, Shot*, uint32_t hi, uint32_t lo, uint32_t ns) {
            auto& c = *static_cast<Capture*>(p);
            c.presentation = int64_t((uint64_t(hi) << 32) | lo) * 1000 + ns / 1000000;
            c.done = true;
        },
        [](void* p, Shot*) {
            auto& c = *static_cast<Capture*>(p);
            c.cause = "window unavailable";
            c.error = true;
        },
        [](void*, Shot*, uint32_t, uint32_t, uint32_t) {},
        [](void* p, Shot* f) {
            auto& c = *static_cast<Capture*>(p);
            if (c.available)
                hyprland_toplevel_export_frame_v1_copy(f, c.buffer, 1);
            else {
                c.cause = "no compatible buffer";
                c.error = true;
            }
        }};
    done = error = available = false;
    flags = 0;
    cause = "ok";
    presentation = 0;
    auto shot = hyprland_toplevel_export_manager_v1_capture_toplevel(manager, 0, handle);
    if (!shot) {
        cause = "no frame";
        return false;
    }
    hyprland_toplevel_export_frame_v1_add_listener(shot, &hooks, this);
    bool ok = dispatchUntil(millis() + timeout, watchdog) && available;
    hyprland_toplevel_export_frame_v1_destroy(shot);
    if (ok)
        out = Frame{data, int(w), int(h), int(stride), type, (flags & 1u) != 0};
    return ok;
}
} // namespace qg
