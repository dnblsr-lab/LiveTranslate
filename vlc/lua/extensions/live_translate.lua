--[[
  Live Translate - real-time translated subtitles with a local LLM
  VLC 3.x extension  (menu: View -> Live Translate)
  Location:  %APPDATA%\vlc\lua\extensions\live_translate.lua   (Windows)
             ~/.local/share/vlc/lua/extensions/                 (Linux)

  Settings window: target language, spoken language, audio source, position,
  interface language, Start/Stop, export to .srt. Drawing the subtitles is done by
  lua/intf/live_translate_intf.lua, speech recognition and translation by the
  Python engine (start_engine.bat).
]]

local HOST, PORT = "127.0.0.1", 8765
local INTF = "live_translate_intf"
local VAR_ON, VAR_BEAT, VAR_CFG = "live-translate-on", "live-translate-beat", "live-translate-cfg"

-- ── interface texts ─────────────────────────────────────────────────────────
-- To add a language: copy the "en" table, translate it, add a column to LANGS,
-- an entry to UI_LANGS and probes to PROBES (VLC's own translations of a few of its strings).
local TEXT = {
  en = {
    title = "Live Translate - live translated subtitles",
    translate_to = "<b>Translate to:</b>",
    custom = "…or another language (in English):",
    spoken = "Spoken language:",
    detect = "Detect automatically",
    source = "Audio source:",
    mode_auto = "Automatic (file: look-ahead, stream: system audio)",
    mode_file = "File - look-ahead analysis (perfectly timed)",
    mode_loopback = "System audio - live (about 2-5 s delay)",
    position = "Subtitle position:",
    pos_bottom = "Bottom",
    pos_top = "Top",
    ui_lang = "Interface language:",
    ui_auto = "Automatic (same as VLC)",
    show_orig = "Also show the original",
    full = "Analyze the whole file (full .srt export)",
    gender = "Detect speaker gender",
    profanity = "Keep swearing (no censoring)",
    btn_start = "▶  Start",
    btn_stop = "■  Stop",
    btn_apply = "Apply changes",
    engine_path = "Engine (start_engine.bat):",
    btn_launch = "Start engine",
    btn_export = "Save subtitles (.srt)",
    btn_refresh = "Refresh status",
    btn_enable = "Enable subtitle module (once, then restart VLC)",
    st_engine_down = "<font color='#c0392b'><b>Engine:</b> not responding</font> - run "
                  .. "<i>start_engine.bat</i> (or the “Start engine” button).",
    st_engine_ok = "<b>Engine:</b> connected (v{v})",
    st_speech = "<b>Speech:</b> {v}",
    st_llm = "<b>LLM:</b> {v}",
    st_video = "<b>Video:</b> {v}",
    st_cues = " - translated lines: {v}",
    st_ahead = ", look-ahead: {v} s",
    st_gender = "<b>Speaker gender:</b> women {f}, men {m}, unknown {u}",
    st_error = "<font color='#c0392b'><b>Error:</b> {v}</font>",
    st_module_ok = "<b>Subtitle module:</b> running",
    st_module_down = "<font color='#c0392b'><b>Subtitle module:</b> not running</font> - click "
                  .. "“Enable subtitle module” and restart VLC (once).",
    msg_on = "<font color='#1e8449'><b>Translation on.</b></font>",
    msg_on_wait = "<b>Translation on</b> - subtitles will appear as soon as the engine starts.",
    msg_off = "<b>Translation off.</b>",
    msg_saved = "Settings saved.",
    msg_saved_down = "Settings saved (engine not responding).",
    msg_engine_down = "<font color='#c0392b'>Engine not responding.</font>",
    msg_exported = "<font color='#1e8449'><b>Saved {n} subtitles:</b></font><br>{path}",
    msg_need_path = "<font color='#c0392b'>Enter the path to start_engine.bat.</font>",
    msg_launching = "Starting the engine in a separate window… Loading the models takes from a few seconds "
                 .. "to a minute - then click “Refresh status”.",
    msg_launch_failed = "<font color='#c0392b'>Could not start the engine.</font>",
    msg_enabled = "<font color='#1e8449'><b>Subtitle module enabled.</b></font> <b>Close VLC and start it "
               .. "again</b> - from now on it will start automatically.",
    msg_replaced = "<br>Note: the previous Lua interface “{name}” was replaced.",
  },
  pl = {
    title = "Live Translate - napisy na żywo",
    translate_to = "<b>Tłumacz na:</b>",
    custom = "…albo inny język (po angielsku):",
    spoken = "Język mowy w filmie:",
    detect = "Wykryj automatycznie",
    source = "Źródło dźwięku:",
    mode_auto = "Automatycznie (plik: z wyprzedzeniem, stream: dźwięk systemowy)",
    mode_file = "Plik - analiza z wyprzedzeniem (napisy idealnie w czasie)",
    mode_loopback = "Dźwięk systemowy - na żywo (opóźnienie ok. 2-5 s)",
    position = "Pozycja napisów:",
    pos_bottom = "Na dole",
    pos_top = "Na górze",
    ui_lang = "Język interfejsu:",
    ui_auto = "Automatycznie (jak VLC)",
    show_orig = "Pokaż też oryginał",
    full = "Analizuj cały plik (pełny eksport .srt)",
    gender = "Rozpoznawaj płeć mówiącego",
    profanity = "Nie łagodź wulgaryzmów",
    btn_start = "▶  Start",
    btn_stop = "■  Stop",
    btn_apply = "Zastosuj zmiany",
    engine_path = "Silnik (start_engine.bat):",
    btn_launch = "Uruchom silnik",
    btn_export = "Zapisz napisy .srt",
    btn_refresh = "Odśwież status",
    btn_enable = "Włącz moduł napisów (jednorazowo, potem restart VLC)",
    st_engine_down = "<font color='#c0392b'><b>Silnik:</b> nie odpowiada</font> - uruchom "
                  .. "<i>start_engine.bat</i> (albo przycisk „Uruchom silnik”).",
    st_engine_ok = "<b>Silnik:</b> połączony (v{v})",
    st_speech = "<b>Mowa:</b> {v}",
    st_llm = "<b>LLM:</b> {v}",
    st_video = "<b>Film:</b> {v}",
    st_cues = " - przetłumaczone kwestie: {v}",
    st_ahead = ", wyprzedzenie: {v} s",
    st_gender = "<b>Płeć mówiących:</b> kobiety {f}, mężczyźni {m}, nieznana {u}",
    st_error = "<font color='#c0392b'><b>Błąd:</b> {v}</font>",
    st_module_ok = "<b>Moduł napisów:</b> działa",
    st_module_down = "<font color='#c0392b'><b>Moduł napisów:</b> nie działa</font> - kliknij "
                  .. "„Włącz moduł napisów” i uruchom VLC ponownie (jednorazowo).",
    msg_on = "<font color='#1e8449'><b>Tłumaczenie włączone.</b></font>",
    msg_on_wait = "<b>Tłumaczenie włączone</b> - napisy pojawią się, gdy silnik wystartuje.",
    msg_off = "<b>Tłumaczenie wyłączone.</b>",
    msg_saved = "Ustawienia zapisane.",
    msg_saved_down = "Ustawienia zapisane (silnik nie odpowiada).",
    msg_engine_down = "<font color='#c0392b'>Silnik nie odpowiada.</font>",
    msg_exported = "<font color='#1e8449'><b>Zapisano {n} napisów:</b></font><br>{path}",
    msg_need_path = "<font color='#c0392b'>Wpisz ścieżkę do start_engine.bat.</font>",
    msg_launching = "Uruchamiam silnik w osobnym oknie… Załadowanie modeli trwa od kilku do kilkudziesięciu "
                 .. "sekund - potem kliknij „Odśwież status”.",
    msg_launch_failed = "<font color='#c0392b'>Nie udało się uruchomić silnika.</font>",
    msg_enabled = "<font color='#1e8449'><b>Moduł napisów włączony.</b></font> <b>Zamknij VLC i uruchom go "
               .. "ponownie</b> - od tej pory będzie startował automatycznie.",
    msg_replaced = "<br>Uwaga: zastąpiono poprzedni interfejs Lua „{name}”.",
  },
}

-- interface languages offered in the window (each named in its own language)
local UI_LANGS = { { "en", "English" }, { "pl", "Polski" } }

-- VLC's own translations of a few of its strings - used to recognise VLC's interface language
local PROBES = {
  pl = { { "Subtitles", "Napisy" }, { "Playlist", "Lista odtwarzania" },
         { "Preferences", "Preferencje" }, { "Cancel", "Anuluj" } },
}

-- code (Whisper/ISO), English name (also shown in the English UI), Polish name
local LANGS = {
  { "pl", "Polish", "Polski" },        { "en", "English", "Angielski" },
  { "de", "German", "Niemiecki" },     { "fr", "French", "Francuski" },
  { "es", "Spanish", "Hiszpański" },   { "it", "Italian", "Włoski" },
  { "pt", "Portuguese", "Portugalski" }, { "nl", "Dutch", "Niderlandzki" },
  { "uk", "Ukrainian", "Ukraiński" },  { "ru", "Russian", "Rosyjski" },
  { "cs", "Czech", "Czeski" },         { "sk", "Slovak", "Słowacki" },
  { "hu", "Hungarian", "Węgierski" },  { "ro", "Romanian", "Rumuński" },
  { "bg", "Bulgarian", "Bułgarski" },  { "hr", "Croatian", "Chorwacki" },
  { "sr", "Serbian", "Serbski" },      { "sl", "Slovenian", "Słoweński" },
  { "lt", "Lithuanian", "Litewski" },  { "lv", "Latvian", "Łotewski" },
  { "et", "Estonian", "Estoński" },    { "fi", "Finnish", "Fiński" },
  { "sv", "Swedish", "Szwedzki" },     { "no", "Norwegian", "Norweski" },
  { "da", "Danish", "Duński" },        { "el", "Greek", "Grecki" },
  { "tr", "Turkish", "Turecki" },      { "he", "Hebrew", "Hebrajski" },
  { "ar", "Arabic", "Arabski" },       { "hi", "Hindi", "Hindi" },
  { "ja", "Japanese", "Japoński" },    { "ko", "Korean", "Koreański" },
  { "zh", "Chinese", "Chiński" },      { "vi", "Vietnamese", "Wietnamski" },
  { "th", "Thai", "Tajski" },          { "id", "Indonesian", "Indonezyjski" },
}
local NAME_COLUMN = { en = 2, pl = 3 }   -- which LANGS column holds names in a given UI language

local MODES = { "auto", "file", "loopback" }
local POSITIONS = { "bottom", "top" }

local settings = { lang = "", lang_name = "", src = "auto", mode = "auto", pos = "bottom",
                   orig = "0", full = "0", gender = "1", profanity = "1", engine = "", ui = "auto" }
local dlg = nil
local w = {}
local src_ids = {}   -- id in the "spoken language" dropdown -> code
local ui = "en"      -- resolved interface language

function descriptor()
  return {
    title = "Live Translate",
    version = "1.2.0",
    author = "Wojtek",
    shortdesc = "Live Translate",
    description = "Real-time translated subtitles: speech recognition (Whisper) + a local LLM "
               .. "(Ollama / LM Studio / llama.cpp).<br>"
               .. "Napisy tłumaczone na żywo: rozpoznawanie mowy (Whisper) + lokalny model językowy.",
    capabilities = {},
  }
end

-- ── helpers ─────────────────────────────────────────────────────────────────
local function T(key, args)
  local s = (TEXT[ui] or TEXT.en)[key] or TEXT.en[key] or key
  if args then
    s = s:gsub("{(%w+)}", function(k) return tostring(args[k] or "") end)
  end
  return s
end

local function trim(s)
  return (tostring(s or ""):gsub("^%s+", ""):gsub("%s+$", ""))
end

local function urlenc(s)
  s = tostring(s or "")
  return (s:gsub("[^%w%-%._~]", function(c) return string.format("%%%02X", string.byte(c)) end))
end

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

local function resolve_ui()
  if TEXT[settings.ui] then return settings.ui end
  return detect_vlc_lang()
end

local function fopen(path, mode)
  if vlc.io and vlc.io.open then
    local ok, f = pcall(vlc.io.open, path, mode)
    if ok and f then return f end
  end
  return io.open(path, mode)
end

local function read_file(path)
  local f = fopen(path, "rb")
  if not f then return nil end
  local data = f:read("*a")
  f:close()
  return data
end

local function datadir()
  return vlc.config.userdatadir()
end

local function settings_path()
  return datadir() .. "/live_translate.cfg"
end

local function load_settings()
  local data = read_file(settings_path())
  if data then
    for line in data:gmatch("[^\r\n]+") do
      local k, v = line:match("^([%w_]+)=(.*)$")
      if k and settings[k] ~= nil then settings[k] = v end
    end
  end
  if settings.engine == "" then  -- install.bat stores the path here
    local p = read_file(datadir() .. "/live_translate_engine.txt")
    if p then
      p = p:gsub("^\239\187\191", "")
      settings.engine = trim(p:match("[^\r\n]+") or "")
    end
  end
end

local function save_settings()
  local f = fopen(settings_path(), "wb")
  if not f then return end
  for _, k in ipairs({ "lang", "lang_name", "src", "mode", "pos", "orig", "full", "gender", "profanity",
                       "engine", "ui" }) do
    f:write(k .. "=" .. tostring(settings[k] or "") .. "\n")
  end
  f:close()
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

-- every request tells the engine the interface language (for its status messages)
local function engine_get(path)
  local sep = path:find("?", 1, true) and "&" or "?"
  return http_get(path .. sep .. "ui=" .. ui)
end

-- note: the "vlc" object is not available while extensions are being scanned,
-- so everything that uses it is called from inside functions only
local function var_get(name)
  local ok, v = pcall(function() return vlc.var.get(vlc.object.libvlc(), name) end)
  if ok then return v end
  return nil
end

local function var_put(name, value)
  if var_get(name) == nil then
    pcall(function() vlc.var.create(vlc.object.libvlc(), name, value) end)
  else
    pcall(function() vlc.var.set(vlc.object.libvlc(), name, value) end)
  end
end

local function intf_alive()
  local beat = tonumber(var_get(VAR_BEAT))
  return beat ~= nil and math.abs(os.time() - beat) <= 4
end

local function esc(s)
  return (tostring(s or ""):gsub("&", "&amp;"):gsub("<", "&lt;"):gsub(">", "&gt;"))
end

local function parse_kv(body)
  local kv = {}
  for line in (body or ""):gmatch("[^\n]+") do
    local k, v = line:match("^([%w_]+)=(.*)$")
    if k then kv[k] = v end
  end
  return kv
end

-- ── status in the window ────────────────────────────────────────────────────
local function status_html(msg, skip_intf)
  local parts = {}
  if msg and msg ~= "" then parts[#parts + 1] = msg end
  local body = engine_get("/status")
  if not body then
    parts[#parts + 1] = T("st_engine_down")
  else
    local kv = parse_kv(body)
    parts[#parts + 1] = T("st_engine_ok", { v = esc(kv.version) })
    parts[#parts + 1] = T("st_speech", { v = esc(kv.asr) })
    parts[#parts + 1] = T("st_llm", { v = esc(kv.llm) })
    if kv.session and kv.session ~= "" then
      local s = T("st_video", { v = esc(kv.session) })
      if kv.cues then s = s .. T("st_cues", { v = esc(kv.cues) }) end
      if kv.ahead then s = s .. T("st_ahead", { v = esc(kv.ahead) }) end
      parts[#parts + 1] = s
      if kv.gender_on == "1" and kv.gender_f then
        parts[#parts + 1] = T("st_gender", { f = esc(kv.gender_f), m = esc(kv.gender_m), u = esc(kv.gender_u) })
      end
    end
    if kv.error and kv.error ~= "" then
      parts[#parts + 1] = T("st_error", { v = esc(kv.error) })
    end
  end
  if skip_intf then
    -- just enabled - it starts after VLC is restarted
  elseif intf_alive() then
    parts[#parts + 1] = T("st_module_ok")
  else
    parts[#parts + 1] = T("st_module_down")
  end
  return table.concat(parts, "<br>")
end

local function set_status(msg, skip_intf)
  if w.status then
    w.status:set_text(status_html(msg, skip_intf))
    if dlg then dlg:update() end
  end
end

-- ── reading the widgets ─────────────────────────────────────────────────────
local function read_widgets()
  local id = w.lang:get_value()
  if LANGS[id] then settings.lang = LANGS[id][1] end
  settings.lang_name = trim(w.custom:get_text())
  settings.src = src_ids[w.src:get_value()] or "auto"
  settings.mode = MODES[w.mode:get_value()] or settings.mode
  settings.pos = POSITIONS[w.pos:get_value()] or settings.pos
  local uid = w.ui:get_value()
  settings.ui = (uid == 0) and "auto" or (UI_LANGS[uid] and UI_LANGS[uid][1]) or settings.ui
  settings.orig = w.orig:get_checked() and "1" or "0"
  settings.full = w.full:get_checked() and "1" or "0"
  settings.gender = w.gender:get_checked() and "1" or "0"
  settings.profanity = w.profanity:get_checked() and "1" or "0"
  settings.engine = trim(w.engine:get_text())
end

local function config_query(on)
  local lang, name = settings.lang, ""
  if settings.lang_name ~= "" then lang, name = "custom", settings.lang_name end
  local q = string.format(
    "on=%d&lang=%s&lang_name=%s&src=%s&mode=%s&pos=%s&orig=%s&full=%s&gender=%s&profanity=%s&ui=%s",
    on and 1 or 0, urlenc(lang), urlenc(name), urlenc(settings.src), urlenc(settings.mode),
    urlenc(settings.pos), settings.orig, settings.full, settings.gender, settings.profanity, ui)
  if on then var_put(VAR_CFG, q) end  -- the subtitle module restores these after an engine restart
  return "/config?" .. q
end

-- ── window ──────────────────────────────────────────────────────────────────
-- VLC 3 always treats the FIRST added item of a dropdown as selected (set_text only changes what
-- is displayed, get_value keeps returning the first one). So the saved item is added first.
local function add_dropdown(col, row, items, selected_id)
  local dd = dlg:add_dropdown(col, row, 2, 1)
  for _, it in ipairs(items) do
    if it[1] == selected_id then dd:add_value(it[2], it[1]) end
  end
  for _, it in ipairs(items) do
    if it[1] ~= selected_id then dd:add_value(it[2], it[1]) end
  end
  return dd
end

local function build_dialog()
  ui = resolve_ui()
  if settings.lang == "" then settings.lang = ui end  -- first run: translate into the UI language
  local col = NAME_COLUMN[ui] or 2
  dlg = vlc.dialog(T("title"))
  w = {}
  local r = 1

  local lang_items, lang_sel = {}, nil
  for i, l in ipairs(LANGS) do
    lang_items[#lang_items + 1] = { i, l[col] }
    if l[1] == settings.lang then lang_sel = i end
  end
  dlg:add_label(T("translate_to"), 1, r, 1, 1)
  w.lang = add_dropdown(2, r, lang_items, lang_sel)
  r = r + 1

  dlg:add_label(T("custom"), 1, r, 1, 1)
  w.custom = dlg:add_text_input(settings.lang_name, 2, r, 2, 1)
  r = r + 1

  local src_items, src_sel = { { 0, T("detect") } }, 0
  src_ids = { [0] = "auto" }
  for i, l in ipairs(LANGS) do
    src_items[#src_items + 1] = { i, l[col] }
    src_ids[i] = l[1]
    if l[1] == settings.src then src_sel = i end
  end
  dlg:add_label(T("spoken"), 1, r, 1, 1)
  w.src = add_dropdown(2, r, src_items, src_sel)
  r = r + 1

  local mode_items, mode_sel = {}, nil
  for i, m in ipairs(MODES) do
    mode_items[#mode_items + 1] = { i, T("mode_" .. m) }
    if m == settings.mode then mode_sel = i end
  end
  dlg:add_label(T("source"), 1, r, 1, 1)
  w.mode = add_dropdown(2, r, mode_items, mode_sel)
  r = r + 1

  local pos_items, pos_sel = {}, nil
  for i, p in ipairs(POSITIONS) do
    pos_items[#pos_items + 1] = { i, T("pos_" .. p) }
    if p == settings.pos then pos_sel = i end
  end
  dlg:add_label(T("position"), 1, r, 1, 1)
  w.pos = add_dropdown(2, r, pos_items, pos_sel)
  r = r + 1

  local ui_items, ui_sel = { { 0, T("ui_auto") } }, 0
  for i, u in ipairs(UI_LANGS) do
    ui_items[#ui_items + 1] = { i, u[2] }
    if u[1] == settings.ui then ui_sel = i end
  end
  dlg:add_label(T("ui_lang"), 1, r, 1, 1)
  w.ui = add_dropdown(2, r, ui_items, ui_sel)
  r = r + 1

  w.orig = dlg:add_check_box(T("show_orig"), settings.orig == "1", 1, r, 1, 1)
  w.full = dlg:add_check_box(T("full"), settings.full == "1", 2, r, 2, 1)
  r = r + 1

  w.gender = dlg:add_check_box(T("gender"), settings.gender == "1", 1, r, 1, 1)
  w.profanity = dlg:add_check_box(T("profanity"), settings.profanity == "1", 2, r, 2, 1)
  r = r + 1

  dlg:add_button(T("btn_start"), on_start, 1, r, 1, 1)
  dlg:add_button(T("btn_stop"), on_stop, 2, r, 1, 1)
  dlg:add_button(T("btn_apply"), on_apply, 3, r, 1, 1)
  r = r + 1

  w.status = dlg:add_label("", 1, r, 3, 1)
  r = r + 1

  dlg:add_label(T("engine_path"), 1, r, 1, 1)
  w.engine = dlg:add_text_input(settings.engine, 2, r, 2, 1)
  r = r + 1

  dlg:add_button(T("btn_launch"), on_launch, 1, r, 1, 1)
  dlg:add_button(T("btn_export"), on_export, 2, r, 1, 1)
  dlg:add_button(T("btn_refresh"), on_refresh, 3, r, 1, 1)
  r = r + 1

  dlg:add_button(T("btn_enable"), on_enable_intf, 1, r, 3, 1)

  dlg:show()
end

-- rebuilds the window when the interface language has changed; returns true if it did
local function apply_ui_change()
  if resolve_ui() == ui then return false end
  pcall(function() dlg:delete() end)
  dlg = nil
  build_dialog()
  return true
end

-- ── buttons ─────────────────────────────────────────────────────────────────
function on_start()
  read_widgets()
  save_settings()
  apply_ui_change()
  local resp = http_get(config_query(true))
  var_put(VAR_ON, true)
  set_status(resp and T("msg_on") or T("msg_on_wait"))
end

function on_stop()
  var_put(VAR_ON, false)
  engine_get("/config?on=0")
  set_status(T("msg_off"))
end

function on_apply()
  read_widgets()
  save_settings()
  apply_ui_change()
  local on = var_get(VAR_ON) and true or false
  local resp = http_get(config_query(on))
  set_status(resp and T("msg_saved") or T("msg_saved_down"))
end

function on_export()
  local resp = engine_get("/export")
  if not resp then
    set_status(T("msg_engine_down"))
    return
  end
  local kind, a, b = resp:match("^(%w+)\t([^\t]*)\t?(.*)$")
  if kind == "ok" then
    set_status(T("msg_exported", { n = esc(b), path = esc(a) }))
  else
    set_status("<font color='#c0392b'>" .. esc(a or resp) .. "</font>")
  end
end

function on_launch()
  read_widgets()
  save_settings()
  local cmd = settings.engine
  if cmd == "" then
    set_status(T("msg_need_path"))
    return
  end
  local windows = package.config:sub(1, 1) == "\\"
  local ok
  if windows then
    ok = pcall(os.execute, 'start "Live Translate" "' .. cmd .. '"')
  else
    ok = pcall(os.execute, '"' .. cmd .. '" >/dev/null 2>&1 &')
  end
  set_status(ok and T("msg_launching") or T("msg_launch_failed"))
end

function on_enable_intf()
  local extra = vlc.config.get("extraintf") or ""
  local have = false
  for m in extra:gmatch("[^:,]+") do
    if m == "luaintf" then have = true end
  end
  if not have then extra = (extra == "") and "luaintf" or (extra .. ":luaintf") end
  local prev = vlc.config.get("lua-intf") or ""
  vlc.config.set("extraintf", extra)
  vlc.config.set("lua-intf", INTF)
  local msg = T("msg_enabled")
  if prev ~= "" and prev ~= "dummy" and prev ~= INTF then
    msg = msg .. T("msg_replaced", { name = esc(prev) })
  end
  set_status(msg, true)
end

function on_refresh()
  set_status("")
end

-- ── extension lifecycle ─────────────────────────────────────────────────────
function activate()
  load_settings()
  build_dialog()
  set_status("")
end

function deactivate()
  if dlg then
    pcall(function() dlg:delete() end)
    dlg = nil
  end
end

function close()
  vlc.deactivate()
end
