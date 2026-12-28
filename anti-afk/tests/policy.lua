local w = {class="org.vinegarhq.Sober",initial_class="org.vinegarhq.Sober",mapped=true,xwayland=false,
    pid=1212,stable_id="18000000",address="0xdeadbeef"}
local active = w
local hooks,bindings = {},{}
local timer,armCount,pollCount,stopCount=nil,0,0,0
local nextState = "waiting"
local nextWait = 60000
local native = {}
function native.arm(address,pid)
    assert(address==tonumber(w.address) and pid==w.pid)
    armCount = armCount+1
    return "ok",60000
end
function native.stop() stopCount=stopCount+1;return "off" end
function native.poll(address,pid,chat)
    assert(address==tonumber(w.address) and pid==w.pid)
    pollCount=pollCount+1
    if nextState=="throw" then error("missing plugin") end
    return chat and "chat" or nextState,nextWait
end
local function enabled(self,value) self.enabled=value end
hl={
    get_window=function(sel) if sel=="address:"..w.address then return w end end,
    get_active_window=function()return active end,
    bind=function(k,cb,opt)
        assert(opt.non_consuming and opt.transparent and opt.ignore_mods)
        bindings[k]={fn=cb,set_enabled=enabled}
        return bindings[k]
    end,
    on=function(event,fn) hooks[event]=fn end,
    timer=function(fn,opt)
        assert(not timer and opt.type=="repeat" and opt.timeout==500)
        timer={enabled=true,set_enabled=enabled,fn=fn}
        return timer
    end,
    plugin={sober_afk=native}
}
local ready=true
function soberPanelsReady()return ready end
dofile("src/afk.lua")
local function start()return soberAfkStart(w.address,w.stable_id,w.pid)end
local function status(prefix)
    local s=soberAfkStatus()
    assert(s:sub(1,#prefix)==prefix,s)
end
status("off idle")
assert(timer==nil and armCount==0 and pollCount==0)
assert(soberAfkStart()=="refused window")
assert(soberAfkStart("class:.*",w.stable_id,w.pid)=="refused window")
assert(soberAfkStart(w.address,18000000,w.pid)=="refused window")
assert(soberAfkStart(w.address,"18000001",w.pid)=="refused window")
assert(soberAfkStart(w.address,w.stable_id,w.pid+1)=="refused window")
for k,v in pairs({mapped=false,xwayland=true,initial_class="other",class="other"}) do
    local old=w[k];w[k]=v
    assert(start()=="refused window");w[k]=old
end
ready=false
assert(start()=="refused panel")
ready=true
hl.plugin.sober_afk=nil
assert(start()=="refused plugin" and armCount==0)
hl.plugin.sober_afk=native
assert(start()=="refused plugin" and armCount==0)
function native.complete() error("unexpected asynchronous request") end
bindings.slash.fn()
start()
status("on chat")
assert(timer.enabled and armCount==1 and pollCount==1)
start()
assert(armCount==1 and pollCount==1)
assert(soberAfkStart("0xbbb","123",47)=="refused armed")
assert(soberAfkStop("0xbbb","123",47)=="refused target")
assert(soberAfkStatus("0xbbb","123",47)=="refused target")
assert(soberAfkStatus(w.address,w.stable_id,w.pid)==soberAfkStatus())
active=nil; hooks["window.active"]()
assert(not bindings.slash.enabled)
timer.fn(); status("on chat")
active=w; hooks["window.active"]()
bindings.Return.fn(); timer.fn(); status("on waiting")
nextState="text";timer.fn();status("on chat")
nextState="sent";timer.fn();status("on chat")
bindings.Escape.fn();timer.fn()
nextState="background";timer.fn()
assert(soberAfkStatus():find("sent=2 background=1",1,true))
for _,value in ipairs({"held","busy","mouse-locked","geometry"}) do
    nextState=value;timer.fn();status("on "..value)
end
for _,k in ipairs({"stable_id","pid","address","class","initial_class","mapped","xwayland"}) do
    start()
    local old=w[k];w[k]="changed"
    local before=pollCount
    timer.fn();status("off window")
    assert(pollCount==before and not timer.enabled)
    w[k]=old
end
nextState="waiting";start()
hooks["window.close"]({stable_id="other"});status("on waiting")
hooks["window.close"](w);status("off window")
start();ready=false;timer.fn();status("off panel");ready=true
start();hl.plugin.sober_afk=nil;timer.fn();status("off plugin");hl.plugin.sober_afk=native
for _,value in ipairs({"locked","pointer","window","throw","other"}) do
    nextState=value;start();status("off ");assert(not timer.enabled)
end
nextState="sent";nextWait=-1;start();status("off plugin")
nextWait=60000;nextState="waiting";start();hooks["config.unload"]();status("off reload")
start();assert(soberAfkStop(w.address,w.stable_id,w.pid)=="off manual")
local before=pollCount
timer.fn();assert(before==pollCount and not timer.enabled)
print("PASS Lua target pin, default off, idempotency, stale stop, chat latch, key passthrough, reload, panel and plugin faults")

-- Exercise receipt handling independently of the compositor timer.
w.size={x=2560,y=1331}
local phase,worker,guard,clicked="idle","off idle","v3 off idle","off"
local selected,requests=nil,0
local nextTicket=0
local receipt,failQueue,cancels="pending",false,0
local sent,failed=0,0
local alternate=true
function soberRushStatus() return worker end
function soberGuardStatus() return guard end
function soberStatus() return clicked end
hl.plugin.sober_rush={
    status=function()return phase end,
    tap=function()error("anti-AFK must use its hover-only entry point")end,
    start_hover=function(address,width,height,right)
        assert(address==tonumber(w.address) and width==2560 and height==1331)
        assert(right==alternate)
        requests=requests+1
        if failQueue then return "busy" end
        nextTicket=nextTicket+1
        return nextTicket
    end,
    hover_result=function(address,ticket,cancel)
        assert(address==tonumber(w.address) and ticket==nextTicket)
        if cancel and receipt=="pending" then cancels=cancels+1;receipt="cancelled" end
        return receipt
    end
}
function native.poll(address,pid,chat,route)
    selected=route
    if chat then return "chat",60000 end
    return ({[0]="sent",[1]="timed",[2]="rush"})[route],0
end
function native.complete(address,pid,ok)
    assert(address==tonumber(w.address) and pid==w.pid)
    if ok then
        sent=sent+1
        alternate=not alternate
        return "background",180000
    end
    failed=failed+1
    return "retry",2000
end
start();status("on pending")
assert(selected==1 and requests==1 and soberAfkStatus():find("sent=0 background=0",1,true))
-- A different hover can finish before this timer reads its own result.
phase="hovered";timer.fn();status("on pending")
assert(requests==1 and sent==0)
receipt="cancelled";timer.fn();status("on retry")
assert(failed==1 and sent==0 and soberAfkStatus():find("sent=0 background=0 retries=1",1,true))
failQueue=true; timer.fn(); status("on retry")
assert(requests==2 and failed==2 and sent==0)
failQueue=false; receipt="pending";timer.fn();status("on pending")
receipt="hovered";phase="down";timer.fn();status("on background")
assert(sent==1 and requests==3 and soberAfkStatus():find("sent=1 background=1 retries=2",1,true))
for _,stage in ipairs({"start","aim","down","released","unknown"}) do
    phase=stage; timer.fn(); status("on rush")
    assert(selected==2 and requests==3)
end
phase="done";worker="on checking free size=2560x1331"
timer.fn();status("on rush");assert(selected==2 and requests==3)
phase="hovered";worker="on cooldown size=2560x1331"
receipt="pending";timer.fn();status("on pending")
for i=1,3 do timer.fn();status("on pending") end
timer.fn();status("on retry")
assert(cancels==1 and sent==1 and failed==3)
receipt="missing";timer.fn();status("on pending");timer.fn();status("on retry")
assert(sent==1 and failed==4)
receipt="hovered";timer.fn();status("on pending");timer.fn();status("on background")
assert(sent==2 and requests==6)
guard="v3 frames=200";timer.fn();status("on sent");assert(selected==0 and requests==6)
guard="v3 off manual";clicked=w.address;timer.fn();status("on sent");assert(selected==0 and requests==6)
clicked="off";receipt="pending";timer.fn();status("on pending")
bindings.slash.fn();status("on chat");assert(cancels==2)
timer.fn();status("on retry");timer.fn();status("on chat")
bindings.Return.fn();receipt="pending";timer.fn();status("on pending")
soberAfkStop();status("off manual");assert(cancels==3)
alternate=true;receipt="pending";start();status("on pending")
hl.plugin.sober_rush=nil;timer.fn();status("off plugin")
print("PASS tagged completion, cancellation, timeout, lost receipt, retry, stop, chat and shared input")
