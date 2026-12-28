local M={}
function M.new()
    return {hits=0, sent=0, background=0, resets=0, tries=0, frames=0, state="starting"}
end
function M.pause(s,reason)
    s.hits=0
    s.coolSince=nil
    s.state=reason
end
return M
