-- Session-scoped recovery. A watcher cannot launch a game until a real
-- game was loaded in this session and then unexpectedly disconnected.
-- The companion validates the Sober Flatpak, user, place and fresh game load.
local M={}
local function quote(s) return "'"..s:gsub("'","'\\''").."'" end
local function marker()
    local base=os.getenv("XDG_RUNTIME_DIR")
    local sig=os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    if base and sig and sig:match("^[%w_%-]+$") then
        return base.."/hypr/"..sig.."/sober-rush-active"
    end
end
-- A manual stop is scoped to the exact window. Preserve it through
-- compositor config reloads without suppressing a later Sober launch.
local dismissed={}
local function stopPath(w)
    local file=marker()
    local id=w.stable_id or w.id
    if file and id and tostring(id):match("^%x+$") and type(w.pid)=="number" then
        return file.."-off-"..w.pid.."-"..id
    end
end
function M.suppressed(w)
    local path=stopPath(w)
    if not path then return false end
    if dismissed[path] then return true end
    local f=io.open(path,"r")
    if not f then return false end
    local address=f:read(32)
    f:close()
    if address==w.address then dismissed[path]=true;return true end
    return false
end
function M.suppress(w,disabled)
    local path=stopPath(w)
    if not path then return end
    dismissed[path]=disabled or nil
    if not disabled then os.remove(path);return end
    local f=io.open(path..".new","w")
    if f then
        f:write(w.address)
        if f:close() then os.rename(path..".new",path) end
    end
end
function M.save(r)
    local file=marker()
    if not file or r.waiting then return end
    local f=io.open(file..".new","w")
    if not f then return end
    -- If a reload races a click, assume it reached the client until
    -- the original plugin has explicitly confirmed a pre-press cancellation.
    local p=r.pending
    local t={r.address,r.pid,r.id,os.time(),r.sent+(p and 1 or 0),r.background+(p and p.background and 1 or 0),
        r.resets,r.tries+(p and 1 or 0),p and p.at or r.sentAt or 0,r.rejoins or 0}
    f:write(table.concat(t," "),"\n")
    if f:close() then os.rename(file..".new",file) end
end
function M.clear()
    local file=marker()
    if file then os.remove(file) end
end
function M.saved()
    local file=marker()
    local f=file and io.open(file,"r")
    if not f then return end
    local s=f:read(280) or ""
    f:close()
    local addr,pid,id,at,sent,background,resets,tries,sentAt,rejoins=s:match(
        "^(0x%x+) (%d+) (%x+) (%d+) (%d+) (%d+) (%d+) (%d+) (%d+) (%d+)\n$")
    if not addr or math.abs(os.time()-tonumber(at))>35 then return end
    local w=hl.get_window("address:"..addr)
    if not w or w.pid~=tonumber(pid) or w.stable_id~=id then return end
    return w,{sent=tonumber(sent),background=tonumber(background),resets=tonumber(resets),
        tries=tonumber(tries),sentAt=tonumber(sentAt),rejoins=tonumber(rejoins)}
end
function M.remember(r,w)
    if w and w.workspace then
        r.layout={workspace=w.workspace.id,fullscreen=w.fullscreen or 0,client=w.fullscreen_client or 0,
            floating=w.floating,x=w.at.x,y=w.at.y,w=w.size.x,h=w.size.y}
    end
end
function M.unreserve(r)
    if r.rule then r.rule:set_enabled(false);r.rule=nil end
end
function M.start(r,dir,lease)
    if not lease then return end
    r.lease=lease
    r.beats=0
    r.recovery="identifying"
    hl.exec_cmd("exec /usr/bin/python3 -B "..quote(dir.."rejoin.py").." --watch "..lease)
end

local function reserve(r)
    if r.rule then return true end
    local l=r.layout
    local spec={name="sober-return-"..r.lease,match={class="^org[.]vinegarhq[.]Sober$"},
        no_initial_focus=true,no_focus=true,no_follow_mouse=true,focus_on_activate=false,
        suppress_event="activate activatefocus",render_unfocused=true}
    if l and l.workspace and l.workspace>0 then spec.workspace=tostring(l.workspace).." silent" end
    if l and l.floating then
        spec.float=true
        spec.size=l.w.." "..l.h
    end
    local ok,rule=pcall(hl.window_rule,spec)
    if not ok or not rule then return false end
    r.rule=rule
    return true
end
local function shape(r,w)
    local l=r.layout
    if not l or not w.workspace or w.workspace.id~=l.workspace then return end
    local sel="address:"..w.address
    if l.floating and w.floating and l.fullscreen==0 then
        hl.dispatch(hl.dsp.window.resize({window=sel,x=l.w,y=l.h,relative=false}))
        hl.dispatch(hl.dsp.window.move({window=sel,x=l.x,y=l.y,relative=false}))
    end
    -- Maximizing in front of another active application can evict focus.
    local a=hl.get_active_window()
    if (l.fullscreen==1 or l.fullscreen==2) and
       (not a or a.address==w.address or (a.workspace and a.workspace.id~=l.workspace)) then
        hl.dispatch(hl.dsp.window.fullscreen_state({window=sel,action="set",layout_aware=false,
            internal=l.fullscreen,client=l.client}))
    end
end

function M.pulse(r,op,pid,env)
    r.beats=0
    local w=env.find()
    local candidate,count=nil,0
    for _,v in ipairs(hl.get_windows()) do
        if env.valid(v) then count=count+1;candidate=v end
    end
    local status=(count==1 and w and "live "..w.pid) or (count==0 and "missing") or
        (count==1 and "new "..candidate.pid) or "many"
    if op=="poll" then return status end
    if op=="closing" and r.waiting and r.closing and r.pid==pid then return "closing" end
    if op=="release" and r.waiting then
        M.unreserve(r)
        return status
    end
    if op=="standby" and not r.confirmed then
        r.recovery="waiting for game"
        return status
    end
    if op=="unsupported" then
        if r.verifyFirst then env.stop("unverified");return "stopped" end
        r.lease=nil
        r.recovery="unavailable"
        return "stopped"
    end
    if op=="disconnected" and count==1 and w and w.pid==pid and not r.waiting then
        r.confirmed=true
        r.recovery="waiting"
        return status
    end
    if op=="online" and count==1 and w and w.pid==pid then
        if r.waiting then
            -- The original address, stable ID and PID all match again.
            -- Only a fresh online pulse from the same verifier may resume.
            if not r.confirmed or r.rule or r.closing then return "denied" end
            env.resume(w)
        end
        r.recovery="ready"
        r.confirmed=true
        if r.promptSent then
            r.rejoins=(r.rejoins or 0)+1
            M.save(r)
        end
        r.promptUntil,r.promptSent,r.dialog=nil,nil,nil
        return status
    end
    if op=="waiting" or op=="offline" or op=="launching" then
        r.recovery=op
        if r.waiting then r.state="reconnecting ("..op..")" end
        return status
    end
    if op=="stop" or op=="blocked" or op=="changed" then
        env.stop(op=="stop" and "window" or op)
        return "stopped"
    end
    if not r.confirmed then return "off" end
    local native=hl.plugin and hl.plugin.sober_afk
    if native and native.session_locked and native.session_locked() then return "paused" end
    if op=="check" and count==1 and w and w.pid==pid and not r.waiting then return status end
    if op=="retry" and w and w.pid==pid and count==1 and not r.waiting then
        local now=env.now()
        local why=env.pause(w)
        if not now or (why and why~="mouse locked") or not env.ready() then return "paused" end
        -- Allow the reconnect grace period to start under Shift Lock.
        -- The input gate still requires an unlocked and verified dialog.
        r.recovery="waiting"
        if env.canPrompt==false or r.promptSent then return "grace" end
        r.promptUntil=now+12000
        r.dialog=nil
        return "checking"
    end
    if op=="close" and w and w.pid==pid and count==1 and not r.waiting then
        local why=env.pause(w)
        if (why and why~="mouse locked") or not env.ready() then return "paused" end
        M.remember(r,w)
        r.closing=true
        env.park()
        hl.dispatch(hl.dsp.window.close({window="address:"..w.address}))
        return "closing"
    end
    if op=="reserve" and count==0 and r.waiting and reserve(r) then
        r.recovery="launching"
        return "reserved"
    end
    if op=="retire" and count==1 and r.waiting and r.rule and candidate.pid==pid and not w then
        local active=hl.get_active_window()
        if active and active.address==candidate.address then return "denied" end
        hl.dispatch(hl.dsp.window.close({window="address:"..candidate.address}))
        return "closing"
    end
    if (op=="attach" or op=="attachlost") and count==1 and r.waiting and r.rule and candidate.pid==pid then
        shape(r,candidate)
        M.unreserve(r)
        r.rejoins=(r.rejoins or 0)+1
        r.recovery=op=="attach" and "ready" or "waiting"
        r.closing=nil
        r.promptUntil,r.promptSent,r.dialog=nil,nil,nil
        env.resume(candidate)
        return "live "..candidate.pid
    end
    return "denied"
end
return M
