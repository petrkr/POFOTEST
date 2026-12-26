-- POFOTEST command server (-autoboot_script).
--
-- Replaces MAME's `-console` stdin protocol, whose console plugin
-- intermittently drops a line ("return value must be string") and leaves
-- the caller waiting forever.
--
-- Protocol, all files in $MAMECTL_DIR:
--   cmd_<n>.lua  Lua chunk written by the client (write tmp + rename, so a
--                partial file is never seen); run once, in order.
--   next         next expected <n>; rewritten before each chunk runs, so a
--                client attaching later (or this script re-run after a
--                soft reset) continues the sequence.
--   out          everything chunks print(), appended line by line; the
--                client tails it and waits for its completion marker.
local dir = os.getenv("MAMECTL_DIR")
local hdir = debug.getinfo(1, "S").source:match("@(.*/)")
local h = dofile(hdir .. "helpers.lua")

local function write_atomic(name, text)
  local f = io.open(dir .. "/" .. name .. ".tmp", "wb")
  f:write(text)
  f:close()
  os.rename(dir .. "/" .. name .. ".tmp", dir .. "/" .. name)
end

local out = io.open(dir .. "/out", "ab")
local function emit(...)
  local parts = {}
  for i = 1, select("#", ...) do parts[#parts + 1] = tostring(select(i, ...)) end
  out:write(table.concat(parts, "\t") .. "\n")
  out:flush()
end

-- chunks see the helpers as global `h`; print() goes to `out`
local env = setmetatable({ h = h, print = emit }, { __index = _G })

local seq = 1
do
  local f = io.open(dir .. "/next", "rb")
  if f then
    seq = tonumber(f:read("a")) or 1
    f:close()
  end
end

local busy = false
emu.register_periodic(function()
  if busy then return end
  local name = dir .. "/cmd_" .. seq .. ".lua"
  local f = io.open(name, "rb")
  if not f then return end
  local code = f:read("a")
  f:close()
  os.remove(name)
  seq = seq + 1
  write_atomic("next", tostring(seq))
  busy = true
  local fn, err = load(code, "=cmd", "t", env)
  if not fn then
    emit("MAMECTL_ERROR: " .. tostring(err))
  else
    local ok, e = pcall(fn)
    if not ok then emit("MAMECTL_ERROR: " .. tostring(e)) end
  end
  busy = false
end)
emit("MAMECTL_READY " .. seq)
