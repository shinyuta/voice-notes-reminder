--!nonstrict
-- What the widget and the panel have in common.

local shared = {}

-- The icon of a reminder and its colour. An overdue one has the alarm clock in place of its own.
function shared.reminderIcon(overdue, glyph, color)
  if overdue then return "alarm", "error" end
  return glyph, color
end

return shared
