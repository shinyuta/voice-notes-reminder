--!nonstrict
-- What the service, the widget and the panel have in common.

local shared = {
  -- noctalia.state: what service.luau publishes
  NOTES = "notes",               -- the reminders and counts of `voice-notes watch`
  PLAYER = "player",             -- the recording being played; its "note" is empty for nothing
}

-- The voice-notes script: where install.sh puts it, else wherever PATH has it.
function shared.findHelper()
  local installed = noctalia.expandPath("~/.local/bin/voice-notes")
  if noctalia.fileExists(installed) or not noctalia.commandExists("voice-notes") then return installed end
  return "voice-notes"
end

-- The icon of a reminder and its colour. An overdue one has the alarm clock in place of its own.
function shared.reminderIcon(overdue, glyph, color)
  if overdue then return "alarm", "error" end
  return glyph, color
end

return shared
