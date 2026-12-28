local win={class="org.vinegarhq.Sober",initial_class="org.vinegarhq.Sober",pid=123,address="0x1",mapped=true,stable_id="123"}
local obj={set_enabled=function()end}
local scan,lease
hl={plugin={load=function()end,sober_rush={start_hover=function()end,cancel=function()end}},
    bind=function()return obj end,on=function()end,window_rule=function()return obj end,
    get_windows=function()return {win} end,get_window=function()return win end,get_active_window=function()return win end,
    timer=function(f,o) if o.type=="oneshot" then scan=f end;return obj end,
    exec_cmd=function(cmd)lease=cmd:match("watch (%x+)$")end}
local real=dofile
local armed=false
local mode="waiting"
function dofile(path)
    if path=="src/afk.lua" then
        function soberAfkStatus()return armed and "on "..mode or "off idle" end
        function soberAfkStart()armed=true;return "on waiting" end
        function soberAfkStop()armed=false end
        return
    end
    return real(path)
end
assert(os.getenv("HUD_TEST_HOME")==os.getenv("HOME") and os.getenv("HOME"):match("^/tmp/"))
local function init()
    assert(loadfile("src/controller.lua"))("src/")
    scan()
    assert(soberKeepPulse(lease,"online",123)=="live 123")
end
init()
assert(soberHud("0x1","read")=="On On")
assert(soberHud("0x1","afk",124)=="unavailable" and armed)
mode="chat"
assert(soberHud("0x1","read",123)=="Paused On")
mode="held"
assert(soberHud("0x1","read",123)=="On On")
mode="waiting"
assert(soberHud("0x1","afk")=="Off On" and not armed)
soberKeepPulse(lease,"online",123)
assert(not armed)
assert(soberHud("0x1","rejoin")=="Off Off")
assert(soberKeepPulse(lease,"check",123)=="paused")
assert(soberKeepPulse(lease,"retry",123)=="paused")
assert(soberKeepPulse(lease,"close",123)=="paused")
assert(soberHud("0x1","afk")=="On Off" and armed)
armed=false
init()
assert(soberHud("0x1","read")=="On Off" and armed)
assert(soberHud("0x1","rejoin")=="On On")
assert(soberKeepPulse(lease,"waiting",123)=="live 123" and not armed)
assert(soberHud("0x1","read")=="Waiting Waiting")
assert(soberHud("0x1","rejoin")=="Waiting Off")
assert(soberKeepPulse(lease,"close",123)=="paused")
assert(soberKeepPulse(lease,"online",123)=="live 123" and armed)
print("PASS independent toggles, saved preferences, disabled reconnect gate")
