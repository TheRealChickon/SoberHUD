#include "frame.hpp"
#include "../anti-afk/src/motion.hpp"
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/WLSurface.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/managers/SeatManager.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/input/InputManager.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/protocols/PointerConstraints.hpp>
#include <hyprland/src/protocols/core/DataDevice.hpp>
#include <lua.hpp>
#include <wayland-server-protocol.h>
#include <cstring>
#include <cstdlib>
#include <string>

namespace {
constexpr auto app = "org.vinegarhq.Sober";
using qg::millis;
struct Devices {
    wl_resource *pointer = nullptr, *keyboard = nullptr;
    unsigned pointers = 0, keyboards = 0;
    sober_motion::Relative relative;
};
wl_iterator_result collect(wl_resource* r, void* data) {
    auto& d = *static_cast<Devices*>(data);
    d.relative.collect(r);
    auto name = wl_resource_get_class(r);
    if (!strcmp(name, "wl_pointer")) {
        d.pointer = r;
        ++d.pointers;
    }
    if (!strcmp(name, "wl_keyboard")) {
        d.keyboard = r;
        ++d.keyboards;
    }
    return WL_ITERATOR_CONTINUE;
}
struct Target {
    PHLWINDOW window;
    SP<CWLSurfaceResource> surface;
    wl_client* client = nullptr;
    wl_resource* resource = nullptr;
    Devices dev;
    uint32_t serial() const { return wl_display_next_serial(wl_client_get_display(client)); }
    bool resolve(uintptr_t id, uint64_t stable = 0) {
        if (!id || g_pSessionLockManager->clientLocked() || g_pSessionLockManager->isSessionLocked())
            return false;
        for (auto& w : Desktop::windowState()->windows()) {
            if (reinterpret_cast<uintptr_t>(w.get()) != id)
                continue;
            if (!w->mapped() || w->backend().isX11() || w->metadata().appID() != app || w->metadata().initialAppID() != app ||
                (stable && w->metadata().stableID() != stable))
                return false;
            auto traits = w->backend().traits();
            if (traits.modal || traits.transient || w->backend().parent() || traits.hasModalChild)
                return false;
            auto ws = w->wlSurface();
            if (!ws)
                return false;
            surface = ws->resource();
            if (!surface || !surface->m_mapped || !surface->client())
                return false;
            client = surface->client();
            resource = wl_client_get_object(client, surface->id());
            if (!resource || strcmp(wl_resource_get_class(resource), "wl_surface"))
                return false;
            window = w;
            wl_client_for_each_resource(client, collect, &dev);
            return true;
        }
        return false;
    }
    bool textEntry() const {
        auto focus = g_pSeatManager->m_state.keyboardFocus.lock();
        if (focus != surface)
            return false;
        auto input = g_pInputManager->m_relay.getFocusedTextInput();
        return input && input->isEnabled() && input->focusedSurface() == surface;
    }
    bool locked() const {
        return g_pSeatManager->m_state.pointerFocus.lock() == surface && g_pInputManager->isLocked();
    }
    bool wantsRelative() const {
        auto constraint = window->wlSurface()->constraint();
        return (constraint && constraint->isLocked()) || locked();
    }
};
int result(lua_State* L, const char* s) {
    lua_pushstring(L, s);
    return 1;
}
// Only one motion request may be outstanding.
struct Receipt {
    uintptr_t address = 0;
    lua_Integer id = 0;
    const char* state = "missing";
} receipt;

// Only send motion to this Sober client's own resources. The seat,
// desktop cursor and other clients retain their original state.
struct Hover {
    uintptr_t address = 0;
    uint64_t stable = 0;
    wl_client* client = nullptr;
    uint32_t sid = 0, pointerId = 0, keyboardId = 0;
    int x = 0, y = 0, w = 0, h = 0;
    bool enteredPointer = false, enteredKeyboard = false, hovered = false, hadKeyboard = false;
    CHyprSignalListener commit;
    unsigned frames = 0;
    int64_t frameAt = 0;
    wl_event_source* timer = nullptr;
    int phase = 0;
    int64_t started = 0;
    lua_Integer tracked = 0;
    Vector2D initial;
    const char* status = "idle";

    static void frame(const Target& t) {
        if (wl_resource_get_version(t.dev.pointer) >= WL_POINTER_FRAME_SINCE_VERSION)
            wl_pointer_send_frame(t.dev.pointer);
    }
    void motion(const Target& t, double mx, double my) {
        wl_pointer_send_motion(t.dev.pointer, uint32_t(millis()), wl_fixed_from_double(mx), wl_fixed_from_double(my));
        frame(t);
    }
    bool resolve(Target& t) const { return t.resolve(address, stable) && t.client == client && t.surface->id() == sid; }
    bool samePointer(const Target& t) const {
        return t.dev.pointers == 1 && t.dev.pointer && wl_resource_get_id(t.dev.pointer) == pointerId;
    }
    static bool hasPointerFocus(const Target& t) { return g_pSeatManager->m_state.pointerFocus.lock() == t.surface; }
    void finish(const char* reason) {
        commit.reset();
        if (timer) {
            wl_event_source_remove(timer);
            timer = nullptr;
        }
        Target t;
        if (address && resolve(t)) {
            if (samePointer(t)) {
                bool hover = hasPointerFocus(t);
                if (enteredPointer && !hover) {
                    wl_pointer_send_leave(t.dev.pointer, t.serial(), t.resource);
                    frame(t);
                } else if (hover && !t.wantsRelative()) {
                    auto box = t.window->wlSurface()->getSurfaceBoxGlobal();
                    if (box) {
                        auto p = g_pInputManager->getMouseCoordsInternal() - box->pos();
                        auto size = t.surface->m_current.size;
                        if (p.x >= 0 && p.y >= 0 && p.x < size.x && p.y < size.y)
                            motion(t, p.x, p.y);
                    }
                }
            }
            if (enteredKeyboard && t.dev.keyboards == 1 && t.dev.keyboard &&
                wl_resource_get_id(t.dev.keyboard) == keyboardId &&
                g_pSeatManager->m_state.keyboardFocus.lock() != t.surface)
                wl_keyboard_send_leave(t.dev.keyboard, t.serial(), t.resource);
        }
        if (tracked && tracked == receipt.id && address == receipt.address) {
            if (!strcmp(reason, "relative"))
                receipt.state = "relative";
            else
                receipt.state = !strcmp(reason, "hovered") ? "hovered" : "cancelled";
        }
        tracked = 0;
        address = 0;
        client = nullptr;
        enteredPointer = enteredKeyboard = hovered = false;
        phase = 0;
        status = reason;
    }
    bool schedule(int delay) {
        if (timer && wl_event_source_timer_update(timer, delay) == 0)
            return true;
        finish("timer");
        return false;
    }
    bool good(const Target& t) const {
        auto size = t.surface->m_current.size;
        auto k = g_pSeatManager->m_state.keyboardFocus.lock();
        auto p = g_pSeatManager->m_state.pointerFocus.lock();
        if (hadKeyboard != (k == t.surface) || (k && k != t.surface && k->client() == t.client) ||
            (p && p != t.surface && p->client() == t.client) || g_pSeatManager->m_seatGrab ||
            g_pSeatManager->m_state.touchFocus.lock() || !PROTO::data || PROTO::data->dndActive())
            return false;
        if (enteredKeyboard && (!t.dev.keyboard || t.dev.keyboards != 1 || wl_resource_get_id(t.dev.keyboard) != keyboardId))
            return false;
        if ((hadKeyboard || !k || !k->client()) && !g_pInputManager->getKeysFromAllKBs().empty())
            return false;
        return samePointer(t) && size.x == w && size.y == h && !t.textEntry() &&
               hasPointerFocus(t) == hovered && !g_pInputManager->hasHeldButtons() &&
               (!hovered || initial.distance(g_pInputManager->getMouseCoordsInternal()) < 3.0);
    }
    void advance() {
        Target t;
        const auto elapsed = millis() - started;
        if (!resolve(t) || !good(t) || elapsed > 1450)
            return finish("cancel");
        const bool relative = t.wantsRelative();
        // A slow background client may receive enter a frame late, then
        // request relative mode. Do not treat silence as a successful aim.
        // The deadlines also bound the lifetime of a lost frame callback.
        if (phase == 1 && enteredPointer && !relative && frames < 2) {
            if (elapsed > 1100)
                return finish("cancel");
            schedule(20);
            return;
        }
        // A commit already in flight can arrive just after the relative
        // pair. Wait for a second, distinct render before leaving. SDL
        // discards accumulated relative deltas on a same-pump focus loss.
        if (phase == 2 && frames < 2) {
            schedule(20);
            return;
        }
        switch (++phase) {
        case 1:
            if (!hovered) {
                frames = 0;
                frameAt = millis();
                commit = t.surface->m_events.commit.listen([this] {
                    const auto now = millis();
                    if (now - frameAt >= 8) {
                        frameAt = now;
                        ++frames;
                    }
                });
                wl_pointer_send_enter(t.dev.pointer, t.serial(), t.resource, wl_fixed_from_int(x),
                                      wl_fixed_from_int(y));
                enteredPointer = true;
                if (relative)
                    frame(t);
            }
            if (!relative)
                motion(t, x, y);
            status = "aim";
            schedule(68);
            break;
        case 2:
            if (relative) {
                if (!t.dev.relative.pulse(t.dev.pointer))
                    return finish("cancel");
                frames = 0;
                frameAt = millis();
                status = "returning";
                schedule(75);
                break;
            }
            return finish("hovered");
        case 3:
            return finish("relative");
        default:
            finish("cancel");
        }
    }
    const char* start(uintptr_t id, int xx, int yy, int width, int height) {
        if (timer)
            return "busy";
        if (width < 16 || height < 16 || width > 8192 || height > 8192 || xx < width * .49 ||
            xx >= width || yy < 1 || yy >= height)
            return "outside";
        Target t;
        if (!t.resolve(id))
            return "window";
        if (!t.dev.pointer || t.dev.pointers != 1)
            return "pointer";
        if (t.textEntry() || g_pInputManager->hasHeldButtons() ||
            g_pSeatManager->m_seatGrab || g_pSeatManager->m_state.touchFocus.lock() || !PROTO::data || PROTO::data->dndActive())
            return "busy";
        auto size = t.surface->m_current.size;
        if (size.x != width || size.y != height)
            return "outside";
        auto focus = g_pSeatManager->m_state.pointerFocus.lock();
        auto kb = g_pSeatManager->m_state.keyboardFocus.lock();
        if ((focus && focus != t.surface && focus->client() == t.client) ||
            (kb && kb != t.surface && kb->client() == t.client))
            return "hover";
        bool enterKey = kb != t.surface;
        if (enterKey && (!t.dev.keyboard || t.dev.keyboards != 1))
            return "keyboard";
        auto loop = wl_display_get_event_loop(wl_client_get_display(t.client));
        timer = wl_event_loop_add_timer(
            loop,
            [](void* p) -> int {
                static_cast<Hover*>(p)->advance();
                return 0;
            },
            this);
        if (!timer)
            return "timer";
        address = id;
        stable = t.window->metadata().stableID();
        client = t.client;
        sid = t.surface->id();
        pointerId = wl_resource_get_id(t.dev.pointer);
        initial = g_pInputManager->getMouseCoordsInternal();
        hovered = focus == t.surface;
        hadKeyboard = kb == t.surface;
        x = xx;
        y = yy;
        w = width;
        h = height;
        phase = 0;
        started = millis();
        status = "start";
        if (enterKey) {
            keyboardId = wl_resource_get_id(t.dev.keyboard);
            wl_array empty{};
            wl_keyboard_send_enter(t.dev.keyboard, t.serial(), t.resource, &empty);
            wl_keyboard_send_modifiers(t.dev.keyboard, t.serial(), 0, 0, 0, 0);
            enteredKeyboard = true;
        }
        if (!schedule(enterKey ? 38 : 1))
            return "timer";
        return "started";
    }
} hoverRequest;
int startHover(lua_State* L) {
    const auto address = uintptr_t(luaL_checkinteger(L, 1));
    const int width = luaL_checkinteger(L, 2), height = luaL_checkinteger(L, 3);
    luaL_checktype(L, 4, LUA_TBOOLEAN);
    const int x = width / 2 + width % 2 + (lua_toboolean(L, 4) ? 4 : 0);
    const auto reply = hoverRequest.start(address, x, height / 2, width, height);
    if (strcmp(reply, "started"))
        return result(L, reply);
    receipt.address = address;
    receipt.id = receipt.id == LUA_MAXINTEGER ? 1 : receipt.id + 1;
    receipt.state = "pending";
    hoverRequest.tracked = receipt.id;
    lua_pushinteger(L, receipt.id);
    return 1;
}
int hoverResult(lua_State* L) {
    const auto address = uintptr_t(luaL_checkinteger(L, 1));
    const auto id = luaL_checkinteger(L, 2);
    if (id < 1 || receipt.id != id || receipt.address != address)
        return result(L, "missing");
    // Cancellation must never touch a later request or another target.
    if (lua_toboolean(L, 3) && hoverRequest.tracked == id && hoverRequest.address == address)
        hoverRequest.finish("cancel");
    return result(L, receipt.state);
}
int cancel(lua_State* L) {
    if (hoverRequest.timer)
        hoverRequest.finish("cancel");
    return result(L, "ok");
}
int status(lua_State* L) {
    return result(L, hoverRequest.status);
}
} // namespace
APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}
APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE h) {
    if (strcmp(__hyprland_api_get_hash(), __hyprland_api_get_client_hash()))
        throw std::runtime_error("Sober motion: incompatible Hyprland");
    auto add = [&](const char* name, PLUGIN_LUA_FN f) {
        if (!HyprlandAPI::addLuaFunction(h, "sober_rush", name, f))
            throw std::runtime_error("Sober motion: Lua registration failed");
    };
    add("start_hover", startHover);
    add("hover_result", hoverResult);
    add("cancel", cancel);
    add("status", status);
    return {"sober-rush", "Sober background motion", "local", "3.1"};
}
APICALL EXPORT void PLUGIN_EXIT() {
    if (hoverRequest.timer)
        hoverRequest.finish("unload");
}
