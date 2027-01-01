-- POFOTEST Lua helpers (loaded by server.lua, visible to chunks as `h`).
--
-- Low level only: keys (ROM-paced), memory, VRAM, screenshot, watchdog,
-- exit. Sequencing/waiting on the screen is done by the Python side.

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

-- Key injection, paced by the ROM instead of fixed waits (findings: see
-- pofotest/mame/keys.py). The ASIC scans the matrix at 600 Hz (one row per
-- tick), latches one change (make: row*8+col, break: 0x80|...) and raises
-- the keyboard IRQ (pofo_asic.cpp). A further change before the ROM read
-- the latch at 8000h overwrites it, so every change waits for that read.
local CPU = ":u1"
local perf = nil          -- running measurement (M.perf_start)
local function now() return manager.machine.time:as_double() end

-- Waits until the CPU halted for `need` samples of 5 ms in a row, at most
-- `max` emulated seconds; true if it did.
local function halted(need, max)
  local cpu = manager.machine.devices[CPU]
  local quiet, n = 0, 0
  while quiet < need and n < max * 200 do
    emu.wait(0.005)
    n = n + 1
    if cpu.state["HALT"].value == 1 then quiet = quiet + 1 else quiet = 0 end
  end
  return quiet >= need
end

-- Waits until the CPU stayed halted for 40 ms, at most `max` s (default 4);
-- false on timeout (programs that busy-poll never halt).
function M.wait_idle(max)
  return halted(8, max or 4.0)
end

-- Runs fn(k) with read taps on 8000h (ack) and 8040h (timestamp) that
-- exist only during the call: the ROM polls 8040h all the time. k.set(f, v),
-- k.tap(f), k.hold(fields), k.release(fields).
local function with_keys(fn)
  local io = manager.machine.devices[CPU].spaces["io"]
  local makes, breaks, stamp, expect = 0, 0, -1, false
  -- latch reads: bit 7 tells a make (press) from a break (release)
  local tp = io:install_read_tap(0x8000, 0x8000, "pofotest_kack", function(_, d)
    if d & 0x80 == 0 then makes = makes + 1 else breaks = breaks + 1 end
    expect = true
  end)
  -- timestamp read by the handler run right after the ack
  local tp2 = io:install_read_tap(0x8040, 0x8040, "pofotest_kstamp", function(_, d)
    if expect then stamp = d expect = false end
  end)
  local k = {}
  -- Sets field `f` to `v` and waits (at most 1 s) until the ROM read the
  -- latched make (v = 1) or break (v = 0).
  function k.set(f, v)
    local function acks() return v == 1 and makes or breaks end
    local a = acks()
    if perf then perf.keys[#perf.keys + 1] = { now() - perf.t0, v } end
    f:set_value(v)
    local n = 0
    while acks() == a and n < 1000 do emu.wait(0.001) n = n + 1 end
  end
  function k.tap(f) k.set(f, 1) k.set(f, 0) end
  function k.release(fields)
    for _, f in ipairs(fields) do k.set(f, 0) end
  end
  -- Presses modifiers. The 8-bit 2 Hz timestamp must not wrap between a
  -- modifier and the key, or the ROM drops the modifier (Shift+; gives ;):
  -- at FFh release and press again after the wrap.
  function k.hold(fields)
    for _ = 1, 20 do
      local wrap = false
      for _, f in ipairs(fields) do
        k.set(f, 1)
        if stamp == 0xFF then wrap = true end
      end
      if not wrap then return end
      k.release(fields)
      emu.wait(0.6)
    end
  end
  local ok, err = pcall(fn, k)
  tp:remove()
  tp2:remove()
  if not ok then error(err, 0) end
end

local function fields(names)
  local fs = {}
  for _, n in ipairs(names) do fs[#fs + 1] = M.key(n) end
  return fs
end

-- Tap key `name` (see M.key).
function M.press(name)
  local f = M.key(name)
  with_keys(function(k) k.tap(f) end)
end

-- Hold all `mods` (list of key names), tap `name`, release.
function M.combo(mods, name)
  local fs, f = fields(mods), M.key(name)
  with_keys(function(k)
    k.hold(fs)
    k.tap(f)
    k.release(fs)
  end)
end

-- Character -> field, shifted. Field names are "x  X" (unshifted, shifted).
local char_cache = {}
local function char_field(c)
  if c == "\n" then return M.key("Enter"), false end
  if c == " " then return M.key("Space"), false end
  local hit = char_cache[c]
  if hit then return hit[1], hit[2] end
  for pass = 1, 2 do
    for _, port in pairs(manager.machine.ioport.ports) do
      for name, f in pairs(port.fields) do
        local split = #name == 4 and name:sub(2, 3) == "  "
        local found
        if pass == 1 then
          found = name == c or (split and name:sub(1, 1) == c)
        else
          found = split and name:sub(4, 4) == c
        end
        if found then
          char_cache[c] = { f, pass == 2 }
          return f, pass == 2
        end
      end
    end
  end
  error("helpers.type_text: no key for '" .. c .. "'")
end

-- Types `text` key by key (Shift for shifted characters), waiting for the
-- CPU to go idle after each character (the ROM key buffer holds 15 keys).
function M.type_text(text)
  local shift = { M.key("Left Shift") }
  local keys = {}
  for i = 1, #text do
    local f, shifted = char_field(text:sub(i, i))
    keys[i] = { f, shifted }
  end
  with_keys(function(k)
    for _, c in ipairs(keys) do
      if c[2] then k.hold(shift) end
      k.tap(c[1])
      if c[2] then k.release(shift) end
      halted(8, 2)
    end
  end)
end

function M.type_line(text)
  M.type_text(text .. "\n")
end

-- Measurement in the background: a coroutine of its own keeps sampling
-- while other commands (key presses, waits) run. Times are emulated
-- seconds from perf_start. Records HALT (idle), key changes made by the
-- helpers above, writes to `watch` ranges and, with `profile`, CS:IP.
local function perf_end(p)
  p.done = true
  for _, tp in ipairs(p.taps) do tp:remove() end
  p.taps = {}
  if perf == p then perf = nil end
end

-- opts: period (s, default 0.0005), profile, timeline (bools),
-- watch = {{space, lo, hi}, ...} (write taps on the CPU's spaces).
function M.perf_start(opts)
  opts = opts or {}
  if perf then perf_end(perf) end         -- left over by an aborted run
  local cpu = manager.machine.devices[CPU]
  local p = {
    t0 = now(), period = opts.period or 0.0005, profile = opts.profile,
    timeline = opts.timeline, taps = {}, keys = {}, writes = {},
    samples = {}, tl = {}, streak = nil, done = false, err = nil,
  }
  for i, w in ipairs(opts.watch or {}) do
    local st = { count = 0 }
    p.writes[i] = st
    p.taps[i] = cpu.spaces[w[1]]:install_write_tap(w[2], w[3], "pofotest_perf" .. i,
      function()
        local t = now() - p.t0
        st.first = st.first or t
        st.last = t
        st.count = st.count + 1
        p.last_w = t
      end)
  end
  -- `streak`: start of the current run of samples with the CPU halted
  local function sample()
    while not p.done do
      local t = now() - p.t0
      if cpu.state["HALT"].value == 1 then
        p.streak = p.streak or t
      else
        p.streak = nil
        if p.profile then
          local cs, ip = cpu.state["CS"].value, cpu.state["IP"].value
          local k = cs * 65536 + ip
          p.samples[k] = (p.samples[k] or 0) + 1
          if p.timeline then p.tl[#p.tl + 1] = string.format("T %.6f %d %d", t, cs, ip) end
        end
      end
      emu.wait(p.period)
    end
  end
  p.co = coroutine.create(function()
    local ok, e = pcall(sample)
    if not ok then p.err = tostring(e) end
  end)
  perf = p
  local ok, e = coroutine.resume(p.co)
  if not ok then perf_end(p) error(e, 0) end
end

-- Waits until the CPU stayed halted for 40 ms or, with `quiet` (s), until
-- no watched write for `quiet` after at least one (programs that never
-- halt); at most `max` s (default 4). Ends the measurement and returns
-- lines: "END quiet|idle|timeout" (`quiet` wins if both hold), "IDLE t"
-- (start of the current 40 ms halt, -1 if the CPU is not idle), "K t v" per key change, "W i first last count" per
-- watch range, "S cs ip n" per CS:IP, "T t cs ip" per timeline sample.
function M.perf_stop(max, quiet)
  local p = perf
  if not p then error("helpers.perf_stop: no measurement running") end
  local deadline = now() + (max or 4.0)
  local function idle() return p.streak and now() - p.t0 - p.streak >= 0.04 end
  local function still()
    return quiet and p.last_w and now() - p.t0 - p.last_w >= quiet
  end
  local why
  while not p.err do
    if still() then why = "quiet" break end
    if idle() then why = "idle" break end
    if now() >= deadline then why = "timeout" break end
    emu.wait(0.002)
  end
  local t_idle = idle() and p.streak or -1
  perf_end(p)
  if p.err then error("helpers.perf: " .. p.err, 0) end
  local out = { "END " .. why, string.format("IDLE %.6f", t_idle) }
  for _, k in ipairs(p.keys) do out[#out + 1] = string.format("K %.6f %d", k[1], k[2]) end
  for i, st in ipairs(p.writes) do
    out[#out + 1] = string.format("W %d %.6f %.6f %d", i, st.first or -1, st.last or -1, st.count)
  end
  for k, n in pairs(p.samples) do
    out[#out + 1] = string.format("S %d %d %d", k // 65536, k % 65536, n)
  end
  for _, l in ipairs(p.tl) do out[#out + 1] = l end
  return out
end

function M.release_all()
  for _, port in pairs(manager.machine.ioport.ports) do
    for _, f in pairs(port.fields) do
      if not f.is_analog then f:clear_value() end
    end
  end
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

-- Background text watch (M.expect_start / M.expect_stop): catches text
-- that is on screen only briefly, e.g. during a key action. A coroutine
-- checks the 40x8 text VRAM after each write to it (and every 20 ms).
local expect = nil

local function vram_rows()
  local sp = space(":hd61830", "videoram")
  local rows = {}
  for r = 0, 7 do
    local t = {}
    for c = 0, 39 do
      local b = sp:read_u8(r * 40 + c)
      t[#t + 1] = (b >= 32 and b < 127) and string.char(b) or " "  -- as Rows
    end
    rows[r + 1] = table.concat(t)
  end
  return rows
end

local function expect_end(e)
  e.done = true
  if e.tap then e.tap:remove() e.tap = nil end
  if expect == e then expect = nil end
end

-- Starts watching for any of `needles` (list of strings, one row each).
function M.expect_start(needles)
  if expect then expect_end(expect) end   -- left over by an aborted run
  local e = { t0 = now(), needles = needles, dirty = true, done = false }
  e.tap = space(":hd61830", "videoram"):install_write_tap(0, 319, "pofotest_expect",
    function() e.dirty = true end)
  local function check()
    for _, row in ipairs(vram_rows()) do
      for i, n in ipairs(e.needles) do
        if row:find(n, 1, true) then return i end
      end
    end
  end
  e.co = coroutine.create(function()
    local ok, err = pcall(function()
      local last = -1
      while not e.done and not e.seen do
        local t = now()
        if e.dirty or t - last >= 0.02 then
          e.dirty, last = false, t
          local i = check()
          if i then e.seen, e.which = t - e.t0, i end
        end
        if not e.seen then emu.wait(0.001) end
      end
    end)
    if not ok then e.err = tostring(err) end
  end)
  expect = e
  local ok, err = coroutine.resume(e.co)
  if not ok then expect_end(e) error(err, 0) end
end

-- Waits at most `max` s more for a needle and ends the watch. Returns
-- "SEEN i t" (needle index, emulated s from expect_start) or "NONE".
function M.expect_stop(max)
  local e = expect
  if not e then error("helpers.expect_stop: no watch running") end
  local deadline = now() + (max or 0)
  while not e.seen and not e.err and now() < deadline do emu.wait(0.002) end
  expect_end(e)
  if e.err then error("helpers.expect: " .. e.err, 0) end
  if e.seen then return string.format("SEEN %d %.6f", e.which, e.seen) end
  return "NONE"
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
