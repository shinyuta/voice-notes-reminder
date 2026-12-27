--!nonstrict
-- Voice notes panel: a box to add a reminder, the reminders, a search over all notes and reminders, and
-- a view of one transcript, and above them the recording being played. Every action is a call to the voice-notes script;
-- the lists come back through service.luau's state.

local shared = require("./shared.luau")

local MAX_ROWS = 60              -- drawing is on a time budget
local TYPING_MS = 100            -- the search waits until nothing was typed for one or two of these
local IDLE_MS = 60000

local BIN = shared.findHelper()
local SILENT = { note = "", title = "", paused = false, position = 0, length = 0 }

local state = noctalia.state.get(shared.NOTES) or {}
local player = noctalia.state.get(shared.PLAYER) or SILENT
local tab = "reminders"          -- reminders | search
local query, asked = "", 0       -- the search box; number of the latest search
local typing = 0                 -- how many more ticks of update() to wait before searching
local found = { total = 0, results = {} }
local reading = nil              -- { note, text }: the transcript being shown
local editing = nil              -- { id, date, time, text }: the reminder being edited
local deleting = nil             -- id of the reminder, or name of the recording, whose delete awaits a yes
local deleted = nil              -- { text, record }: the reminder deleted last, to undo it
local showDone = false
local feedback = ""              -- an error, or
local info = ""                  -- what was understood of the reminder just saved
local draft, drafts = "", 0      -- the add box; a new number empties it

local render

local function call(args, done)
  local cmd = { BIN }
  for _, a in ipairs(args) do table.insert(cmd, a) end
  noctalia.runAsync(cmd, function(result)
    local ok = result ~= nil and result.exitCode == 0
    feedback = ok and "" or ((result and result.stderr or ""):gsub("^voice%-notes: ", ""):gsub("%s+$", ""))
    info = ""
    if not ok and feedback == "" then feedback = "voice-notes did not answer" end
    if done then done(ok, result and result.stdout or "") end
    render()
  end)
end

local function runSearch()
  asked += 1
  local mine = asked
  call({ "search", "--json", query }, function(ok, out)
    if mine ~= asked or not ok then return end      -- a newer search is on its way
    local good, data = pcall(noctalia.json.decode, out)
    if good and type(data) == "table" then found = data end
  end)
end

-- Each search starts a program that reads the transcripts: not one for every letter.
local function searchSoon()
  typing = 2
  noctalia.setUpdateInterval(TYPING_MS)
end

function update()
  if typing == 0 then return end
  typing -= 1
  if typing == 0 then
    noctalia.setUpdateInterval(IDLE_MS)
    runSearch()
  end
end

local function read(note)
  call({ "text", note }, function(ok, out)
    feedback = ""
    reading = { note = note, text = ok and out or "This recording has no transcript yet." }
  end)
end

local function iconButton(glyph, tooltip, onClick, variant)
  return ui.button({ glyph = glyph, tooltip = tooltip, variant = variant or "ghost", controlSize = "sm",
    onClick = onClick })
end

local function textButton(text, variant, onClick, glyph)
  return ui.button({ text = text, glyph = glyph, variant = variant, controlSize = "sm", onClick = onClick })
end

-- A question under a card, with the buttons that answer it, and Keep.
local function confirmDelete(question, buttons)
  local row = { ui.label({ text = question, fontSize = 12, flexGrow = 1 }) }
  for _, b in ipairs(buttons) do table.insert(row, b) end
  table.insert(row, textButton("Keep", "outline", function()
    deleting = nil
    render()
  end))
  return ui.row({ gap = 6, align = "center" }, row)
end

local function deleteButton(tooltip, id)
  return iconButton("trash", tooltip, function()
    deleting = id
    render()
  end)
end

local function transcriptButton(note)
  return iconButton("file-text", "Read the transcript", function() read(note) end)
end

-- Play, or pause and go on when it is this recording that is being played.
local function playButton(note)
  if player.note == note then
    return iconButton(player.paused and "player-play" or "player-pause", player.paused and "Go on" or "Pause",
      function() call({ "pause" }) end, "primary")
  end
  return iconButton("player-play", "Play the recording", function() call({ "play", note }) end)
end

local function clock(seconds)
  return string.format("%d:%02d", seconds // 60, seconds % 60)
end

local function card(key, children)
  return ui.column({ key = key, gap = 6, padding = 10, fill = "surface_container/0.45", radius = 10,
    align = "stretch" }, children)
end

local function playerCard()
  return card("player", { ui.row({ gap = 8, align = "center" }, {
    playButton(player.note),
    ui.column({ gap = 2, flexGrow = 1, align = "stretch" }, {
      ui.label({ text = `{player.paused and "Paused" or "Playing"} · {clock(player.position)} / {clock(player.length)}`,
        fontSize = 12, color = "primary" }),
      ui.label({ text = player.title, maxLines = 1, maxWidth = 450 }),
    }),
    iconButton("player-stop", "Stop", function() call({ "stop" }) end),
  }) })
end

local function hint(glyph, text)
  return ui.column({ key = "hint", align = "center", justify = "center", padding = 24, gap = 8, flexGrow = 1 }, {
    ui.glyph({ name = glyph, size = 36, color = "on_surface_variant" }),
    ui.label({ text = text, color = "on_surface_variant", textAlign = "center", maxLines = 3 }),
  })
end

local function deleteReminder(id, text, done)
  deleting = nil
  call({ "delete", id }, function(ok, out)
    if ok then deleted = { text = text, record = out } end
    if done then done() end
  end)
end

local function undoRow()
  return ui.row({ key = "undo", gap = 8, align = "center" }, {
    ui.label({ text = "Deleted: " .. deleted.text, maxLines = 1, flexGrow = 1, maxWidth = 480 }),
    textButton("Undo", "outline", function()
      call({ "restore", deleted.record }, function(ok)
        if not ok then return end
        deleted = nil
        if tab == "search" then runSearch() end
      end)
    end, "arrow-back-up"),
  })
end

local function startEdit(r)
  editing = { id = r.id, date = r.date_input, time = r.time_input, text = r.text }
end

local function saveEdit()
  local e = editing
  if e == nil then return end
  call({ "edit", e.id, e.date, e.time, e.text }, function(ok, out)
    if not ok then return end                       -- it stays open with the reason
    if editing == e then editing = nil end
    info = "Saved: " .. (out:gsub("%s+$", ""))
  end)
end

local function add()
  local words = draft
  if words:match("^%s*$") then return end
  call({ "remind", words }, function(ok, out)
    if not ok then return end                       -- the words stay in the box
    if draft == words then draft, drafts = "", drafts + 1 end
    info = "Added: " .. (out:gsub("%s+$", ""))
  end)
end

-- The types voice-notes tells apart (its KINDS), and the default one.
local KINDS = {
  exam = { text = "Exam", glyph = "school", color = "tertiary" },
  assignment = { text = "Assignment", glyph = "clipboard-text", color = "secondary" },
  game = { text = "Game", glyph = "trophy", color = "primary" },
  work = { text = "Work", glyph = "briefcase", color = "on_surface" },
  reminder = { text = "Reminder", glyph = "bell", color = "on_surface_variant" },
}

local function kindSign(kind, overdue)
  local glyph, color = shared.reminderIcon(overdue, kind.glyph, kind.color)
  return ui.row({ gap = 4, align = "center", paddingH = 7, paddingV = 1, radius = 7, fill = color .. "/0.16" }, {
    ui.glyph({ name = glyph, size = 12, color = color }),
    ui.label({ text = kind.text, fontSize = 11, fontWeight = "bold", color = color }),
  })
end

local function editCard(e)
  return card("edit-" .. e.id, {
    ui.row({ gap = 6, align = "center" }, {
      ui.input({ key = "date-" .. e.id, value = e.date, placeholder = "Date", width = 115,
        controlSize = "sm", focus = true, onChange = function(v) e.date = v end, onSubmit = saveEdit }),
      ui.input({ key = "time-" .. e.id, value = e.time, placeholder = "Add time", width = 195,
        controlSize = "sm", onChange = function(v) e.time = v end, onSubmit = saveEdit }),
      ui.input({ key = "text-" .. e.id, value = e.text, placeholder = "Remind me of", flexGrow = 1,
        controlSize = "sm", onChange = function(v) e.text = v end, onSubmit = saveEdit }),
    }),
    ui.row({ gap = 6 }, {
      textButton("Save", "primary", saveEdit, "check"),
      textButton("Cancel", "outline", function()
        editing, feedback = nil, ""
        render()
      end),
    }),
  })
end

-- Its type and when it is. Done ones keep their date; the others say how long, with the date on the pencil.
local function whenRow(r, color)
  local when = {}
  if KINDS[r.kind] ~= nil then table.insert(when, kindSign(KINDS[r.kind], r.overdue)) end
  if (r.hours or "") ~= "" and not r.done then          -- a done one's label has it
    table.insert(when, ui.label({ text = r.hours, fontSize = 12, color = "on_surface" }))
  end
  table.insert(when, ui.label({
    text = r.problem ~= "" and ("Needs fixing: " .. r.problem) or r.done and r.label
      or (r.snoozed or "") ~= "" and `{r.relative} · again at {r.snoozed}` or r.relative,
    fontSize = 12, maxLines = 2, maxWidth = r.overdue and 340 or 380, color = color }))
  return ui.row({ gap = 8, align = "center" }, when)
end

local function reminderCard(r, color)
  if editing ~= nil and editing.id == r.id then return editCard(editing) end
  local problem = r.problem ~= ""
  local buttons = {
    ui.button({ glyph = r.done and "square-check" or "square", tooltip = r.done and "Not done" or "Done",
      variant = "ghost", controlSize = "sm",
      onClick = function() call({ r.done and "undo" or "done", r.id }) end }),
    ui.column({ gap = 2, flexGrow = 1, align = "stretch" }, {
      ui.label({ text = r.text ~= "" and r.text or "(no text)", maxLines = 3, maxWidth = r.overdue and 340 or 380,
        color = r.done and "on_surface_variant" or "on_surface" }),
      whenRow(r, color),
    }),
    iconButton("pencil", problem and "Fix" or `Edit · {r.exact}`, function()
      startEdit(r)
      deleting, feedback = nil, ""
      render()
    end, problem and "primary" or nil),
  }
  if r.overdue then
    table.insert(buttons, iconButton("alarm-snooze", "Notify again in 10 minutes", function() call({ "snooze", r.id }) end))
  end
  if r.note ~= "" then                              -- not a typed one
    table.insert(buttons, transcriptButton(r.note))
    table.insert(buttons, playButton(r.note))
  end
  table.insert(buttons, deleteButton("Delete the reminder", r.id))
  local rows = { ui.row({ gap = 8, align = "center" }, buttons) }
  if deleting == r.id then
    table.insert(rows, confirmDelete(
      r.note ~= "" and "Delete this reminder? The recording is kept." or "Delete this reminder?",
      { textButton("Delete", "destructive", function() deleteReminder(r.id, r.text) end) }))
  end
  return card("r-" .. r.id, rows)
end

local function heading(text, color)
  return ui.label({ key = "h-" .. text, text = text, fontWeight = "bold", fontSize = 12,
    color = color or "on_surface_variant" })
end

local function reminderList()
  local rows, titled = {}, ""
  local function section(title, list, color)
    if #(list or {}) == 0 then return end
    if title ~= titled then table.insert(rows, heading(title, color)) end      -- once for all of Later
    titled = title
    for i, r in ipairs(list) do
      if i > MAX_ROWS then break end
      table.insert(rows, reminderCard(r, color or "primary"))
    end
  end
  section("Needs fixing", state.fix, "error")
  section("Overdue", state.overdue, "error")
  for i, group in ipairs(state.groups or {}) do
    if #rows > 0 then table.insert(rows, ui.separator({ key = "line-" .. i })) end
    section(group.title, group.rows)
  end
  if #rows == 0 then
    table.insert(rows, hint("bell", 'No reminders. Type one above, or record one by saying\n"reminder for tomorrow at 8:30, call the dentist".'))
  end
  if #(state.done or {}) > 0 then
    table.insert(rows, ui.button({ key = "toggle-done", variant = "ghost", controlSize = "sm",
      text = showDone and "Hide done" or `Show done ({#state.done})`, onClick = function()
        showDone = not showDone
        render()
      end }))
    if showDone then section("Done", state.done, "on_surface_variant") end
  end
  return rows
end

local STATES = { pending = "Transcribing…", missing = "Not transcribed yet", failed = "Transcription failed",
  silent = "No speech" }

-- Delete, and what it asks first. A recording goes to the trash with its transcript.
local function askDelete(r)
  local function button(text, action) return textButton(text, "destructive", action) end
  local function deleteRecording(done)
    deleting = nil
    call({ "delete-recording", r.note }, done)
  end
  if r.kind ~= "reminder" then
    return confirmDelete("Move this recording to the trash?", { button("Delete", function() deleteRecording(runSearch) end) })
  end
  local function reminderOnly() deleteReminder(r.id, r.snippet, runSearch) end
  if r.note == "" then return confirmDelete("Delete this reminder?", { button("Delete", reminderOnly) }) end
  return confirmDelete("Delete this reminder?", {
    button("Reminder only", reminderOnly),
    button("Recording too", function()
      deleteRecording(function(ok) if ok then reminderOnly() else runSearch() end end)
    end),
  })
end

local function resultCard(r)
  local head = r.when
  local glyph, glyphColor = "microphone", "on_surface_variant"
  if r.kind == "reminder" then glyph, glyphColor = shared.reminderIcon(r.overdue, "bell", "primary") end
  if r.kind == "reminder" then head = `Reminder · {r.when}` .. (r.done and " · done" or r.overdue and " · overdue" or "") end
  local body = r.snippet
  if r.state ~= "done" then
    body = STATES[r.state] or r.state
    if r.state == "failed" and r.snippet ~= "" then body = `{body}: {r.snippet}` end
  end
  local buttons = {
    ui.glyph({ name = glyph, size = 16, color = glyphColor }),
    ui.column({ gap = 2, flexGrow = 1, align = "stretch" }, {
      ui.label({ text = head, fontSize = 12, color = "on_surface_variant" }),
      ui.label({ text = body, maxLines = 3, maxWidth = 450,
        color = (r.state == "failed" or r.state == "silent") and "error" or "on_surface" }),
    }),
  }
  local typed, id = r.note == "", r.id or r.note
  if typed then
    -- nothing to read or play
  elseif r.state == "done" then
    table.insert(buttons, transcriptButton(r.note))
  elseif r.state ~= "pending" then
    table.insert(buttons, iconButton("refresh", r.state == "missing" and "Transcribe" or "Try again", function()
      call({ "retry", r.note })
    end))
  end
  if not typed then table.insert(buttons, playButton(r.note)) end
  if r.state ~= "pending" then
    table.insert(buttons, deleteButton(r.kind == "reminder" and "Delete the reminder" or "Delete the recording", id))
  end
  local rows = { ui.row({ gap = 8, align = "center" }, buttons) }
  if deleting == id then table.insert(rows, askDelete(r)) end
  return card(`n-{r.kind}-{id}`, rows)
end

local function searchList()
  local rows = {}
  if (state.missing or 0) > 0 then
    table.insert(rows, card("missing", { ui.row({ gap = 8, align = "center" }, {
      ui.label({ text = `{state.missing} recording{state.missing == 1 and "" or "s"} without a transcript`,
        flexGrow = 1 }),
      textButton("Transcribe", "primary", function() call({ "transcribe-missing" }) end, "file-text"),
    }) }))
  end
  for i, r in ipairs(found.results or {}) do
    if i > MAX_ROWS then break end
    table.insert(rows, resultCard(r))
  end
  if (found.total or 0) > MAX_ROWS then
    table.insert(rows, ui.label({ key = "more", text = `{found.total - MAX_ROWS} more; type more words to narrow it down`,
      color = "on_surface_variant", fontSize = 12 }))
  elseif (found.total or 0) == 0 then
    table.insert(rows, hint("search", query == "" and "No recordings or reminders yet." or `Nothing found for "{query}".`))
  end
  return rows
end

local function tabButton(text, id)
  return ui.button({ text = text, variant = tab == id and "primary" or "ghost", selected = tab == id,
    onClick = function()
      tab, feedback, info = id, "", ""
      if id == "search" then runSearch() end
      render()
    end })
end

-- Each view: what stays at the top, and the list below it.

local function transcriptView()
  local note = reading.note
  return { ui.row({ gap = 8, align = "center" }, {
    iconButton("arrow-left", "Back", function()
      reading = nil
      render()
    end),
    ui.label({ text = note, fontWeight = "bold", flexGrow = 1, maxLines = 1 }),
    playButton(note),
    textButton("Open file", "outline", function() call({ "open", note }) end, "external-link"),
  }) }, { ui.label({ key = "text", text = reading.text, maxWidth = 590, maxLines = 400 }) }
end

local function tabBar()
  return ui.row({ gap = 4, align = "center" }, {
    tabButton("Reminders", "reminders"),
    tabButton("Search", "search"),
    ui.spacer({ flexGrow = 1 }),
    ui.label({ text = (state.pending or 0) > 0 and `Transcribing {state.pending}…` or "", fontSize = 12,
      color = "primary" }),
    ui.button({ glyph = "close", onClick = "onClose" }),
  })
end

local function searchView()
  return { tabBar(), ui.input({ key = "query", value = query, placeholder = "Search notes and reminders",
    focus = true, onChange = function(v)
      query = v
      searchSoon()
    end }) }, searchList()
end

local function remindersView()
  return { tabBar(), ui.row({ key = "add", gap = 6, align = "center" }, {
    ui.input({ key = `new-{drafts}`, value = draft, placeholder = "call mom tomorrow at 8:30", flexGrow = 1,
      focus = editing == nil, onChange = function(v) draft = v end, onSubmit = add }),
    ui.button({ text = "Add", glyph = "plus", variant = "primary", onClick = add }),
  }) }, reminderList()
end

render = function()
  local view = reading ~= nil and transcriptView or tab == "search" and searchView or remindersView
  local children, list = view()
  if player.note ~= "" then table.insert(children, playerCard()) end
  if deleted ~= nil and reading == nil then table.insert(children, undoRow()) end
  local err = (state.error or "") ~= "" and state.error or feedback
  if err ~= "" then
    table.insert(children, ui.label({ key = "error", text = err, color = "error", maxLines = 3, maxWidth = 600 }))
  end
  if err == "" and info ~= "" and reading == nil then
    table.insert(children, ui.label({ key = "info", text = info, color = "primary", maxLines = 3, maxWidth = 600 }))
  end
  table.insert(children, ui.scroll({ key = "list-" .. (reading and "text" or tab), flexGrow = 1, gap = 8,
    align = "stretch" }, list))
  panel.render(ui.column({ flexGrow = 1, gap = 10, align = "stretch" }, children))
end

noctalia.state.watch(shared.NOTES, function(value)
  if type(value) ~= "table" then return end
  state = value
  if tab == "search" then runSearch() end
  render()
end)

noctalia.state.watch(shared.PLAYER, function(value)
  player = type(value) == "table" and value or SILENT
  render()
end)

-- context: nothing (as it was left), "search", "reminders", "show:NOTE" or "fix:NOTE"
function onOpen(context)
  state = noctalia.state.get(shared.NOTES) or state
  player = noctalia.state.get(shared.PLAYER) or SILENT
  reading, editing, deleting, deleted, feedback, info = nil, nil, nil, nil, "", ""
  local what, note = tostring(context or ""):match("^(%a+):?(.*)$")
  if what == "search" then
    tab = "search"
  elseif what == "reminders" then
    tab = "reminders"
  elseif what == "show" then
    read(note)
  elseif what == "fix" then
    tab = "reminders"
    for _, r in ipairs(state.fix or {}) do
      if r.note == note then
        startEdit(r)
        break
      end
    end
  end
  if tab == "search" then runSearch() end
  render()
end

function onClose() panel.close() end
