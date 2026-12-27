-- A stand-in for the parts of Noctalia that the plugin uses, for test_plugin.py.
-- Runs a script against one entry (widget.luau, panel.luau) and prints what the script shows.
-- The files come here as plain Lua: see to_lua() in test_plugin.py.

local dir, entry, script = arg[1], arg[2], arg[3]
local values, watchers, modules = {}, {}, {}

-- Every ui.* call gives a table with what it was called with.
ui = setmetatable({}, { __index = function(_, kind)
  return function(props, children) return { kind = kind, props = props or {}, children = children or {} } end
end })

calls, replies = {}, {}         -- the commands that were run, and what to answer by their first argument
tree, tip, toggled, interval = nil, nil, nil, nil
vertical = false

local function shown(t) tree = t end
barWidget = { render = shown, isVertical = function() return vertical end, setTooltip = function(t) tip = t end }
panel = { render = shown, close = function() end }

noctalia = {
  expandPath = function(path) return (path:gsub("^~", "/home/you")) end,
  fileExists = function() return true end,
  commandExists = function() return true end,
  setUpdateInterval = function(ms) interval = ms end,
  togglePanel = function(id) toggled = id end,
  log = function() end,
  json = { decode = function(value) return value end },         -- replies are tables already
  runAsync = function(cmd, done)
    table.insert(calls, table.concat(cmd, " ", 2))
    done({ exitCode = 0, stdout = replies[cmd[2]] or "", stderr = "" })
  end,
  state = {
    get = function(key) return values[key] end,
    set = function(key, value)
      values[key] = value
      if watchers[key] then watchers[key](value) end
    end,
    watch = function(key, callback) watchers[key] = callback end,
  },
}

function require(path)
  if modules[path] == nil then modules[path] = dofile(dir .. "/" .. path) end
  return modules[path]
end

function set(key, value) noctalia.state.set(key, value) end

-- Every node of a kind in what is shown, in order.
function all(kind, node, out)
  node, out = node or tree, out or {}
  if node.kind == kind then table.insert(out, node) end
  for _, child in ipairs(node.children) do all(kind, child, out) end
  return out
end

function icons()
  local out = {}
  for _, g in ipairs(all("glyph")) do table.insert(out, g.props.name .. ":" .. g.props.color) end
  return table.concat(out, " ")
end

function words()
  local out = {}
  for _, l in ipairs(all("label")) do table.insert(out, (l.props.text:gsub("\u{a0}", " "))) end
  return table.concat(out, "|")
end

-- Click the button with this tooltip or text.
function click(name)
  for _, b in ipairs(all("button")) do
    if b.props.tooltip == name or b.props.text == name then return b.props.onClick() end
  end
  error("there is no button " .. name)
end

-- Everything in a value, in a fixed order, to compare two of them.
function dump(value)
  if type(value) == "function" then return "function" end
  if type(value) ~= "table" then return string.format("%q", value) end
  local keys, out = {}, {}
  for k in pairs(value) do table.insert(keys, k) end
  table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
  for _, k in ipairs(keys) do table.insert(out, tostring(k) .. "=" .. dump(value[k])) end
  return "{" .. table.concat(out, ",") .. "}"
end

dofile(dir .. "/" .. entry)
dofile(script)
