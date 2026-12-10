# Changelog

## 1.1.0
- English interface: VLC window, on-screen messages, engine console, installer scripts, README
  (Polish is still available – `README.pl.md`).
- Interface language follows VLC automatically; it can be changed in the window
  (*Interface language*), in `config.ini` (`[general] language`) or with `--lang` / `LT_LANG`.
- The default target language is now the interface language (`[subtitles] target = auto`).
- Fix: on systems where VLC uses a locale with a decimal comma (e.g. Polish or German Linux),
  the playback time reached the engine as `12,345` and was read as 0 – subtitles lost sync.
- Fix: the "engine not responding" message no longer flickers while the engine is down.
- Code comments in English, `.gitignore`, screenshots in `docs/`.

## 1.0.0
- First version: Lua extension + subtitle module for VLC 3.x, Python engine
  (faster-whisper / whisper.cpp server + OpenAI-compatible LLM, TranslateGemma by default),
  look-ahead file mode, system-audio live mode, `.srt` export.
