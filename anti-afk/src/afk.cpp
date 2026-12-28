#include <policy.hpp>
#include "motion.hpp"
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/WLSurface.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowMetadata.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/managers/SeatManager.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/input/InputManager.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/protocols/core/DataDevice.hpp>
#include <hyprland/src/protocols/PointerConstraints.hpp>
#include <lua.hpp>
#include <wayland-server-protocol.h>
#include <unistd.h>
#include <chrono>
#include <cstring>

namespace afk {
bool textActive(wl_client* client);
}
namespace {
constexpr auto app = "org.vinegarhq.Sober";
int64_t nowMs() {
    using namespace std::chrono;
    return duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}
int result(lua_State* L, const char* text, int64_t wait = 0) {
    lua_pushstring(L, text);
    lua_pushinteger(L, wait);
    return 2;
}

struct Watch {
    uintptr_t address = 0;
    uint64_t stable = 0;
    pid_t pid = 0;
    WP<CWLSurfaceResource> surface;
    afk::Schedule clock;
    CHyprSignalListener key, button, move, axis, touch, pointerFocus, keyboardFocus, lock, unmap;
    bool invalid = false, pending = false;

    void listen() {
        auto& input = Event::bus()->m_events.input;
        auto pointer = [this] {
            auto s = surface.lock();
            if (s && g_pSeatManager->m_state.pointerFocus.lock() == s)
                clock.activity(nowMs());
        };
        auto keyboard = [this] {
            auto s = surface.lock();
            if (s && g_pSeatManager->m_state.keyboardFocus.lock() == s)
                clock.activity(nowMs());
        };
        // Observe timing only. Never inspect key values, cancel input or
        // change seat state. Direct v3 client events do not pass through here.
        key = input.keyboard.key.listen(keyboard);
        move = input.mouse.move.listen(pointer);
        button = input.mouse.button.listen(pointer);
        axis = input.mouse.axis.listen(pointer);
        touch = input.touch.down.listen([this] {
            auto s = surface.lock();
            if (s && g_pSeatManager->m_state.touchFocus.lock() == s)
                clock.activity(nowMs());
        });
        // A focus change alone isn't game input. Give SDL time to settle
        // without pushing out the full quiet window on every workspace visit.
        auto focus = [this] {
            auto s = surface.lock();
            if (s && (g_pSeatManager->m_state.pointerFocus.lock() == s ||
                      g_pSeatManager->m_state.keyboardFocus.lock() == s))
                clock.focus(nowMs());
        };
        pointerFocus = g_pSeatManager->m_events.pointerFocusChange.listen(focus);
        keyboardFocus = g_pSeatManager->m_events.keyboardFocusChange.listen(focus);
        lock = g_pSessionLockManager->m_events.lock.listen([this] { invalid = true; });
        unmap = surface.lock()->m_events.unmap.listen([this] { invalid = true; });
    }
} watch;

struct Devices {
    wl_resource* pointer = nullptr;
    sober_motion::Relative relative;
    int count = 0;
    static wl_iterator_result collect(wl_resource* res, void* data) {
        auto& d = *static_cast<Devices*>(data);
        d.relative.collect(res);
        if (!strcmp(wl_resource_get_class(res), "wl_pointer")) {
            d.pointer = res;
            ++d.count;
        }
        return WL_ITERATOR_CONTINUE;
    }
};

struct Target {
    PHLWINDOW window;
    SP<CWLSurfaceResource> surface;
    wl_client* client = nullptr;
    wl_resource* resource = nullptr;
    wl_resource* pointer = nullptr;
    const char* resolve(uintptr_t address, pid_t pid) {
        if (g_pSessionLockManager->clientLocked() || g_pSessionLockManager->isSessionLocked())
            return "locked";
        for (auto& w : Desktop::windowState()->windows()) {
            if (reinterpret_cast<uintptr_t>(w.get()) != address)
                continue;
            if (!w->mapped() || w->metadata().appID() != app || w->metadata().initialAppID() != app ||
                w->backend().isX11() || w->backend().pid() != pid || !w->wlSurface())
                return "window";
            auto traits = w->backend().traits();
            if (traits.modal || traits.transient || w->backend().parent())
                return "window";
            surface = w->wlSurface()->resource();
            if (!surface || !surface->m_mapped || !surface->client())
                return "window";
            client = surface->client();
            pid_t peer = 0;
            uid_t uid = 0;
            wl_client_get_credentials(client, &peer, &uid, nullptr);
            if (peer != pid || uid != getuid())
                return "window";
            resource = wl_client_get_object(client, surface->id());
            if (!resource || strcmp(wl_resource_get_class(resource), "wl_surface"))
                return "window";
            window = w;
            return nullptr;
        }
        return "window";
    }

    struct Block {
        const char* why;
        bool gameInput;
    };
    Block blocked() const {
        auto& seat = g_pSeatManager->m_state;
        auto k = seat.keyboardFocus.lock();
        auto p = seat.pointerFocus.lock();
        if ((k && k != surface && k->client() == client) || (p && p != surface && p->client() == client) ||
            window->backend().traits().hasModalChild)
            return {"busy", true};
        auto text = g_pInputManager->m_relay.getFocusedTextInput();
        if (afk::textActive(client) || (text && text->client() == client && text->isEnabled()))
            return {"text", true};
        // A held key in another client must not starve Sober. Any drag
        // or ambiguous key owner still defers delivery until release.
        // Only activity aimed at this surface restarts the quiet interval.
        const bool buttons = g_pInputManager->hasHeldButtons();
        const bool otherKeyboard = k && k->client() && k->client() != client;
        const bool keys = !otherKeyboard && !g_pInputManager->getKeysFromAllKBs().empty();
        if (auto touch = seat.touchFocus.lock())
            return {"busy", touch == surface};
        if (buttons || keys)
            return {"held", (buttons && p == surface) || (keys && k == surface)};
        if (g_pSeatManager->m_seatGrab || !PROTO::data || PROTO::data->dndActive())
            return {"busy", false};
        return {nullptr, false};
    }

    bool wantsRelative() const {
        auto constraint = window->wlSurface()->constraint();
        return (constraint && constraint->isLocked()) ||
               (g_pSeatManager->m_state.pointerFocus.lock() == surface && g_pInputManager->isLocked());
    }

    const char* motion(int64_t now, bool sharedHover) {
        Devices devices;
        wl_client_for_each_resource(client, Devices::collect, &devices);
        if (devices.count != 1)
            return "pointer";
        pointer = devices.pointer;
        bool hover = g_pSeatManager->m_state.pointerFocus.lock() == surface;
        bool foreground = g_pSeatManager->m_state.keyboardFocus.lock() == surface;
        const auto size = surface->m_current.size;
        // Let the already loaded Strength Rush plugin own its timed hover
        // sequence and keyboard resource. Never nest it within a real hover.
        if (sharedHover && !hover) {
            if (size.x < 16 || size.y < 16 || size.x > 8192 || size.y > 8192)
                return "geometry";
            return foreground ? "timed-foreground" : "timed";
        }
        if (wantsRelative()) {
            if (!hover || !devices.relative.pulse(pointer))
                return "mouse-locked";
            return foreground ? "relative" : "relative-background";
        }
        auto pos = size * .5;
        if (hover) {
            auto box = window->wlSurface()->getSurfaceBoxGlobal();
            if (!box)
                return "busy";
            pos = g_pInputManager->getMouseCoordsInternal() - box->pos();
        }
        const auto path = afk::makePath(size.x, size.y, pos.x, pos.y);
        if (!path)
            return "geometry";
        auto serial = [&] { return wl_display_next_serial(wl_client_get_display(client)); };
        auto frame = [&] {
            if (wl_resource_get_version(pointer) >= 5)
                wl_pointer_send_frame(pointer);
        };
        // One synchronous batch. No key, button, axis, relative movement,
        // seat mutation, timer for release or callback holding Wayland pointers.
        if (!hover) {
            wl_pointer_send_enter(pointer, serial(), resource, path->x, path->y);
            frame();
        }
        wl_pointer_send_motion(pointer, uint32_t(now), path->out, path->y);
        frame();
        wl_pointer_send_motion(pointer, uint32_t(now), path->x, path->y);
        frame();
        if (!hover) {
            wl_pointer_send_leave(pointer, serial(), resource);
            frame();
        }
        return foreground ? "sent" : "background";
    }
};

int arm(lua_State* L) {
    auto address = luaL_checkinteger(L, 1), pid = luaL_checkinteger(L, 2);
    if (watch.address)
        return result(L, "armed");
    if (address <= 0 || pid <= 0 || pid > INT32_MAX)
        return result(L, "window");
    Target t;
    if (auto failure = t.resolve(address, pid))
        return result(L, failure);
    Devices devices;
    wl_client_for_each_resource(t.client, Devices::collect, &devices);
    if (devices.count != 1)
        return result(L, "pointer");
    watch.address = address;
    watch.pid = pid;
    watch.stable = t.window->metadata().stableID();
    watch.surface = t.surface;
    watch.clock.activity(nowMs());
    watch.listen();
    return result(L, "ok", afk::quietMs);
}

int poll(lua_State* L) {
    auto address = luaL_checkinteger(L, 1), pid = luaL_checkinteger(L, 2);
    luaL_checktype(L, 3, LUA_TBOOLEAN);
    const auto route = luaL_checkinteger(L, 4);
    if (route < 0 || route > 2)
        return result(L, "plugin");
    if (!watch.address || watch.address != uintptr_t(address) || watch.pid != pid || watch.invalid)
        return result(L, "window");
    Target t;
    if (auto failure = t.resolve(address, pid))
        return result(L, failure);
    if (watch.stable != t.window->metadata().stableID() || watch.surface.lock() != t.surface)
        return result(L, "window");
    const auto now = nowMs();
    if (watch.pending)
        return result(L, "pending");
    auto block = lua_toboolean(L, 3) ? Target::Block{"chat", true} : t.blocked();
    if (block.why) {
        if (block.gameInput)
            watch.clock.activity(now);
        return result(L, block.why, watch.clock.remaining(now));
    }
    if (auto remaining = watch.clock.remaining(now))
        return result(L, "waiting", remaining);
    if (route == 2)
        return result(L, "rush");
    auto status = t.motion(now, route == 1);
    if (!strcmp(status, "timed") || !strcmp(status, "timed-foreground"))
        watch.pending = true;
    else if (!strcmp(status, "sent") || !strcmp(status, "background") || !strcmp(status, "relative") ||
             !strcmp(status, "relative-background"))
        watch.clock.sent(now);
    return result(L, status, watch.clock.remaining(now));
}

// Lua reconciles the exact tagged tap from sober_rush before acknowledging.
// The synchronous foreground path never opens a pending slot.
int complete(lua_State* L) {
    const auto address = luaL_checkinteger(L, 1), pid = luaL_checkinteger(L, 2);
    luaL_checktype(L, 3, LUA_TBOOLEAN);
    if (!watch.pending || watch.invalid || watch.address != uintptr_t(address) || watch.pid != pid)
        return result(L, "window");
    watch.pending = false;
    const auto now = nowMs();
    const bool success = lua_toboolean(L, 3);
    if (success)
        watch.clock.sent(now);
    else
        watch.clock.interrupted(now);
    return result(L, success ? "background" : "retry", watch.clock.remaining(now));
}

// Inspection only. Never change the client's lock or compositor seat.
int lockMode(lua_State* L) {
    const auto address = luaL_checkinteger(L, 1), pid = luaL_checkinteger(L, 2);
    Target t;
    if (!watch.address || watch.address != uintptr_t(address) || watch.pid != pid || watch.invalid ||
        t.resolve(address, pid) || watch.stable != t.window->metadata().stableID() || watch.surface.lock() != t.surface)
        return result(L, "window");
    Devices d;
    wl_client_for_each_resource(t.client, Devices::collect, &d);
    return result(L, t.wantsRelative() ? "relative" : "absolute", d.relative.count);
}

int sessionLocked(lua_State* L) {
    lua_pushboolean(L, g_pSessionLockManager->clientLocked() || g_pSessionLockManager->isSessionLocked());
    return 1;
}

int stop(lua_State* L) {
    watch = {};
    return result(L, "off");
}
} // namespace

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}
APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE h) {
    if (strcmp(__hyprland_api_get_hash(), __hyprland_api_get_client_hash()))
        throw std::runtime_error("Sober anti-AFK: Hyprland ABI mismatch");
    if (!HyprlandAPI::addLuaFunction(h, "sober_afk", "arm", arm) ||
        !HyprlandAPI::addLuaFunction(h, "sober_afk", "poll", poll) ||
        !HyprlandAPI::addLuaFunction(h, "sober_afk", "complete", complete) ||
        !HyprlandAPI::addLuaFunction(h, "sober_afk", "lock_mode", lockMode) ||
        !HyprlandAPI::addLuaFunction(h, "sober_afk", "session_locked", sessionLocked) ||
        !HyprlandAPI::addLuaFunction(h, "sober_afk", "stop", stop))
        throw std::runtime_error("Sober anti-AFK: cannot register Lua functions");
    return {"sober-afk", "Sober absolute and locked motion", "local", "3.1"};
}
APICALL EXPORT void PLUGIN_EXIT() {
    watch = {};
}
