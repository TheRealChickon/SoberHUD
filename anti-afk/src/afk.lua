-- Load after v3 and afk-v3.1.so. No shortcut to start and no implicit target.
local app = "org.vinegarhq.Sober"
local run, timer
local last = "idle"
local chat, observers = {}, {}

local function api()
    return hl.plugin and hl.plugin.sober_afk
end
local function valid(w)
    return w and w.mapped == true and w.class == app and w.initial_class == app
        and w.xwayland == false and type(w.stable_id) == "string" and w.stable_id ~= ""
end
local function matches(w, address, stable, pid)
    return w and w.address == address and w.stable_id == stable and w.pid == pid
end
local function target(address, stable, pid)
    if type(address) ~= "string" or not address:match("^0x[0-9a-f]+$") or #address > 18
        or type(stable) ~= "string" or #stable == 0 or math.type(pid) ~= "integer" or pid <= 0 then return end
    local w = hl.get_window("address:" .. address)
    if valid(w) and matches(w, address, stable, pid) then return w end
end
local function panels()
    if type(soberPanelsReady) ~= "function" then return false end
    local ok, ready = pcall(soberPanelsReady)
    return ok and ready == true
end
local function cancelPending()
    local ptr = hl.plugin and hl.plugin.sober_rush
    if run and run.pending and ptr and ptr.hover_result then
        pcall(ptr.hover_result, tonumber(run.address), run.pending, true)
    end
end
local function disable(reason)
    cancelPending()
    run = nil
    last = reason
    if timer then timer:set_enabled(false) end
    local native = api()
    if native and native.stop then pcall(native.stop) end
end
local function status()
    if not run then return "off " .. last end
    return ("on %s address=%s id=%s pid=%d relative=%d sent=%d background=%d retries=%d wait_ms=%d"):format(
        run.state, run.address, run.stable_id, run.pid, run.relative, run.sent, run.background, run.retries, run.wait)
end
-- Route 2 defers without taking the pointer. The two controls run serially
-- in Hyprland's event loop. Never borrow a resource during a timed claim.
local idlePhase = {idle=true, done=true, hovered=true, relative=true, ["mouse-locked"]=true, cancel=true, timer=true}
local function route()
    local ptr = hl.plugin.sober_rush
    if not ptr then
        if type(soberRushStatus) == "function" then error("missing Rush plugin") end
        return 0
    end
    if not idlePhase[ptr.status()] then return 2 end
    if type(soberRushStatus) == "function" and soberRushStatus():match("^on checking") then return 2 end
    -- The v3 controls can have their own outstanding keyboard pulse.
    if not soberGuardStatus then return 1 end
    if type(soberGuardStatus) ~= "function" or not soberGuardStatus():match("^v3 off ") then return 0 end
    if type(soberStatus) ~= "function" or soberStatus() == run.address then return 0 end
    return 1
end
local pauses = {rush=true, waiting=true, chat=true, text=true, held=true, busy=true, ["mouse-locked"]=true,
    geometry=true, retry=true, pending=true}
local function settle(native, addr, success, relative)
    run.pending, run.checks = nil, 0
    local state, wait = native.complete(addr, run.pid, success)
    if state == "background" then
        if relative then state = run.foreground and "relative" or "relative-background"
        elseif run.foreground then state = "sent" end
    end
    run.foreground = nil
    if state == "retry" then run.retries = run.retries + 1 end
    return state, wait
end
local function advance(native, w)
    local addr = tonumber(run.address)
    local ptr = hl.plugin.sober_rush
    if run.pending then
        -- Only this request's terminal result can count as a delivery.
        -- A stuck request is cancelled by ID after four 500 ms polls.
        run.checks = run.checks + 1
        local status = ptr.hover_result(addr, run.pending, run.checks >= 4 or chat[run.stable_id] == true)
        if status == "pending" and run.checks < 4 then return "pending", 0 end
        if status == "pending" then cancelPending() end
        return settle(native, addr, status == "hovered" or status == "relative", status == "relative")
    end
    local state, wait = native.poll(addr, run.pid, chat[run.stable_id] == true, route())
    if state ~= "timed" and state ~= "timed-foreground" then return state, wait end
    run.foreground = state == "timed-foreground"
    local ticket = ptr.start_hover(addr, w.size.x, w.size.y, run.background % 2 == 0)
    if math.type(ticket) ~= "integer" or ticket < 1 then
        return settle(native, addr, false)
    end
    run.pending, run.checks = ticket, 0
    return "pending", 0
end
local function poll()
    if not run then return end
    local w = target(run.address, run.stable_id, run.pid)
    if not w then return disable("window") end
    if not panels() then return disable("panel") end
    local native = api()
    if not native or not native.poll then return disable("plugin") end
    local state, wait = advance(native, w)
    if state == "window" or state == "locked" or state == "pointer" then return disable(state) end
    if math.type(wait) ~= "integer" or wait < 0 then return disable("plugin") end
    if state == "sent" or state == "background" or state == "relative" or state == "relative-background" then
        run.sent = run.sent + 1
        if state == "background" or state == "relative-background" then run.background = run.background + 1 end
        if state == "relative" or state == "relative-background" then run.relative = run.relative + 1 end
    elseif state == "text" then
        -- Keep a positive text signal latched when the game loses focus.
        chat[run.stable_id] = true
        state = "chat"
    elseif not pauses[state] then return disable("plugin") end
    run.state, run.wait = state, wait
end
local function tick()
    if not pcall(poll) then disable("plugin") end
end

local function different(address, stable, pid)
    return run and (address ~= nil or stable ~= nil or pid ~= nil) and not matches(run, address, stable, pid)
end
function soberAfkStatus(address, stable, pid)
    if different(address, stable, pid) then return "refused target" end
    return status()
end
function soberAfkStop(address, stable, pid)
    if not run then return status() end
    if different(address, stable, pid) then return "refused target" end
    disable("manual")
    return status()
end
function soberAfkStart(address, stable, pid)
    if run and not matches(run, address, stable, pid) then return "refused armed" end
    if not target(address, stable, pid) then
        if run then disable("window") end
        return "refused window"
    end
    if run then return status() end
    if not panels() then return "refused panel" end
    local native = api()
    local ptr = hl.plugin and hl.plugin.sober_rush
    if not native or not native.arm or not native.stop or not native.poll or not native.complete then
        return "refused plugin"
    end
    if type(soberRushStatus) == "function" and
        (not ptr or not ptr.start_hover or not ptr.hover_result or not ptr.status) then
        return "refused plugin"
    end
    local ok, response = pcall(native.arm, tonumber(address), pid)
    if not ok or response ~= "ok" then
        disable("plugin")
        return "refused " .. (ok and tostring(response) or "plugin")
    end
    run = {address=address, stable_id=stable, pid=pid, state="waiting", relative=0, sent=0, background=0, retries=0, wait=0}
    tick()
    if run then
        if timer then timer:set_enabled(true)
        else timer = hl.timer(tick, {type="repeat", timeout=500}) end
    end
    return status()
end

-- Observe the same game chat keys as v3, including slash before arming.
-- No observer consumes the original key or runs a game command.
local function typing(paused)
    local w = hl.get_active_window()
    if not valid(w) then return end
    chat[w.stable_id] = paused or nil
    if run and matches(w, run.address, run.stable_id, run.pid) and paused then
        cancelPending()
        run.state = "chat"
    end
end
local function refresh()
    local enabled = not not valid(hl.get_active_window())
    for _, key in ipairs(observers) do key:set_enabled(enabled) end
end
for _, k in ipairs({"slash", "Return", "KP_Enter", "Escape"}) do
    observers[#observers + 1] = hl.bind(k, function() typing(k == "slash") end,
        {dont_inhibit=true, enabled=false, non_consuming=true, transparent=true, ignore_mods=true})
end
hl.on("window.close", function(w)
    if not w or not w.stable_id then return end
    chat[w.stable_id] = nil
    if run and run.stable_id == w.stable_id then disable("window") end
end)
hl.on("window.class", function(w)
    if w and run and w.stable_id == run.stable_id and not valid(w) then disable("window") end
    refresh()
end)
hl.on("window.active", refresh)
hl.on("config.reloaded", refresh)
hl.on("config.unload", function() disable("reload") end)
disable("idle")
refresh()
