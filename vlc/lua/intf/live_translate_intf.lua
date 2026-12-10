--[[
  Live Translate - subtitle display module (Lua interface for VLC 3.x)
  Location:  %APPDATA%\vlc\lua\intf\live_translate_intf.lua   (Windows)
             ~/.local/share/vlc/lua/intf/                      (Linux)

  Runs in the background as an extra VLC interface. While translation is on
  (View -> Live Translate -> Start), it sends the current playback time to the
  local engine every ~150 ms, receives the subtitle to show and draws it on the
  video (OSD).

  Enable it once: in the Live Translate window click "Enable subtitle module" and
  restart VLC (this sets extraintf=luaintf and lua-intf=live_translate_intf).
  Manually:  vlc --extraintf=luaintf --lua-intf=live_translate_intf
  Options:   --lua-config "live_translate_intf={port=8765,autostart=true}"
]]

local HOST = "127.0.0.1"
local PORT = 8765
local POLL = 0.15          -- how often to ask the engine [s]
local AUTOSTART = false    -- true = translate right away, without pressing Start

if type(config) == "table" then
  if config.host then HOST = tostring(config.host) end
  if tonumber(config.port) then PORT = tonumber(config.port) end
  if tonumber(config.poll) then POLL = tonumber(config.poll) end
  if config.autostart then AUTOSTART = true end
end

local VAR_ON, VAR_BEAT, VAR_CFG = "live-translate-on", "live-translate-beat", "live-translate-cfg"
local SLICE, REFRESH = 1.6, 1.0   -- VLC OSD fades out, so it is refreshed in overlapping slices
local STATUS_POS = "top-left"

-- ── interface language ──────────────────────────────────────────────────────
-- To add a language: add a table to TEXT and probes to PROBES (VLC's own translations of
-- a few of its strings - used to recognise the language VLC itself is displayed in).
local TEXT = {
  en = { engine_down = "Live Translate: engine not responding - run start_engine.bat" },
  pl = { engine_down = "Live Translate: silnik nie odpowiada - uruchom start_engine.bat" },
}
local PROBES = {
  pl = { { "Subtitles", "Napisy" }, { "Playlist", "Lista odtwarzania" },
         { "Preferences", "Preferencje" }, { "Cancel", "Anuluj" } },
}

local function detect_vlc_lang()
  if vlc.gettext and vlc.gettext._ then
    for code, probes in pairs(PROBES) do
      for _, p in ipairs(probes) do
        local ok, s = pcall(vlc.gettext._, p[1])
        if ok and s == p[2] then return code end
      end
    end
  end
  local ok, l = pcall(vlc.config.get, "language")       -- Windows builds of VLC
  if ok and type(l) == "string" and TEXT[l:sub(1, 2)] then return l:sub(1, 2) end
  for _, v in ipairs({ "LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG" }) do
    local e = os.getenv(v)
    if e and e ~= "" then
      if TEXT[e:sub(1, 2):lower()] then return e:sub(1, 2):lower() end
      break
    end
  end
  return "en"
end

local VLC_LANG = detect_vlc_lang()

-- ── variables shared with the extension (on the libvlc object) ──────────────
local libvlc = vlc.object.libvlc()

local function var_get(name)
  local ok, v = pcall(vlc.var.get, libvlc, name)
  if ok then return v end
  return nil
end

local function var_put(name, value)
  if var_get(name) == nil then
    pcall(vlc.var.create, libvlc, name, value)
  else
    pcall(vlc.var.set, libvlc, name, value)
  end
end

-- language chosen in the extension window (stored in the settings query), else VLC's language
local function ui_lang()
  local q = var_get(VAR_CFG)
  local code = type(q) == "string" and ("&" .. q):match("&ui=(%a%a)") or nil
  if code and TEXT[code] then return code end
  return VLC_LANG
end

local function L(key)
  return (TEXT[ui_lang()] or TEXT.en)[key] or TEXT.en[key] or key
end

-- ── time ────────────────────────────────────────────────────────────────────
local function now()
  return vlc.misc.mdate() / 1000000
end

-- VLC 3 interrupts mwait() with an error when the interface must close -> return false, end the loop
local function sleep(sec)
  return (pcall(vlc.misc.mwait, vlc.misc.mdate() + math.floor(sec * 1000000)))
end

local function should_die()
  if vlc.misc.should_die then return vlc.misc.should_die() end  -- older/newer API
  return false
end

-- Number -> "12.345". string.format follows the C locale, and on systems where VLC/Qt switch
-- it to e.g. Polish or German it would print "12,345" - so the separator is forced to a dot.
local function num(x)
  return (string.format("%.3f", tonumber(x) or 0):gsub(",", "."))
end

-- ── HTTP to the engine (raw TCP; vlc.stream as a fallback) ──────────────────
local function urlenc(s)
  s = tostring(s or "")
  return (s:gsub("[^%w%-%._~]", function(c) return string.format("%%%02X", string.byte(c)) end))
end

local function http_get(path)
  if vlc.net and vlc.net.connect_tcp then
    local ok, fd = pcall(vlc.net.connect_tcp, HOST, PORT)
    if not ok or not fd or fd < 0 then return nil end
    local req = "GET " .. path .. " HTTP/1.0\r\nHost: " .. HOST .. "\r\nConnection: close\r\n\r\n"
    local ok2, sent = pcall(vlc.net.send, fd, req)
    if not ok2 or not sent or sent < 0 then
      pcall(vlc.net.close, fd)
      return nil
    end
    local chunks = {}
    for _ = 1, 512 do
      -- VLC sockets are non-blocking: wait for data (poll) first, then read
      if vlc.net.poll then
        local pfd = {}
        pfd[fd] = vlc.net.POLLIN
        if not pcall(vlc.net.poll, pfd) then break end
      end
      local ok3, data = pcall(vlc.net.recv, fd, 8192)
      if not ok3 or not data or data == "" then break end
      chunks[#chunks + 1] = data
    end
    pcall(vlc.net.close, fd)
    local resp = table.concat(chunks)
    if resp:match("^HTTP/%d%.%d (%d+)") ~= "200" then return nil end
    return resp:match("\r\n\r\n(.*)$") or ""
  end
  local ok, s = pcall(vlc.stream, "http://" .. HOST .. ":" .. PORT .. path)
  if not ok or not s then return nil end
  local ok2, data = pcall(function() return s:read(65536) end)
  if not ok2 then return nil end
  return data or ""
end

-- ── playback state (VLC 3; with an attempt at VLC 4 compatibility) ──────────
local function playback()
  if vlc.player and vlc.player.get_time then -- VLC 4.x
    local ok, item = pcall(vlc.player.item)
    if not ok or not item then return nil end
    local t = vlc.player.get_time() or 0
    local playing = vlc.player.is_playing and vlc.player.is_playing()
    local rate = (vlc.player.get_rate and vlc.player.get_rate()) or 1.0
    return item:uri(), t / 1000000, playing and "playing" or "paused", rate
  end
  local input = vlc.object.input()
  if not input then return nil end
  local ok, item = pcall(vlc.input.item)
  if not ok or not item then return nil end
  local t = vlc.var.get(input, "time") or 0       -- microseconds (VLC 3)
  local rate = vlc.var.get(input, "rate") or 1.0
  local st = vlc.playlist.status() or "playing"
  return item:uri(), t / 1000000, st, rate
end

-- ── OSD ─────────────────────────────────────────────────────────────────────
local ch_sub, ch_stat = nil, nil
local cur = { text = "", pos = "", put = 0 }
local stat = { text = "", pos = "", put = 0 }

local function register_channels()
  local ok1, a = pcall(vlc.osd.channel_register)
  local ok2, b = pcall(vlc.osd.channel_register)
  if ok1 and ok2 and a and b then
    ch_sub, ch_stat = a, b
    return true
  end
  return false
end

local function osd_put(text, ch, pos, dur)
  if dur > 0.05 then
    pcall(vlc.osd.message, text, ch, pos, math.floor(dur * 1000000))
  end
end

local function osd_clear(ch)
  if ch then pcall(vlc.osd.channel_clear, ch) end
end

-- Shows text in a channel: new text = clear + show; same text = add a fresh slice that
-- overlaps the previous one (no flicker, no visible fade-out).
local function show(state, ch, text, pos, remaining, t)
  if text == nil or text == "" or remaining <= 0.05 then
    if state.text ~= "" then osd_clear(ch) end
    state.text = ""
    return
  end
  if text ~= state.text or pos ~= state.pos then
    osd_clear(ch)
    osd_put(text, ch, pos, math.min(remaining, SLICE))
    state.text, state.pos, state.put = text, pos, t
  elseif t - state.put >= REFRESH then
    osd_put(text, ch, pos, math.min(remaining, SLICE))
    state.put = t
  end
end

local function hide_all()
  if cur.text ~= "" then osd_clear(ch_sub) end
  if stat.text ~= "" then osd_clear(ch_stat) end
  cur.text, stat.text = "", ""
end

-- ── main loop ───────────────────────────────────────────────────────────────
vlc.msg.info("[Live Translate] subtitle module started (engine " .. HOST .. ":" .. PORT .. ", ui=" .. VLC_LANG .. ")")
if AUTOSTART then var_put(VAR_ON, true) end

local last_uri = nil
local next_try = 0
local beat_t = 0
local lang = ui_lang()

while not should_die() do
  local t = now()
  if t - beat_t >= 1 then
    -- "alive" signal - the extension checks whether the module runs. Stored as text: VLC number
    -- variables are 32-bit floats, which are only accurate to 128 s for a timestamp (~1.8e9).
    var_put(VAR_BEAT, tostring(os.time()))
    lang = ui_lang()
    beat_t = t
  end

  if var_get(VAR_ON) then
    local ok, uri, pt, state, rate = pcall(playback)
    if ok and uri then
      if uri ~= last_uri then          -- new file -> new video output -> new OSD channels
        hide_all()
        last_uri, ch_sub = uri, nil
      end
      if not ch_sub then register_channels() end
      if ch_sub and t >= next_try then
        local path = string.format("/sub?uri=%s&t=%s&state=%s&rate=%s&ui=%s",
                                   urlenc(uri), num(pt), urlenc(state or "playing"), num(rate or 1), lang)
        local body = http_get(path)
        if body then
          local head, text = body:match("^([^\n]*)\n?(.*)$")
          local rem, pos, flags, status = (head or ""):match("^(%-?%d+)\t([%w%-]*)\t(%w*)\t(.*)$")
          if flags == "off" then
            -- the engine runs but does not know it should translate (fresh start) -> resend the last settings
            local q = var_get(VAR_CFG)
            if type(q) ~= "string" or q == "" then q = "on=1&ui=" .. lang end
            http_get("/config?" .. q)
          end
          rem = (tonumber(rem) or 0) / 1000
          if not pos or pos == "" then pos = "bottom" end
          show(cur, ch_sub, text, pos, rem, t)
          show(stat, ch_stat, status, STATUS_POS, 3600, t)
        else
          show(cur, ch_sub, "", "bottom", 0, t)
          show(stat, ch_stat, L("engine_down"), STATUS_POS, 3600, t)
          next_try = t + 2   -- do not hammer a server that is not there
        end
      elseif ch_sub and stat.text ~= "" then
        show(stat, ch_stat, stat.text, STATUS_POS, 3600, t)  -- keep the status visible while waiting
      end
    elseif last_uri then
      hide_all()
      last_uri = nil
    end
  elseif cur.text ~= "" or stat.text ~= "" then
    hide_all()
  end

  if not sleep(POLL) then break end
end

hide_all()
