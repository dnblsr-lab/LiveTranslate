# Changelog

## 1.2.0
- **Wider translation context:** the model now gets the previous lines with their translations
  (`[context] previous_lines`, 4), the following lines in file mode (`next_lines`, 2 – a line is translated once
  the lines after it are known, unless it is coming up soon) and a list of recurring names (`names`).
- **Speaker gender:** guessed from the voice pitch of each line (YIN, median pitch: < 155 Hz man, > 170 Hz woman;
  unclear voices, music and two-voice lines get no hint). Chat models get `[woman]` / `[man]` labels, TranslateGemma
  a sentence in its prompt; its batches keep one gender. New checkbox *Detect speaker gender*; `/status` and the
  window show how many lines were recognised as women / men / unknown; the console marks lines with `[F]` / `[M]`.
- **5.1 / 7.1 audio:** only the center (dialogue) channel is analysed (`[file] center_channel = auto | off`) –
  music and effects from the other channels no longer reach Whisper.
- **Swearing:** new checkbox *Keep swearing (no censoring)* (`[llm] keep_profanity`) – an instruction to translate
  profanity as strongly as the original.
- TranslateGemma's prompt hints can be switched off (`[llm] translategemma_hints = false`); TranslateGemma also
  sees the previous lines (they are translated with the batch and dropped from the result).
- Changing the gender or swearing option re-translates the lines (speech is not recognised again).
- Prompt: names are kept but may be inflected (Polish *Froda, Frodzie*); labels a model echoes back are removed.
- Config: `[llm] context_lines` was replaced by `[context] previous_lines` – carry your edits over to the new
  `config.ini`.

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
