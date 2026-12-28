local dir=...
local defaultOn=true
hl.plugin.load(dir.."rush-input-v3.1.so")
function soberPanelsReady() return true end
local policy=dofile(dir.."policy.lua")
local recovery=dofile(dir.."recovery.lua")
local app="org.vinegarhq.Sober"
local run,watchdog,scan,requestScan
local last="idle"
local prefs=os.getenv("HOME").."/.local/share/sober-hud/settings"
local afk,rejoin=true,true
do
    local f=io.open(prefs,"r")
    if f then
        local a,b=(f:read(3) or ""):match("^([01]) ([01])$")
        if a then afk,rejoin=a=="1",b=="1" end
        f:close()
    end
end
local chat={}
local chatKeys={}
local closeKeys={}
local render=hl.window_rule({name="sober-rush-render",enabled=false,
    match={class="^org[.]vinegarhq[.]Sober$"},render_unfocused=true})
local function pointer() return hl.plugin.sober_rush end
local function valid(w)
    return w and w.mapped and w.class==app and w.initial_class==app and not w.xwayland
end
local function same(w)
    return run and valid(w) and w.address==run.address and w.pid==run.pid and w.stable_id==run.id
end
local function find()
    if not run then return end
    local w=hl.get_window("address:"..run.address)
    if same(w) then return w end
end
local function choose()
    local current=hl.get_active_window()
    if valid(current) then return current end
    local target
    for _,w in ipairs(hl.get_windows()) do
        if valid(w) then
            if target then return end
            target=w
        end
    end
    return target
end
local function refresh()

    local active=not not valid(hl.get_active_window())
    for _,k in ipairs(chatKeys) do k:set_enabled(active) end
    for _,k in ipairs(closeKeys) do k:set_enabled(active) end
    if requestScan then requestScan() end
end
local function notify(s)
    hl.notification.create({text="Sober HUD · "..s,duration=1400})
end
local function afkStop()
    if run and type(soberAfkStop)=="function" then
        pcall(soberAfkStop,run.address,run.id,run.pid)
        run.afkStarted=nil
    end
end
local function afkStart()
    if not afk or not run or run.waiting or not run.confirmed or run.recovery~="ready" then return end
    if type(soberAfkStart)~="function" or type(soberAfkStatus)~="function" then return end
    local ok,state=pcall(soberAfkStatus,run.address,run.id,run.pid)
    if not ok or state:match("^on ") or (run.afkStarted and state=="off manual") then return end
    if not find() then return end
    local armed,result=pcall(soberAfkStart,run.address,run.id,run.pid)
    run.afkStarted=armed and result:match("^on ")~=nil
end
local function stop(reason)
    if not run then return end
    if not reason or reason=="close" or reason=="blocked" or reason=="recovery"
       or reason=="unverified" or reason=="plugin" or reason=="worker" then
        recovery.suppress(run,true)
    end
    if pointer() and pointer().cancel then pcall(pointer().cancel) end
    afkStop()
    recovery.clear()
    recovery.unreserve(run)
    last=reason or "manual"
    run=nil
    if watchdog then watchdog:set_enabled(false) end
    render:set_enabled(false)
    refresh()
    if reason=="worker" or reason=="plugin" then notify("Stopped ("..reason..")")
    elseif not reason then notify("Off") end
end
local function ready()
    return type(soberPanelsReady)=="function" and soberPanelsReady()
end
local function nowMs()
    local f=io.open("/proc/uptime","r")
    if not f then return end
    local seconds=f:read("n")
    f:close()
    if seconds then return math.floor(seconds*1000+.5) end
end
local function token()
    local f=io.open("/dev/urandom","rb")
    if not f then return end
    local bytes=f:read(12)
    f:close()
    if not bytes or #bytes~=12 then return end
    return (bytes:gsub(".",function(c)return ("%02x"):format(c:byte()) end))
end
local function pauseInput(w)
    if chat[run.id] then return "chat" end
end
local function park()
    if not run or run.waiting then return end
    if not rejoin or not run.confirmed or not run.lease then return stop("window") end
    if pointer() then pcall(pointer().cancel) end
    afkStop()
    run.waiting=true
    run.token=nil
    run.recovery="waiting"
    policy.pause(run,"reconnecting")
    recovery.clear()
end
local function startWorker(w)
    local t=token()
    if not t then return stop("worker") end
    run.address=w.address
    run.pid=w.pid
    run.id=w.stable_id
    run.token=t
    run.waiting=false
    run.missed=0
    run.lastHash=nil
    run.changedAt=nil
    run.stamp=nil
    run.lockRetry=nil
    policy.pause(run,"starting")
    recovery.remember(run,w)
    recovery.save(run)
end
local controls={find=find,valid=valid,stop=stop,park=park,resume=startWorker,pause=pauseInput,ready=ready,now=nowMs,
    canPrompt=false}
function soberKeepPulse(lease,op,pid)
    if not run or not lease or lease~=run.lease then return "off" end
    if not rejoin then
        if op=="reserve" or op=="retire" or op=="attach" or op=="attachlost" then
            stop("window")
            return "stopped"
        end
        if op=="check" or op=="close" or op=="retry" then return "paused" end
    end
    local result=recovery.pulse(run,op,pid,controls)
    if run and (op=="online" or op=="attach") and result=="live "..run.pid and run.recovery=="ready" then
        if not run.token then
            local w=find()
            if w then startWorker(w) end
        end
        if run and ready() then afkStart() end
    elseif run and (op=="waiting" or op=="offline" or op=="retry" or op=="disconnected" or op=="attachlost") then
        afkStop()
    end
    return result
end
function soberRecoveryStatus()
    if not run then return "off "..last end
    return (run.recovery or "starting").." rejoins="..(run.rejoins or 0)
end
local function health()
    if not run then return end
    local w=find()
    if not w and not run.waiting then park() end
    if not run then return end
    if run.lease then
        run.beats=run.beats+1
        if run.beats>28 then
            if run.waiting then return stop("recovery") end
            afkStop()
            run.confirmed=false
            recovery.start(run,dir,token())
        end
    end
    if run.waiting or not run.token then return end
    run.ticks=(run.ticks or 0)+1
    recovery.remember(run,w)
    if run.ticks%10==0 then recovery.save(run) end
end
local function start(w,saved,automatic)
    if not valid(w) or not w.address:match("^0x[0-9a-f]+$") then return end
    if not pointer() or not pointer().start_hover then return notify("Plugin unavailable") end
    if not saved and not ready() then return notify("Panels unavailable") end
    run=policy.new()
    if saved then for k,v in pairs(saved) do run[k]=v end end
    run.verifyFirst=defaultOn
    run.address,run.pid,run.id=w.address,w.pid,w.stable_id
    if not automatic then recovery.suppress(w,false) end
    render:set_enabled(true)
    if not watchdog then watchdog=hl.timer(health,{type="repeat",timeout=1000})
    else watchdog:set_enabled(true) end
    if run.verifyFirst then
        policy.pause(run,"waiting for game")
        recovery.remember(run,w)
    else
        startWorker(w)
    end
    if not run then return end
    recovery.start(run,dir,token())
    refresh()
    if not saved and not automatic then notify("On") end
end
-- No desktop daemon. A new mapped window or a completed session queues
-- one check. Focus callbacks do not reset, reselect or rearm a stopped game.
requestScan=function()
    if not defaultOn or run or scan then return end
    local candidate=choose()
    if not candidate or recovery.suppressed(candidate) then return end
    scan=hl.timer(function()
        scan=nil
        if run then return end
        local w
        for _,v in ipairs(hl.get_windows()) do
            if valid(v) then
                if w then return end
                w=v
            end
        end
        if not w or recovery.suppressed(w) then return end
        if not ready() then requestScan();return end
        start(w,nil,true)
    end,{type="oneshot",timeout=550})
end
-- Intent is persisted separately from actual verified runtime status.
function soberHud(address,action,pid)
    local w=hl.get_window("address:"..address)
    if not valid(w) or (pid and pid~=w.pid) or (run and not same(w)) then return "unavailable" end
    if action=="afk" or action=="rejoin" then
        local a,b=afk,rejoin
        if not run and recovery.suppressed(w) then
            a,b=action=="afk",action=="rejoin"
        elseif action=="afk" then a=not a else b=not b end
        local f=io.open(prefs..".tmp","w")
        if not f then return "unavailable" end
        local ok=f:write(a and "1 " or "0 ",b and "1" or "0")
        if not f:close() or not ok or not os.rename(prefs..".tmp",prefs) then return "unavailable" end
        afk,rejoin=a,b
        if not run and (afk or rejoin) then start(w) end
        if not rejoin and run then
            run.promptUntil,run.dialog=nil,nil
            if run.waiting then stop("window") end
        end
        if not afk then afkStop() elseif ready() then afkStart() end
    end
    local live=run and run.confirmed and run.recovery=="ready" and not run.waiting
    local mode=live and soberAfkStatus(address,w.stable_id,w.pid):match("^on (%S+)")
    local function state(enabled,active)
        if not enabled then return "Off" end
        if not run then return "Stopped" end
        return active and "On" or "Waiting"
    end
    local paused=afk and (mode=="chat" or mode=="text" or mode=="retry")
    return (paused and "Paused" or state(afk,mode)).." "..state(rejoin,live)
end
local function typing(paused)
    local w=hl.get_active_window()
    if not valid(w) then return end
    chat[w.stable_id]=paused or nil
    if paused and same(w) then
        if pointer() then pcall(pointer().cancel) end
        policy.pause(run,"chat")
    end
end

-- Observe the desktop close shortcuts without dispatching a second close.
-- The original compositor bindings still own the action. Record intent
-- before an abrupt window exit could be mistaken for a crash.
local function deliberateClose()
    local w=hl.get_active_window()
    if not valid(w) then return end
    if same(w) then stop("close") else
        -- A user dismissing the delayed replacement also cancels retries.
        if run and run.waiting and run.rule then stop("window") end
        recovery.suppress(w,true)
    end
end
for _,chord in ipairs({"SUPER + Q","ALT + F4"}) do
    closeKeys[#closeKeys+1]=hl.bind(chord,deliberateClose,
        {enabled=false,non_consuming=true,transparent=true})
end
for _,k in ipairs({"slash","Return","KP_Enter","Escape"}) do
    chatKeys[#chatKeys+1]=hl.bind(k,function()typing(k=="slash")end,
        {dont_inhibit=true,enabled=false,non_consuming=true,transparent=true,ignore_mods=true})
end
local pendingRefresh
hl.on("window.close",function(w)
    if w and w.stable_id then
        chat[w.stable_id]=nil
        if run and w.stable_id==run.id then park() end
        if w.class==app then recovery.suppress(w,false) end
    end
    refresh()
    -- The closing client can still be enumerated inside the close callback.
    if w and w.class==app and not pendingRefresh then
        pendingRefresh=hl.timer(function()
            pendingRefresh=nil
            refresh()
        end,{type="oneshot",timeout=60})
    end
end)
for _,event in ipairs({"window.active","window.open","window.class","config.reloaded"}) do hl.on(event,refresh) end
refresh()
-- Load the production idle helper after the Sober input providers. It
-- remains unarmed until the companion has proved a fresh Sober game load.
-- Hyprland reconciles the complete plugin list on each config pass.
-- Declare each dependency unconditionally so the list cannot oscillate.
hl.plugin.load(dir.."afk-v3.1.so")
dofile(dir.."afk.lua")
-- A config-only reload in this same compositor may retain an armed,
-- recently checked target. A replacement client can never inherit this.
local previous,saved=recovery.saved()
if valid(previous) and not recovery.suppressed(previous) then start(previous,saved,true)
else recovery.clear();requestScan() end
