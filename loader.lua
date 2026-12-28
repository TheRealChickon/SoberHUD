local base=os.getenv("HOME").."/.local/share/sober-hud/"
local function boot()
    hl.exec_cmd('bash "$HOME/.local/share/sober-hud/start"')
end
hl.on("hyprland.start",boot)
local f=io.open(base.."runtime/version","r")
local version=f and f:read("l")
if f then f:close() end
-- Reuse an existing integrated controller if present.
if not soberHud and not soberRushStatus and version==hl.version() then
    local ok,err=pcall(function()
        assert(loadfile(base.."runtime/controller.lua"))(base.."runtime/")
    end)
    if not ok then hl.notification.create({text="Sober HUD: "..tostring(err),duration=6000}) end
end
