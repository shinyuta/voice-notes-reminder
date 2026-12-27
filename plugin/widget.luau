--!nonstrict
-- The next reminder: bell, time left ("3D", "5H", "45M"), text. While any are overdue, an alarm clock and
-- their number are in place of the bell; with nothing coming up the oldest overdue
-- one is shown instead, and with no reminders at all only a quiet bell. Ones that need
-- fixing show as a count in front.
-- None means all day today (voice-notes' bar_label); the tooltip has the dates. Text
-- longer than SHOWN letters scrolls, the time left stays put. While a recording
-- is played there is a sign for that in front. Click: the panel.

local shared = require("./shared.luau")

local STATE_KEY = "notes"
local PLAYER_KEY = "player"
local PANEL_ID = "local/voice-notes:panel"
local MAX_CHARS = 30            -- of a reminder in the tooltip
local SHOWN = 18                -- letters of the reminder's text on the bar
local LETTER = 9                -- its width in pixels, for the size of the scrolling part
local GAP = "   •   "           -- between the end and the start
local STEP_MS = 25              -- scrolling: one pixel per step. Text is drawn on whole
                                -- pixels, so a bigger step or a finer one is uneven
local PAUSE_MS = 2500           -- wait at the start of each round
local IDLE_MS = 60000           -- nothing scrolls: wake rarely

local state = nil
local player = nil              -- what is being played
local scrolled, x = "", 0       -- the text being scrolled, and how far in pixels
local scrolling = false
local interval = nil

local function every(ms)
  if ms ~= interval then
    interval = ms
    noctalia.setUpdateInterval(ms)
  end
end

local function short(text)
  local n = utf8.len(text)
  if n == nil or n <= MAX_CHARS then return text end
  local cut = text:sub(1, utf8.offset(text, MAX_CHARS) - 1)
  return (cut:gsub("[%s%p]+$", "")) .. "…"
end

-- Two copies of the text, moved under a window of fixed width. The first one's box
-- sets the length of a round, so the second is exactly where the first began.
local function scroller(text, color)
  scrolling = true
  if text ~= scrolled then scrolled, x, interval = text, 0, nil end   -- and a full pause
  local function copy(key, width)
    return ui.row({ key = key, width = width, align = "center" },
      { ui.label({ text = (text .. GAP):gsub(" ", "\u{a0}"), color = color, maxLines = 1 }) })
  end
  local round = utf8.len(text .. GAP) * LETTER
  if x >= round then x = 0 end
  return ui.row({ key = "window", width = SHOWN * LETTER, clip = true, align = "center" }, {
    ui.row({ key = "moving", gap = 0, align = "center", translateX = -x }, { copy("a", round), copy("b", round) }),
  })
end

local function draw()
  if state == nil then
    barWidget.render(ui.glyph({ name = "bell", color = "on_surface_variant" }))
    return
  end
  if (state.error or "") ~= "" then
    barWidget.render(ui.glyph({ name = "alert-triangle", color = "error" }))
    return
  end
  local overdue, fix, nxt = state.overdue or {}, state.fix or {}, state.next
  local vertical = barWidget.isVertical()
  local children = {}
  local function count(glyph, color, n)
    table.insert(children, ui.glyph({ name = glyph, color = color }))
    if n ~= nil then
      table.insert(children, ui.label({ text = tostring(n), color = color, maxLines = 1 }))
    end
  end
  local function reminder(color, r, more)
    if vertical then return end
    local before = r.bar ~= "" and r.bar .. " · " or ""
    local after = more > 0 and `  +{more}` or ""
    if (utf8.len(r.text) or 0) <= SHOWN then
      table.insert(children, ui.label({ text = before .. r.text .. after, color = color, maxLines = 1 }))
      return
    end
    -- no-break spaces: others are dropped at the end of a label
    local parts = {}
    if before ~= "" then
      table.insert(parts, ui.label({ key = "when", text = before:gsub(" ", "\u{a0}"), color = color, maxLines = 1 }))
    end
    table.insert(parts, scroller(r.text, color))
    if after ~= "" then
      table.insert(parts, ui.label({ key = "more", text = after:gsub(" ", "\u{a0}"), color = color, maxLines = 1 }))
    end
    table.insert(children, ui.row({ key = "reminder", gap = 0, align = "center" }, parts))
  end

  if player ~= nil and player.note ~= "" then
    count(player.paused and "player-pause" or "player-play", "primary")
  end
  if #fix > 0 then
    count("alert-triangle", "error", #fix)
  end
  local color = nxt == nil and "on_surface_variant" or nxt.today and "primary" or "on_surface"
  local glyph, glyphColor = shared.reminderIcon(#overdue > 0, "bell", color)
  if nxt ~= nil then
    count(glyph, glyphColor, #overdue > 0 and #overdue or nil)
    reminder(color, nxt, state.more or 0)
  elseif #overdue > 0 then
    count(glyph, glyphColor)
    reminder(glyphColor, overdue[1], #overdue - 1)
  elseif #fix == 0 then
    count(glyph, glyphColor)
  end

  barWidget.render((vertical and ui.column or ui.row)({ gap = 6, align = "center" }, children))
end

local function tooltip()
  if state == nil then return end
  if (state.error or "") ~= "" then
    barWidget.setTooltip({ { key = "Voice notes", value = state.error } })
    return
  end
  local overdue, fix, tip = state.overdue or {}, state.fix or {}, {}
  if player ~= nil and player.note ~= "" then
    table.insert(tip, { key = player.paused and "Paused" or "Playing", value = short(player.title) })
  end
  for i, r in ipairs(state.coming or {}) do
    if i > 5 then
      table.insert(tip, { key = "", value = `{#state.coming - 5} more` })
      break
    end
    table.insert(tip, { key = r.tip ~= "" and r.tip or "All day", value = short(r.text) })
  end
  if #overdue > 0 then table.insert(tip, { key = "Overdue", value = tostring(#overdue) }) end
  if #fix > 0 then table.insert(tip, { key = "Need fixing", value = tostring(#fix) }) end
  if (state.pending or 0) > 0 then table.insert(tip, { key = "Transcribing", value = tostring(state.pending) }) end
  if #tip == 0 then table.insert(tip, { key = "Reminders", value = "none" }) end
  barWidget.setTooltip(tip)
end

local function render()
  scrolling = false
  draw()
  if not scrolling then scrolled = "" end
  every(not scrolling and IDLE_MS or x == 0 and PAUSE_MS or STEP_MS)
end

function update()
  if scrolling then
    x += 1
    render()
  end
end

function onClick()
  noctalia.togglePanel(PANEL_ID)
end

noctalia.state.watch(STATE_KEY, function(value)
  if type(value) == "table" then
    state = value
    render()
    tooltip()
  end
end)

noctalia.state.watch(PLAYER_KEY, function(value)
  local old = player
  player = value
  -- not for every second that passes
  if old == nil or value == nil or old.note ~= value.note or old.paused ~= value.paused then
    render()
    tooltip()
  end
end)

state = noctalia.state.get(STATE_KEY)
player = noctalia.state.get(PLAYER_KEY)
render()
tooltip()
