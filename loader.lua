local base=os.getenv("HOME").."/.local/share/sober-hud/"
local function boot()
    hl.exec_cmd('bash "$HOME/.local/share/sober-hud/start"')
end
hl.on("hyprland.start",boot)
local file=io.open(base.."runtime/directory","r")
if file then
    local name=file:read("l")
    file:close()
    if name and name:match("^release%.[%w_-]+$") then
        local dir=base..name.."/"
        assert(loadfile(dir.."source/controller-loader.lua"))(base,dir)
    end
end
