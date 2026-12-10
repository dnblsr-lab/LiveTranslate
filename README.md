# Live Translate – real-time translated subtitles in VLC (local Whisper + LLM)

A VLC plugin that recognises speech in the video you are watching, translates it with a **local**
language model into the language of your choice and shows it as subtitles on the video.
Nothing leaves your computer (apart from downloading the models once).

![Live Translate in VLC](docs/screenshot_en.png)

```
 VLC ─────────────────────────────────────────────────────────────────┐
 │  View → Live Translate    (window: language, mode, Start/Stop, .srt)│  lua/extensions/live_translate.lua
 │  background module        (every 150 ms: "what time is it?" → OSD) │  lua/intf/live_translate_intf.lua
 └──────────────┬──────────────────────────────────────────────────────┘
                │ HTTP 127.0.0.1:8765
 Engine (Python)▼  engine/live_translate_engine.py
   audio ─► Whisper (faster-whisper / whisper.cpp) ─► LLM (Ollama / LM Studio / llama.cpp) ─► subtitles
```

**Why two parts?** VLC's Lua scripts have no access to audio samples, and Whisper + an LLM should not
run inside the player process anyway. So VLC handles the interface and the display, and a separate
engine does the heavy lifting.

## Two modes

| Mode | When | How it works | Subtitle delay |
|---|---|---|---|
| **File** (default for local files) | videos on disk/NAS | the engine reads the file's audio track **ahead** of playback (45 s by default) | **none** – the subtitle appears with the line |
| **System audio** (streams, discs, radio) | YouTube/IPTV in VLC, DVD | listens to what your speakers play (WASAPI loopback, Windows) | about 1.5–3 s after the sentence ends |

Seeking works: after a jump the engine starts from the new position (first subtitle after ~1–3 s), and
already processed parts are kept. Changing the target language does not re-run speech recognition –
only the existing lines are translated again.

## Requirements

- Windows 10/11 (Linux: see [below](#linux)), **VLC 3.0.x**
- **Python 3.10–3.12** (3.9+ works too) – from https://www.python.org, with "Add python.exe to PATH" ticked
- **Ollama** (https://ollama.com) or any other server with an OpenAI-compatible API (LM Studio, llama.cpp server)
- A translation model, by default `translategemma:12b` (~8 GB; fits a 16 GB graphics card)

## Installation (Windows)

1. Unpack the folder, e.g. to `C:\LiveTranslate` (best **without spaces or non-ASCII characters** in the path).
2. Run **`install.bat`** – it copies the plugin to `%APPDATA%\vlc\lua\`, creates a Python environment
   (`.venv`) and installs the dependencies.
3. Download the translation model:
   ```
   ollama pull translategemma:12b
   ```
4. Run **`start_engine.bat`**. The first start downloads the Whisper model (`small` ≈ 0.5 GB).
   The console shows, among others, `Speech recognition ready` and `LLM ready`.
5. **Once** in VLC: *View → Live Translate → "Enable subtitle module"*, then close VLC and start it again.
   (This sets `extraintf=luaintf` and `lua-intf=live_translate_intf` in VLC's preferences.)

## Usage

1. Run `start_engine.bat` (or the *"Start engine"* button in the plugin window).
2. Play a video → *View → Live Translate* → choose the language → **Start**.
3. You can close the plugin window – the subtitles keep working. **Stop** turns translation off.

Options in the window:
- **Translate to** – 36 languages from the list, or any other one typed in English (e.g. `Esperanto`).
- **Spoken language** – "Detect automatically" (the engine settles on the language after a few sentences) or a fixed one.
- **Audio source** – Automatic / File / System audio (see the table above).
- **Interface language** – Automatic (same as VLC) / English / Polski.
- **Also show the original** – the original text in brackets under the translation (great for learning a language).
- **Analyze the whole file** – the engine processes the video to the end regardless of playback and saves the `.srt` itself.
- **Save subtitles (.srt)** – saves what is already translated next to the video as `movie.en.srt`
  (VLC loads it automatically the next time you play the video).

## Interface language

The plugin, the on-screen messages, the engine console and the installer are available in **English** and **Polish**.

- **VLC window and on-screen messages** – by default the same language as VLC itself; you can change it in the
  window (*Interface language*). The choice is passed on to the engine.
- **Engine console** – system language by default; can be fixed in `engine\config.ini` (`[general] language = en`)
  or with `start_engine.bat --lang en`. A language set there is not overridden by VLC.
- **`install.bat` / `start_engine.bat`** – Windows display language; the `LT_LANG=en` (or `pl`) environment
  variable forces a language for both the scripts and the engine.

**Adding another language** – add a table of texts to `MESSAGES` in `engine/live_translate_engine.py`,
to `TEXT` in both `.lua` files (in the extension also a name column in `LANGS`, an entry in `UI_LANGS` and a few
`PROBES` – VLC's own translations of some of its strings, used to recognise VLC's language), and a block of
messages to the two `.bat` files. Pull requests are welcome.

## Models

**Speech recognition (Whisper)** – `[asr] model` in `engine\config.ini`:

| Model | Quality | On a CPU (8 cores) | Notes |
|---|---|---|---|
| `small` (default) | good | about 5–7× faster than real time | safe choice |
| `medium` | better | about 2× | needs a strong CPU |
| `large-v3-turbo` | best / fast | about 1.5–2× on a CPU | great on a GPU |

Every engine console line `🎙 … (28 s audio in 4.1 s, x6.8)` shows the headroom: the number after `x`
should stay well above 1.5. If `small` gives you e.g. `x6`, try `medium`.

**Translation (LLM)** – `[llm] model`:
- `translategemma:12b` (default) – a Google model specialised in translation (55 languages).
  The engine automatically uses its official prompt format.
- `translategemma:4b` – for weaker graphics cards.
- Any chat model (e.g. `gemma3:12b`, `qwen3:14b`, or a model tuned for your language) – the engine then uses a
  "subtitle translator" prompt with the previous lines as context. Reasoning ("thinking") models work (the `<think>`
  part is removed) but are slower – non-reasoning variants are a better choice.

## AMD graphics cards (Radeon)

- **LLM**: Ollama supports many Radeon cards on Windows (e.g. the RX 7000 series) – the translation model runs on the GPU.
- **Whisper**: `faster-whisper` uses the GPU only on NVIDIA cards (CUDA), so on a Radeon it runs on the **CPU** –
  with the `small` model that is plenty, and the whole GPU is left for the LLM.
- Want Whisper on a Radeon? Build **whisper.cpp** with Vulkan (`cmake -B build -DGGML_VULKAN=1`) and start its server, e.g.:
  ```
  whisper-server -m ggml-large-v3-turbo.bin -l auto --port 8080
  ```
  and in `config.ini`:
  ```ini
  [asr]
  backend = openai
  url = http://127.0.0.1:8080/inference
  ```
  (`-l auto` matters – without it the server assumes English.)

## Configuration – the most important options (`engine\config.ini`)

| Section / key | Meaning |
|---|---|
| `[general] language` | interface language of the engine: `auto`, `en`, `pl` |
| `[asr] backend` | `faster-whisper` (in-process), `openai` (external server), `dummy` (test without a model) |
| `[asr] initial_prompt` | a hint for Whisper, e.g. character names – improves their spelling |
| `[llm] url` / `model` | address of the OpenAI-compatible API and the model name (LM Studio: `http://127.0.0.1:1234/v1`) |
| `[subtitles] lookahead` | how many seconds analysis runs ahead of playback (file mode) |
| `[subtitles] max_line_chars`, `max_lines` | subtitle line breaking |
| `[file] audio_language` | with several audio tracks, pick one by language, e.g. `eng` |
| `[loopback] device` | part of the output device name, if you do not want the default one |

The port (`8765`) is also set at the top of both `.lua` files – change it in all three places.

## Troubleshooting

| Symptom | What to do |
|---|---|
| *"engine not responding"* on the video | run `start_engine.bat`; check http://127.0.0.1:8765/status in a browser |
| *"Subtitle module: not running"* in the window | click "Enable subtitle module" and **restart VLC** |
| *"LLM unavailable"* | is Ollama running (tray icon)? is the model downloaded (`ollama list`)? |
| *"analyzing audio…"* shows up too often | the computer cannot keep up – a smaller Whisper model or `beam_size = 1` |
| Subtitles too big / too small | VLC: *Tools → Preferences → Subtitles/OSD → Font size* (applies to these subtitles too) |
| No subtitles for audio files | the subtitles are drawn on the video – a pure audio file has nowhere to show them |
| Wrong audio track (dub + original) | `[file] audio_language = eng` or `audio_stream = 1` |
| System audio mode also picks up other apps | mute other sources or use file mode |
| Subtitles shown twice | a previously saved `movie.xx.srt` next to the video was loaded by VLC – disable it (*Subtitle → Sub Track → Disable*) or stop Live Translate |
| No subtitles at all | VLC: *Tools → Preferences → Subtitles/OSD* – on-screen display (OSD) must be enabled |

**Test without models:** `start_engine.bat --asr-backend dummy` – the engine does not recognise speech, it only
detects that "someone is speaking" and sends a test sentence to the LLM. This checks VLC + the LLM before you
download Whisper.

**Turning the module off for good:** *Tools → Preferences → (Show settings: All) → Interface → Main interfaces* →
untick "Lua interpreter".

## Linux

The engine and the plugin work on Linux too (tested with VLC 3.0.20); only the `.bat` scripts are Windows-specific:

```bash
mkdir -p ~/.local/share/vlc/lua/extensions ~/.local/share/vlc/lua/intf
cp vlc/lua/extensions/live_translate.lua ~/.local/share/vlc/lua/extensions/
cp vlc/lua/intf/live_translate_intf.lua ~/.local/share/vlc/lua/intf/
python3 -m venv .venv && .venv/bin/pip install -r engine/requirements.txt
.venv/bin/python engine/live_translate_engine.py
```

The system-audio mode was written for Windows (WASAPI) and has not been tested on Linux.

## Limitations

- Tested with VLC 3.0.x. VLC 4 has a different Lua API – the code has a compatibility path, but it was not tested.
- Quality depends on Whisper: music and overlapping voices reduce accuracy; the silence filter (VAD) and a filter
  for typical "hallucinations" (e.g. *"Thanks for watching"*) cut most of the junk.
- VLC's on-screen text has no styles (colours, italics) – it is plain text with an outline.

## Files

```
LiveTranslate/
├─ install.bat                  installation (plugin + Python + dependencies)
├─ start_engine.bat             starts the engine
├─ engine/
│  ├─ live_translate_engine.py  engine: audio → Whisper → LLM → HTTP server for VLC
│  ├─ config.ini                configuration (with comments)
│  └─ requirements.txt
├─ vlc/lua/
│  ├─ extensions/live_translate.lua   window in the View menu
│  └─ intf/live_translate_intf.lua    subtitle display (runs in the background)
└─ docs/                        screenshots
```

Engine API (for the curious): `/status`, `/config?on=1&lang=en&src=auto&mode=auto&pos=bottom&ui=en`,
`/sub?uri=…&t=…` (used by the subtitle module), `/export`.
