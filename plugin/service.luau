--!nonstrict
-- Runs `voice-notes watch` and publishes its state to the widget and panel. What
-- is being played comes on lines of its own, about once a second. The same
-- process gives the notification when a reminder's time comes.
-- It prints the full state on start, so nothing is lost over a bar or plugin
-- reload. runStream has no exit callback, so a shell loop restarts it if it
-- ever exits (and stops once Noctalia, its parent, is gone).

local shared = require("./shared.luau")

local HELPER = shared.findHelper()

local function onLine(line)
  local ok, st = pcall(noctalia.json.decode, line)
  if ok and type(st) == "table" then
    if st.player ~= nil then
      noctalia.state.set(shared.PLAYER, st.player)
    else
      noctalia.state.set(shared.NOTES, st)
    end
  end
end

local loop = 'P=$PPID; while kill -0 "$P" 2>/dev/null; do "' .. HELPER .. '" watch; sleep 2; done'
if not noctalia.runStream(loop, onLine) then
  noctalia.log("voice-notes: could not start " .. HELPER)
end
