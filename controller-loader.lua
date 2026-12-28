local base,dir=...
local f=io.open(base.."runtime/version","r")
local version=f and f:read("l")
if f then f:close() end
-- Reuse an existing integrated controller if present.
if not soberHud and not soberRushStatus and version==hl.version() then
    local ok,err=pcall(function()
        assert(loadfile(dir.."controller.lua"))(dir)
    end)
    if not ok then hl.notification.create({text="Sober HUD: "..tostring(err),duration=6000}) end
end
