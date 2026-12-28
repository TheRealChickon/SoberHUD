-- Session transitions only. No desktop API calls, files or live operations.
local recovery=dofile("src/recovery.lua")
local original={address="0x1",stable_id="one",pid=20,mapped=true}
local current,windows=original,{original}
local resumed,closed,parked,stopped=0,0,0,0
local pause=nil
hl={
    get_windows=function()return windows end,
    dsp={window={close=function(s)assert(s.window=="address:0x1");return s end}},
    dispatch=function()closed=closed+1 end,
}
local r={confirmed=true,waiting=false,beats=50,lease="test",pid=original.pid,rejoins=2}
local env={
    find=function()return current end,
    valid=function(w)return w.mapped end,
    now=function()return 1000 end,
    ready=function()return true end,
    pause=function()return pause end,
    park=function()parked=parked+1;r.waiting=true end,
    resume=function(w)assert(w==original);resumed=resumed+1;r.waiting=false end,
    stop=function()stopped=stopped+1 end,
}
local function send(op,pid)
    return recovery.pulse(r,op,pid or original.pid,env)
end
assert(send("poll")=="live 20" and r.beats==0)
current=nil;windows={};r.waiting=true
assert(send("waiting")=="missing")
assert(send("online")=="denied" and resumed==0)
local alternate={address="0x2",stable_id="two",pid=20,mapped=true}
windows={alternate}
assert(send("online")=="denied" and resumed==0)
windows={original};current=original
assert(send("online",99)=="denied" and resumed==0)
assert(send("online")=="live 20" and resumed==1 and not r.waiting and r.rejoins==2)
assert(send("online")=="live 20" and resumed==1)
assert(send("disconnected")=="live 20" and r.recovery=="waiting")
assert(send("online")=="live 20" and r.recovery=="ready")
windows={original,alternate}
assert(send("poll")=="many" and send("close")=="denied" and send("online")=="denied")
windows={original}
hl.plugin={sober_afk={session_locked=function()return true end}}
assert(send("retry")=="paused" and send("close")=="paused" and send("reserve")=="paused")
hl.plugin.sober_afk.session_locked=function()return false end
env.canPrompt=false
assert(send("retry")=="grace" and not r.promptUntil)
env.canPrompt=true
for _,reason in ipairs({"chat","locked","pointer","modifier","panel"}) do
    pause=reason
    assert(send("retry")=="paused" and send("close")=="paused")
end
assert(closed==0 and parked==0)
pause="mouse locked"
assert(send("retry")=="checking" and r.promptUntil==13000 and closed==0)
assert(send("close")=="closing" and r.closing and r.waiting and closed==1 and parked==1)
assert(send("closing")=="closing" and send("closing",21)=="denied" and closed==1)
assert(send("online")=="denied" and resumed==1)
assert(send("close")=="denied" and closed==1)
assert(send("changed")=="stopped" and stopped==1)
local unreserved=false
r.rule={set_enabled=function(_,on)unreserved=not on end}
windows={};current=nil
assert(send("release")=="missing" and unreserved and not r.rule)
windows={original}
r.rule={set_enabled=function()end}
assert(send("attachlost")=="live 20" and r.recovery=="waiting" and not r.waiting and not r.rule)
current=original
assert(send("online")=="live 20" and r.recovery=="ready")
print("PASS original-window remap, replacement refusal, lock-aware recovery, chat and session lock guards")
