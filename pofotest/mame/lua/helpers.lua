-- POFOTEST Lua helpers (loaded by server.lua, visible to chunks as `h`).
--
-- Low level only: keys, memory, VRAM, screenshot, watchdog, exit.
-- Sequencing/waiting on the screen is done by the Python side.

local M = {}

-- Keyboard matrix ports are ":keyboard:Yn" (older forks) or ":Yn" (newer).
-- Fields are found by name over all ports, so neither the tag nor the
-- row has to be known: "Enter", "Esc", "Atari", "e  E", "\u{2193}", ...
local key_cache = {}

local function field_by_name(name)
  if key_cache[name] then return key_cache[name] end
  for _, port in pairs(manager.machine.ioport.ports) do
    local f = port.fields[name]
    if f then
      key_cache[name] = f
      return f
    end
  end
  return nil
end

-- Single printable character -> field whose name starts with it followed
-- by whitespace ("e  E", "1  !"); otherwise an exact field name.
function M.key(name)
  local f = field_by_name(name)
  if f then return f end
  if #name == 1 then
    local lc = name:lower()
    for _, port in pairs(manager.machine.ioport.ports) do
      for fname, fld in pairs(port.fields) do
        if fname:sub(1, 1):lower() == lc and fname:sub(2, 2) == " " then
          key_cache[name] = fld
          return fld
        end
      end
    end
  end
  error("helpers.key: no key field '" .. name .. "'")
end

-- Explicit tag + field name.
function M.find_field(tag, name)
  local port = manager.machine.ioport.ports[tag]
            or manager.machine.ioport.ports[":" .. tag:match("([^:]+)$")]
  if not port then error("helpers.find_field: no ioport " .. tag) end
  local f = port.fields[name]
  if not f then error("helpers.find_field: no field '" .. name .. "' on " .. tag) end
  return f
end

function M.tap(field, hold, gap)
  field:set_value(1)
  emu.wait(hold or 0.05)
  field:set_value(0)
  emu.wait(gap or 0.1)
end

function M.press(name, hold, gap)
  M.tap(M.key(name), hold, gap)
end

-- Hold all `mods` (list of key names), tap `name`, release.
function M.combo(mods, name, hold, gap)
  local held = {}
  for _, m in ipairs(mods) do
    local f = M.key(m)
    f:set_value(1)
    held[#held + 1] = f
  end
  emu.wait(hold or 0.05)
  M.tap(M.key(name), hold, 0.02)
  for _, f in ipairs(held) do f:set_value(0) end
  emu.wait(gap or 0.1)
end

function M.release_all()
  for _, port in pairs(manager.machine.ioport.ports) do
    for _, f in pairs(port.fields) do
      if not f.is_analog then f:clear_value() end
    end
  end
end

-- natkeyboard; waits until the posting queue is drained.
function M.type_text(text)
  local nk = manager.machine.natkeyboard
  nk:post(text)
  while nk.is_posting do emu.wait(0.05) end
end

function M.type_line(text)
  M.type_text(text .. "\n")
end

function M.soft_reset()
  manager.machine:soft_reset()
end

function M.hard_reset()
  manager.machine:hard_reset()
end

local function space(tag, name)
  local dev = manager.machine.devices[tag]
  if not dev then error("helpers: no device " .. tag) end
  local sp = dev.spaces[name]
  if not sp then error("helpers: no space '" .. name .. "' on " .. tag) end
  return sp
end

-- Hex string of `length` bytes at `addr`.
function M.read(tag, space_name, addr, length)
  local sp = space(tag, space_name)
  local out = {}
  for i = 0, length - 1 do
    out[#out + 1] = string.format("%02X", sp:read_u8(addr + i))
  end
  return table.concat(out)
end

-- Writes bytes given as a hex string.
function M.write(tag, space_name, addr, hex)
  local sp = space(tag, space_name)
  local i = 0
  for b in hex:gmatch("%x%x") do
    sp:write_u8(addr + i, tonumber(b, 16))
    i = i + 1
  end
end

-- HD61830 device-local VRAM; 320 bytes = 40 cols x 8 rows text mode.
function M.vram(length)
  return M.read(":hd61830", "videoram", 0, length or 320)
end

function M.screenshot(path)
  local screen = manager.machine.screens[":screen"]
  if not screen then error("helpers.screenshot: no :screen") end
  local err = screen:snapshot(path)
  if err then error("helpers.screenshot: " .. tostring(err)) end
end

-- Wall-clock watchdog (instead of -seconds_to_run, which must not be
-- used): exits MAME once `seconds` of real time have passed.
function M.watchdog(seconds)
  local deadline = os.time() + seconds
  M._watchdog_sub = emu.add_machine_frame_notifier(function()
    if os.time() >= deadline then
      emu.print_error("pofotest watchdog: timeout, exiting MAME")
      manager.machine:exit()
    end
  end)
end

function M.exit()
  manager.machine:exit()
end

-- Aliases.
M.dump_memory = M.read
M.dump_vram = M.vram
M.soft_reboot = M.soft_reset
M.shutdown = M.exit

return M
