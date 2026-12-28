#include <hyprland/src/protocols/TextInputV1.hpp>
#include <hyprland/src/protocols/TextInputV3.hpp>

// The relay can report no focused input without an IME even when SDL has
// committed enable(). Hyprland 0.57.2 has no public lookup by wl_client for
// existing bindings. Only this translation unit needs its internal lists.
// Compare protocol owners first. Never fetch any text or cursor contents.
namespace afk {
bool textActive(wl_client* client) {
    if (!client || !PROTO::textInputV3 || !PROTO::textInputV1)
        return true;
    for (const auto& text : PROTO::textInputV3->m_textInputs) {
        if (text && text->good() && text->client() == client &&
            (text->m_current.enabled.value || text->m_pending.enabled.isEnablePending))
            return true;
    }
    for (const auto& text : PROTO::textInputV1->m_clients) {
        if (text && text->good() && text->client() == client && text->m_active)
            return true;
    }
    return false;
}
} // namespace afk
