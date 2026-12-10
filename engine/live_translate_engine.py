#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Live Translate – real-time translated subtitles for VLC (engine).

    video audio ──► Whisper (speech recognition) ──► local LLM (translation) ──► subtitles in VLC

Modes:
  file      – a local file is playing: the engine decodes its audio track AHEAD of playback,
              so a subtitle appears exactly when the line is spoken.
  loopback  – system audio (WASAPI loopback): for streams, discs, radio…
              Subtitles appear ~1.5–3 s after the end of a sentence.

VLC talks to the engine through a local HTTP server (default 127.0.0.1:8765) used by two Lua
scripts: lua/intf/live_translate_intf.lua (display) and lua/extensions/live_translate.lua (menu).

Usage:  python live_translate_engine.py [--config config.ini] [--lang en|pl] [-v]
"""
from __future__ import annotations

import argparse
import bisect
import collections
import configparser
import io
import itertools
import json
import logging
import math
import os
import re
import sys
import textwrap
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Optional, Tuple

import numpy as np

VERSION = "1.1.0"
SR = 16000  # Whisper works on 16 kHz mono

log = logging.getLogger("live-translate")

# ─────────────────────────────────────────────────────────────────────────────
# User interface languages (console messages + on-screen status lines).
# To add a language: add a table here, a matching table in both Lua scripts,
# and the language to LANGUAGE_NAMES.
# ─────────────────────────────────────────────────────────────────────────────
LANGUAGE_NAMES = {"en": "English", "pl": "polski"}

MESSAGES: Dict[str, Dict[str, str]] = {
    "en": {
        "asr_loading": "Loading Whisper model: {desc} – it is downloaded from the internet on first run…",
        "asr_http": "Speech recognition over HTTP: {desc}",
        "asr_http_desc": "server {url} ({model})",
        "asr_dummy_desc": "dummy (test – detects sound only, no speech recognition)",
        "asr_ready": "Speech recognition ready: {desc}",
        "asr_load_failed": "Could not load the speech model: {e}",
        "asr_thread_error": "Error in the speech recognition thread: {e}",
        "asr_error_log": "Speech recognition: {e}",
        "asr_window": "🎙 {a}–{b}  ({audio:.0f} s audio in {dt:.1f} s, x{rtf:.1f}) → {n} lines",
        "err_unknown_backend": "Unknown ASR backend: {backend!r} (available: faster-whisper, openai, dummy)",
        "err_no_audio": "the file has no audio track",
        "err_seek": "the source cannot be seeked ({e})",
        "err_open_audio": "cannot open the audio ({e})",
        "err_decode": "audio decoding error ({e})",
        "err_no_soundcard": "the 'soundcard' module is missing (pip install soundcard)",
        "err_loopback": "system audio is unavailable: {e}",
        "err_llm_connect": "cannot connect to {base} – is Ollama/LM Studio running? ({reason})",
        "err_llm_model": "model '{model}' is not available ({hint}); available: {ids}",
        "err_llm_response": "unexpected LLM response: {data}",
        "err_count_mismatch": "the number of translations does not match the number of lines",
        "hint_load_model": "load the model in the server",
        "audio_desc": "track #{index} ({lang}, {codec})",
        "audio_info": "Audio: {desc}, length {dur}",
        "open_failed_log": "Cannot open {title}: {e}",
        "decode_failed_log": "Decoding {title} @ {ts}: {e}",
        "lang_detected": "Spoken language: {lang} (detected automatically)",
        "file_done": "✔ The whole file has been analyzed ({dur}).",
        "listening": "🎧 Listening to: {desc}",
        "llm_connected": "LLM: {desc} – connected, warming up the model…",
        "llm_ready": "LLM ready ({sec:.1f} s): {src!r} → {out!r}",
        "llm_warmup_failed": "LLM: warm-up failed: {e}",
        "session_new": "▶ New session [{mode}]: {title}",
        "mode_file": "file, look-ahead",
        "mode_live": "system audio, live",
        "settings_log": "⚙ Settings: {state} | to: {target} | speech: {src} | mode: {mode} | position: {pos}{extra}",
        "state_on": "ON",
        "state_off": "off",
        "with_original": " | with original",
        "whole_file": " | whole file",
        "ui_changed": "Interface language: {lang}",
        "st_loading_asr": "Live Translate: loading the speech recognition model…",
        "st_asr_failed": "Live Translate: speech model error – see the engine window",
        "st_asr_error": "Live Translate: speech recognition error – {msg}",
        "st_llm_unavailable": "Live Translate: LLM unavailable – {msg}",
        "st_translating": "Live Translate: translating…",
        "st_analyzing": "Live Translate: analyzing audio…",
        "st_error": "Live Translate: {msg}",
        "status_loading": "loading…",
        "status_ready": "ready",
        "status_error": "ERROR: {msg}",
        "status_checking": "checking…",
        "exp_none": "No subtitles to save – play a video with translation turned on first.",
        "exp_none_translated": "No subtitle has been translated yet.",
        "exp_saved": "💾 Saved {n} subtitles: {path}",
        "exp_write_failed": "Cannot write {path} ({e})",
        "exp_failed": "Could not save the .srt file.",
        "http_error": "Error while handling {path}",
        "cli_desc": "Live Translate – real-time subtitle engine for VLC",
        "cli_config": "configuration file",
        "cli_port": "server port (default: from config.ini)",
        "cli_asr_backend": "faster-whisper | openai | dummy",
        "cli_asr_model": "Whisper model, e.g. small, medium, large-v3-turbo",
        "cli_device": "auto | cpu | cuda",
        "cli_llm_url": "OpenAI-compatible API URL, e.g. http://127.0.0.1:11434/v1",
        "cli_llm_model": "LLM model name, e.g. translategemma:12b",
        "cli_lang": "interface language: auto | en | pl",
        "cli_verbose": "more logging",
        "port_busy": "Cannot open port {host}:{port} ({e}). Is the engine already running?",
        "banner_title": " Live Translate {v} – real-time subtitle engine for VLC",
        "banner_server": " Server:  http://{host}:{port}/status",
        "banner_asr": " Speech:  {backend} {model}",
        "banner_llm": " LLM:     {desc}",
        "banner_config": " Config:  {path}",
        "banner_default": "(defaults)",
        "banner_lang": " Lang:    {lang}",
        "banner_hint": " In VLC: View → Live Translate → Start.   Quit: Ctrl+C",
        "shutting_down": "Shutting down…",
    },
    "pl": {
        "asr_loading": "Ładuję model Whisper: {desc} – przy pierwszym uruchomieniu zostanie pobrany z internetu…",
        "asr_http": "Rozpoznawanie mowy przez HTTP: {desc}",
        "asr_http_desc": "serwer {url} ({model})",
        "asr_dummy_desc": "dummy (test – wykrywanie dźwięku bez rozpoznawania mowy)",
        "asr_ready": "Rozpoznawanie mowy gotowe: {desc}",
        "asr_load_failed": "Nie udało się załadować modelu mowy: {e}",
        "asr_thread_error": "Błąd w wątku rozpoznawania mowy: {e}",
        "asr_error_log": "Rozpoznawanie mowy: {e}",
        "asr_window": "🎙 {a}–{b}  ({audio:.0f} s audio w {dt:.1f} s, x{rtf:.1f}) → {n} kwestii",
        "err_unknown_backend": "Nieznany backend ASR: {backend!r} (dostępne: faster-whisper, openai, dummy)",
        "err_no_audio": "plik nie ma ścieżki dźwiękowej",
        "err_seek": "nie da się przewinąć źródła ({e})",
        "err_open_audio": "nie mogę otworzyć dźwięku ({e})",
        "err_decode": "błąd dekodowania dźwięku ({e})",
        "err_no_soundcard": "brak modułu 'soundcard' (pip install soundcard)",
        "err_loopback": "dźwięk systemowy niedostępny: {e}",
        "err_llm_connect": "brak połączenia z {base} – czy Ollama/LM Studio działa? ({reason})",
        "err_llm_model": "model '{model}' niedostępny ({hint}); dostępne: {ids}",
        "err_llm_response": "nieoczekiwana odpowiedź LLM: {data}",
        "err_count_mismatch": "liczba tłumaczeń nie zgadza się z liczbą linii",
        "hint_load_model": "wczytaj model w serwerze",
        "audio_desc": "ścieżka #{index} ({lang}, {codec})",
        "audio_info": "Audio: {desc}, długość {dur}",
        "open_failed_log": "Nie mogę otworzyć {title}: {e}",
        "decode_failed_log": "Dekodowanie {title} @ {ts}: {e}",
        "lang_detected": "Język mowy: {lang} (wykryty automatycznie)",
        "file_done": "✔ Cały plik przeanalizowany ({dur}).",
        "listening": "🎧 Słucham: {desc}",
        "llm_connected": "LLM: {desc} – połączono, rozgrzewam model…",
        "llm_ready": "LLM gotowy ({sec:.1f} s): {src!r} → {out!r}",
        "llm_warmup_failed": "LLM: rozgrzewka nieudana: {e}",
        "session_new": "▶ Nowa sesja [{mode}]: {title}",
        "mode_file": "plik, z wyprzedzeniem",
        "mode_live": "dźwięk systemowy, na żywo",
        "settings_log": "⚙ Ustawienia: {state} | na: {target} | mowa: {src} | tryb: {mode} | pozycja: {pos}{extra}",
        "state_on": "WŁĄCZONE",
        "state_off": "wyłączone",
        "with_original": " | z oryginałem",
        "whole_file": " | cały plik",
        "ui_changed": "Język interfejsu: {lang}",
        "st_loading_asr": "Live Translate: ładuję model rozpoznawania mowy…",
        "st_asr_failed": "Live Translate: błąd modelu mowy – szczegóły w oknie silnika",
        "st_asr_error": "Live Translate: błąd rozpoznawania mowy – {msg}",
        "st_llm_unavailable": "Live Translate: LLM niedostępny – {msg}",
        "st_translating": "Live Translate: tłumaczę…",
        "st_analyzing": "Live Translate: analizuję dźwięk…",
        "st_error": "Live Translate: {msg}",
        "status_loading": "ładowanie…",
        "status_ready": "gotowy",
        "status_error": "BŁĄD: {msg}",
        "status_checking": "sprawdzam…",
        "exp_none": "Brak napisów do zapisania – najpierw odtwórz film z włączonym tłumaczeniem.",
        "exp_none_translated": "Żaden napis nie jest jeszcze przetłumaczony.",
        "exp_saved": "💾 Zapisano {n} napisów: {path}",
        "exp_write_failed": "Nie mogę zapisać {path} ({e})",
        "exp_failed": "Nie udało się zapisać pliku .srt.",
        "http_error": "Błąd obsługi {path}",
        "cli_desc": "Live Translate – silnik napisów na żywo dla VLC",
        "cli_config": "plik konfiguracyjny",
        "cli_port": "port serwera (domyślnie z config.ini)",
        "cli_asr_backend": "faster-whisper | openai | dummy",
        "cli_asr_model": "model Whispera, np. small, medium, large-v3-turbo",
        "cli_device": "auto | cpu | cuda",
        "cli_llm_url": "adres API zgodnego z OpenAI, np. http://127.0.0.1:11434/v1",
        "cli_llm_model": "nazwa modelu LLM, np. translategemma:12b",
        "cli_lang": "język interfejsu: auto | en | pl",
        "cli_verbose": "więcej logów",
        "port_busy": "Nie mogę otworzyć portu {host}:{port} ({e}). Czy silnik nie jest już uruchomiony?",
        "banner_title": " Live Translate {v} – silnik napisów na żywo dla VLC",
        "banner_server": " Serwer:  http://{host}:{port}/status",
        "banner_asr": " Mowa:    {backend} {model}",
        "banner_llm": " LLM:     {desc}",
        "banner_config": " Konfig:  {path}",
        "banner_default": "(domyślna)",
        "banner_lang": " Język:   {lang}",
        "banner_hint": " W VLC: Widok → Live Translate → Start.   Zamknięcie: Ctrl+C",
        "shutting_down": "Zamykam…",
    },
}

# Current interface language. "locked" = set explicitly (config/CLI), so VLC must not override it.
UI = {"lang": "en", "locked": False}


def tr(key: str, **kw) -> str:
    """Returns a message in the current interface language (falls back to English)."""
    s = MESSAGES.get(UI["lang"], {}).get(key) or MESSAGES["en"].get(key) or key
    if not kw:
        return s
    try:
        return s.format(**kw)
    except (KeyError, IndexError, ValueError):
        return s


def set_ui_lang(code: Optional[str], from_client: bool = False) -> bool:
    """Switches the interface language; returns True if it changed."""
    code = (code or "").strip().lower()[:2]
    if code not in MESSAGES or (from_client and UI["locked"]) or code == UI["lang"]:
        return False
    UI["lang"] = code
    return True


def detect_system_lang() -> str:
    """LT_LANG env var > Windows UI language > LANGUAGE/LC_ALL/LC_MESSAGES/LANG > English."""
    forced = os.environ.get("LT_LANG", "").strip().lower()[:2]
    if forced in MESSAGES:
        return forced
    if os.name == "nt":
        try:
            import ctypes
            primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
            return {0x15: "pl"}.get(primary, "en")  # 0x15 = LANG_POLISH
        except Exception:
            pass
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(var, "").strip()
        if v:
            code = v.split(":")[0][:2].lower()
            return code if code in MESSAGES else "en"
    return "en"


# ─────────────────────────────────────────────────────────────────────────────
# Languages for speech/translation: ISO code (as used by Whisper) → English name (for the LLM)
# ─────────────────────────────────────────────────────────────────────────────
LANGS: Dict[str, str] = {
    "pl": "Polish", "en": "English", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian",
    "pt": "Portuguese", "nl": "Dutch", "uk": "Ukrainian", "ru": "Russian", "cs": "Czech", "sk": "Slovak",
    "hu": "Hungarian", "ro": "Romanian", "bg": "Bulgarian", "hr": "Croatian", "sr": "Serbian",
    "sl": "Slovenian", "lt": "Lithuanian", "lv": "Latvian", "et": "Estonian", "fi": "Finnish",
    "sv": "Swedish", "no": "Norwegian", "da": "Danish", "el": "Greek", "tr": "Turkish", "he": "Hebrew",
    "ar": "Arabic", "hi": "Hindi", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "vi": "Vietnamese",
    "th": "Thai", "id": "Indonesian",
}
NAME_TO_CODE = {v.lower(): k for k, v in LANGS.items()}


def lang_name(code: Optional[str]) -> str:
    if not code:
        return "the original language"
    code = code.lower()
    if code in LANGS:
        return LANGS[code]
    return code.capitalize()


def lang_code(value: Optional[str]) -> Optional[str]:
    """Normalizes 'english' / 'en' / 'EN' → 'en' (whisper servers report it differently)."""
    if not value:
        return None
    v = value.strip().lower()
    if v in LANGS or len(v) <= 3:
        return v
    return NAME_TO_CODE.get(v, v)


# ─────────────────────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────────────────────
DEFAULT_CONFIG = {
    "general": {"language": "auto"},
    "server": {"host": "127.0.0.1", "port": "8765"},
    "asr": {
        "backend": "faster-whisper", "model": "small", "device": "auto", "compute_type": "auto",
        "cpu_threads": "0", "beam_size": "3", "vad": "true", "context_prompt": "true",
        "initial_prompt": "", "url": "http://127.0.0.1:8080/v1/audio/transcriptions", "api_key": "",
    },
    "llm": {
        "url": "http://127.0.0.1:11434/v1", "model": "translategemma:12b", "api_key": "",
        "temperature": "0.1", "timeout": "120", "prompt_style": "auto", "batch_size": "6",
        "context_lines": "3",
    },
    "subtitles": {
        "target": "auto", "source": "auto", "position": "bottom", "show_original": "false",
        "max_line_chars": "42", "max_lines": "3", "min_duration": "1.2", "chars_per_second": "17",
        "lookahead": "45",
    },
    "file": {"audio_stream": "auto", "audio_language": ""},
    "loopback": {"device": "", "commit_delay": "1.2", "max_lag": "10"},
}


class Config:
    def __init__(self, path: Optional[str] = None):
        self.cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), interpolation=None)
        self.cp.read_dict(DEFAULT_CONFIG)
        self.path = path
        if path and os.path.exists(path):
            self.cp.read(path, encoding="utf-8-sig")

    def s(self, sec: str, key: str) -> str:
        return self.cp.get(sec, key, fallback="").strip()

    def i(self, sec: str, key: str) -> int:
        return int(float(self.s(sec, key) or 0))

    def f(self, sec: str, key: str) -> float:
        return float(self.s(sec, key) or 0)

    def b(self, sec: str, key: str) -> bool:
        return self.s(sec, key).lower() in ("1", "true", "yes", "on", "tak")

    def set(self, sec: str, key: str, value) -> None:
        self.cp.set(sec, key, str(value))


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
def uri_to_path(uri: str) -> Optional[str]:
    """file:///C:/Movies/a%20b.mkv → C:\\Movies\\a b.mkv (None for non-file URIs)."""
    p = urllib.parse.urlsplit(uri)
    if p.scheme.lower() != "file":
        return None
    path = urllib.parse.unquote(p.path)
    if os.name == "nt":
        if p.netloc and p.netloc.lower() != "localhost":  # UNC network share
            return "\\\\" + p.netloc + path.replace("/", "\\")
        if re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
        return path.replace("/", "\\")
    return path


def fmt_ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def srt_ts(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def wrap_text(text: str, width: int, max_lines: int) -> str:
    text = " ".join(text.split())
    if not text:
        return ""
    lines = textwrap.wrap(text, width=width, break_long_words=False) or [text]
    if len(lines) > max_lines:  # too long – widen the lines instead of cutting the text
        w = int(math.ceil(len(text) / max_lines)) + 4
        lines = textwrap.wrap(text, width=w, break_long_words=False) or [text]
    return "\n".join(lines)


def norm_text(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


def resample_to_16k(x: np.ndarray, rate: int) -> np.ndarray:
    if rate == SR or len(x) == 0:
        return x.astype(np.float32, copy=False)
    if rate % SR == 0:  # e.g. 48 kHz → 16 kHz: averaging (simple anti-aliasing) + decimation
        k = rate // SR
        n = len(x) // k * k
        return x[:n].reshape(-1, k).mean(axis=1).astype(np.float32)
    n_out = int(round(len(x) * SR / rate))
    return np.interp(np.linspace(0, len(x) - 1, n_out), np.arange(len(x)), x).astype(np.float32)


# ─────────────────────────────────────────────────────────────────────────────
# Speech recognition (ASR)
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class Seg:
    start: float
    end: float
    text: str
    no_speech_prob: float = 0.0
    avg_logprob: float = 0.0
    compression_ratio: float = 1.0


# Typical Whisper "hallucinations" on silence/music (incl. the famous Polish "Napisy stworzone przez społeczność Amara.org")
HALLU_RE = re.compile(
    r"(amara\.org|thanks? (you )?for watching|please subscribe|like and subscribe|subtitles? by|"
    r"napisy (stworzone|wykonane|przygotowane)|dzi[eę]kuj[eę] za (uwag[eę]|obejrzenie)|dzi[eę]ki za obejrzenie|"
    r"untertitel (im auftrag|der amara|von)|sous-titr|subt[ií]tulos (realizados|por)|"
    r"редактор субтитров|корректор|продолжение следует|ご視聴ありがとうございました)",
    re.IGNORECASE,
)


def is_hallucination(seg: Seg) -> bool:
    t = seg.text.strip()
    if not t or re.fullmatch(r"[\W_]+", t):
        return True
    if re.fullmatch(r"[\[\(\*♪♫].*[\]\)\*♪♫]", t):  # [Music], (laughs), ♪ ... ♪
        return True
    if seg.no_speech_prob > 0.6 and seg.avg_logprob < -1.0:
        return True
    if seg.compression_ratio > 2.6:  # looping repetitions
        return True
    if len(t) < 90 and HALLU_RE.search(t):
        return True
    return False


def split_long(seg: Seg, max_chars: int) -> List[Tuple[float, float, str]]:
    """Splits a too-long segment into shorter subtitles (sentences → commas → words);
    time is distributed proportionally to text length."""
    text = " ".join(seg.text.split())
    if len(text) <= max_chars:
        return [(seg.start, seg.end, text)]

    def by_words(s: str) -> List[str]:
        out, cur = [], ""
        for wd in s.split():
            if cur and len(cur) + 1 + len(wd) > max_chars:
                out.append(cur)
                cur = wd
            else:
                cur = f"{cur} {wd}".strip()
        if cur:
            out.append(cur)
        return out

    pieces: List[str] = []
    for sent in re.split(r"(?<=[.!?…])\s+", text):
        if len(sent) <= max_chars:
            pieces.append(sent)
            continue
        buf = ""
        for part in re.split(r"(?<=[,;:])\s+", sent):
            if buf and len(buf) + 1 + len(part) > max_chars:
                pieces.extend(by_words(buf) if len(buf) > max_chars else [buf])
                buf = part
            else:
                buf = f"{buf} {part}".strip()
        if buf:
            pieces.extend(by_words(buf) if len(buf) > max_chars else [buf])
    merged: List[str] = []  # glue very short pieces to a neighbour
    for p in pieces:
        if merged and (len(p) < 12 or len(merged[-1]) < 12) and len(merged[-1]) + 1 + len(p) <= max_chars:
            merged[-1] = merged[-1] + " " + p
        else:
            merged.append(p)
    total = sum(len(p) for p in merged) or 1
    dur = max(0.1, seg.end - seg.start)
    out, t = [], seg.start
    for p in merged:
        d = dur * len(p) / total
        out.append((t, t + d, p))
        t += d
    return out


class FasterWhisperASR:
    """Whisper running in-process (CTranslate2). CPU works everywhere; GPU only on NVIDIA/CUDA."""

    def __init__(self, cfg: Config):
        from faster_whisper import WhisperModel  # imported here – loading takes a moment

        device = cfg.s("asr", "device").lower() or "auto"
        compute = cfg.s("asr", "compute_type").lower() or "auto"
        if device == "auto":
            device = "cpu"
            try:
                import ctranslate2
                if ctranslate2.get_cuda_device_count() > 0:
                    device = "cuda"
            except Exception:
                pass
        if compute == "auto":
            compute = "float16" if device == "cuda" else "int8"
        threads = cfg.i("asr", "cpu_threads")
        if threads <= 0:
            threads = max(2, min(8, (os.cpu_count() or 4) // 2))
        self.model_name = cfg.s("asr", "model") or "small"
        self.desc = f"faster-whisper {self.model_name} ({device}, {compute})"
        log.info(tr("asr_loading", desc=self.desc))
        self.model = WhisperModel(self.model_name, device=device, compute_type=compute,
                                  cpu_threads=threads if device == "cpu" else 0)
        self.beam = max(1, cfg.i("asr", "beam_size"))
        self.vad = cfg.b("asr", "vad")
        self.user_prompt = cfg.s("asr", "initial_prompt")
        # warm-up (the first call tends to be slow); segments are a generator – they must be consumed
        list(self.model.transcribe(np.zeros(SR, dtype=np.float32), language="en", beam_size=1, vad_filter=False)[0])

    def transcribe(self, audio: np.ndarray, language: Optional[str] = None, prompt: Optional[str] = None):
        full_prompt = " ".join(p for p in (self.user_prompt, prompt) if p) or None
        kw = dict(language=language or None, beam_size=self.beam, vad_filter=self.vad,
                  condition_on_previous_text=False, initial_prompt=full_prompt, word_timestamps=False)
        if self.vad:
            kw["vad_parameters"] = {"min_silence_duration_ms": 400, "speech_pad_ms": 250}
        segments, info = self.model.transcribe(audio, **kw)
        out = [Seg(float(s.start), float(s.end), s.text.strip(), float(s.no_speech_prob or 0),
                   float(s.avg_logprob or 0), float(s.compression_ratio or 1)) for s in segments]
        return out, lang_code(info.language) or language, float(info.language_probability or 0.0)


def _multipart(fields: Dict[str, str], file_field: str, filename: str, data: bytes, ctype: str):
    boundary = "----LiveTranslate" + uuid.uuid4().hex
    chunks = []
    for k, v in fields.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
    chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
                  f"Content-Type: {ctype}\r\n\r\n".encode("utf-8") + data + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def to_wav_bytes(audio: np.ndarray) -> bytes:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    return bio.getvalue()


def _opener_for(url: str):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1"):  # local services – bypass any system proxy
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


class HttpASR:
    """External server compatible with OpenAI /v1/audio/transcriptions – e.g. whisper.cpp server
    (its Vulkan backend runs on AMD Radeon cards), speaches, LocalAI."""

    def __init__(self, cfg: Config):
        self.url = cfg.s("asr", "url")
        self.model = cfg.s("asr", "model") or "whisper-1"
        self.key = cfg.s("asr", "api_key")
        self.user_prompt = cfg.s("asr", "initial_prompt")
        self.opener = _opener_for(self.url)
        log.info(tr("asr_http", desc=self.desc))

    @property
    def desc(self) -> str:  # a property, so it follows interface language changes
        return tr("asr_http_desc", url=self.url, model=self.model)

    def transcribe(self, audio: np.ndarray, language: Optional[str] = None, prompt: Optional[str] = None):
        fields = {"model": self.model, "response_format": "verbose_json", "temperature": "0"}
        if language:
            fields["language"] = language
        p = " ".join(x for x in (self.user_prompt, prompt) if x)
        if p:
            fields["prompt"] = p
        body, ctype = _multipart(fields, "file", "audio.wav", to_wav_bytes(audio), "audio/wav")
        headers = {"Content-Type": ctype}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        with self.opener.open(req, timeout=120) as r:
            data = json.loads(r.read().decode("utf-8"))
        segs = []
        for s in data.get("segments") or []:
            try:
                segs.append(Seg(float(s["start"]), float(s["end"]), str(s.get("text", "")).strip(),
                                float(s.get("no_speech_prob") or 0), float(s.get("avg_logprob") or 0),
                                float(s.get("compression_ratio") or 1)))
            except (KeyError, TypeError, ValueError):
                continue
        if not segs and str(data.get("text", "")).strip():
            segs = [Seg(0.0, len(audio) / SR, str(data["text"]).strip())]
        return segs, lang_code(data.get("language")) or language, 1.0


class DummyASR:
    """Diagnostic mode: no model, only detects passages louder than silence.
    Lets you check VLC + the LLM without downloading Whisper."""

    def __init__(self, cfg: Optional[Config] = None):
        self.n = 0

    @property
    def desc(self) -> str:  # a property, so it follows interface language changes
        return tr("asr_dummy_desc")

    def transcribe(self, audio: np.ndarray, language: Optional[str] = None, prompt: Optional[str] = None):
        hop = int(0.03 * SR)
        n = len(audio) // hop
        if n == 0:
            return [], language or "en", 1.0
        rms = np.sqrt(np.mean(audio[: n * hop].reshape(n, hop) ** 2, axis=1))
        active = rms > max(0.02, 0.25 * float(np.percentile(rms, 95)))
        segs, i = [], 0
        while i < n:
            if not active[i]:
                i += 1
                continue
            j = i
            while j < n and (active[j] or active[j: j + 14].any()):  # bridge gaps shorter than ~0.4 s
                j += 1
            a, b = i * 0.03, j * 0.03
            if b - a >= 0.3:
                self.n += 1
                segs.append(Seg(a, b, f"This is test sentence number {self.n}, it lasts {b - a:.1f} seconds."))
            i = j
        return segs, language or "en", 1.0


def make_asr(cfg: Config):
    backend = cfg.s("asr", "backend").lower()
    if backend in ("faster-whisper", "faster_whisper", "local", ""):
        return FasterWhisperASR(cfg)
    if backend in ("openai", "http", "whisper.cpp", "whispercpp"):
        return HttpASR(cfg)
    if backend in ("dummy", "test"):
        return DummyASR(cfg)
    raise ValueError(tr("err_unknown_backend", backend=backend))


def decide_commit(segs: List[Seg], dur: float, is_last: bool, margin: float):
    """Sliding window: only segments ending before the end-of-window margin are committed
    (the last one may have been cut mid-word). Returns (seconds_committed, segments),
    or (0, None) when the window should be retried with a longer one."""
    if is_last:
        return dur, segs
    limit = dur - margin
    kept = [s for s in segs if s.end <= limit]
    rest = [s for s in segs if s.end > limit]
    if kept:
        to = max(kept[-1].end, min(rest[0].start - 0.2, limit)) if rest else max(kept[-1].end, dur - 1.0)
        return max(to, 0.5), kept
    if rest:
        first = rest[0]
        if first.start > 1.0:  # speech starts later – commit the silence before it
            return max(first.start - 0.2, 0.5), []
        if dur < 20:  # one long utterance in a short window – retry with a longer one
            return 0.0, None
        return max(first.end, 0.5), [first]
    return max(dur - 1.0, 0.5), []


# ─────────────────────────────────────────────────────────────────────────────
# Audio sources
# ─────────────────────────────────────────────────────────────────────────────
class FileAudioReader:
    """Decodes a file's audio track (PyAV/FFmpeg) to 16 kHz mono, with buffering and seeking."""

    def __init__(self, src: str, stream_pref: str = "auto", lang_pref: str = ""):
        import av  # PyAV is a dependency of faster-whisper

        self.av = av
        try:
            self.container = av.open(src, mode="r", metadata_errors="ignore")
        except TypeError:  # PyAV >= 15 no longer has this parameter
            self.container = av.open(src, mode="r")
        streams = list(self.container.streams.audio)
        if not streams:
            raise RuntimeError(tr("err_no_audio"))
        stream = None
        if stream_pref.isdigit() and int(stream_pref) < len(streams):
            stream = streams[int(stream_pref)]
        if stream is None and lang_pref:
            want = lang_pref.lower()
            for s in streams:
                if (s.metadata.get("language") or "").lower().startswith(want):
                    stream = s
                    break
        if stream is None:
            try:
                stream = self.container.streams.best("audio")
            except Exception:
                stream = None
        self.stream = stream or streams[0]
        self.tb = float(self.stream.time_base)
        if self.stream.start_time is not None:
            self.t0 = float(self.stream.start_time * self.stream.time_base)
        elif self.container.start_time:
            self.t0 = self.container.start_time / 1_000_000
        else:
            self.t0 = 0.0
        if self.stream.duration:
            self.duration = float(self.stream.duration * self.stream.time_base)
        elif self.container.duration:
            self.duration = self.container.duration / 1_000_000
        else:
            self.duration = None
        lang = self.stream.metadata.get("language") or "?"
        self.desc = tr("audio_desc", index=self.stream.index, lang=lang, codec=self.stream.codec_context.name)
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_start: Optional[float] = None
        self.eof = False
        self.gen = None
        self.seek_target = 0.0

    @property
    def buf_end(self) -> float:
        return (self.buf_start or 0.0) + len(self.buf) / SR

    def _seek(self, t: float) -> None:
        self.seek_target = max(0.0, t - 0.3)
        try:
            self.container.seek(int((self.seek_target + self.t0) / self.tb), stream=self.stream,
                                backward=True, any_frame=False)
        except Exception as e:
            if t > 1.0:
                raise RuntimeError(tr("err_seek", e=e))
        self.gen = self.container.decode(self.stream)
        self.resampler = self.av.AudioResampler(format="s16", layout="mono", rate=SR)
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_start = None
        self.eof = False

    def _append(self, frames) -> None:
        arrs = [f.to_ndarray().reshape(-1) for f in frames]
        if arrs:
            self.buf = np.concatenate([self.buf] + [a.astype(np.float32) / 32768.0 for a in arrs])

    def _decode_more(self) -> None:
        try:
            frame = next(self.gen)
        except StopIteration:
            self.eof = True
            try:
                self._append(self.resampler.resample(None))
            except Exception:
                pass
            return
        except self.av.error.InvalidDataError:
            return
        if self.buf_start is None:
            self.buf_start = (float(frame.pts * frame.time_base) - self.t0) if frame.pts is not None else self.seek_target
        frame.pts = None
        try:
            out = self.resampler.resample(frame)
        except ValueError:  # format change in the middle of the stream
            self.resampler = self.av.AudioResampler(format="s16", layout="mono", rate=SR)
            out = self.resampler.resample(frame)
        self._append(out)

    def read(self, t: float, dur: float) -> np.ndarray:
        """Returns the samples for [t, t+dur] (shorter at the end of the file)."""
        if self.gen is None or self.buf_start is None or t < self.buf_start - 0.05 or t > self.buf_end + 2.0:
            self._seek(t)
        while (self.buf_start is None or self.buf_end < t + dur) and not self.eof:
            self._decode_more()
        if self.buf_start is None:
            return np.zeros(0, dtype=np.float32)
        i0 = int(round((t - self.buf_start) * SR))
        n = int(round(dur * SR))
        if i0 < 0:  # the buffer starts after t – pad with silence
            out = np.concatenate([np.zeros(-i0, dtype=np.float32), self.buf[: max(0, n + i0)]])
        else:
            out = self.buf[i0: i0 + n].copy()
            self.buf = self.buf[i0:]  # drop what is no longer needed (next windows start at >= t)
            self.buf_start += i0 / SR
        return out

    def close(self) -> None:
        try:
            self.container.close()
        except Exception:
            pass


class LoopbackCapture:
    """Captures system audio (what you hear in the speakers) – Windows WASAPI loopback."""

    def __init__(self, device: str = ""):
        self.device = device
        self.lock = threading.Lock()
        self.chunks: collections.deque = collections.deque()  # (monotonic start time, 16 kHz samples)
        self.keep = 45.0
        self.error: Optional[str] = None
        self.desc = ""
        self.running = False
        self.ready = threading.Event()
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self.running = True
        self.thread = threading.Thread(target=self._run, name="loopback", daemon=True)
        self.thread.start()
        self.ready.wait(10)
        if self.error:
            raise RuntimeError(self.error)

    def alive(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.error)

    def _run(self) -> None:
        try:
            if os.name == "nt":  # COM in this thread (WASAPI)
                try:
                    import ctypes
                    ctypes.windll.ole32.CoInitializeEx(None, 0)
                except Exception:
                    pass
            import warnings
            warnings.filterwarnings("ignore", message=".*discontinuity.*")
            try:
                import soundcard as sc
            except ImportError:
                raise RuntimeError(tr("err_no_soundcard"))
            spk = None
            if self.device:
                for s in sc.all_speakers():
                    if self.device.lower() in s.name.lower():
                        spk = s
                        break
            spk = spk or sc.default_speaker()
            mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
            rate = 48000
            with mic.recorder(samplerate=rate) as rec:
                self.desc = f"{spk.name} (loopback)"
                self.ready.set()
                while self.running:
                    data = rec.record(numframes=rate // 10)  # 100 ms
                    t_end = time.monotonic()
                    x = data.mean(axis=1) if data.ndim == 2 else data
                    y = resample_to_16k(x.astype(np.float32), rate)
                    with self.lock:
                        self.chunks.append((t_end - len(y) / SR, y))
                        while self.chunks and self.chunks[0][0] < t_end - self.keep:
                            self.chunks.popleft()
        except Exception as e:
            self.error = tr("err_loopback", e=e)
            log.error("Loopback: %s", e)
            self.ready.set()

    def get_since(self, t_from: float):
        with self.lock:
            sel = [(t, y) for (t, y) in self.chunks if t + len(y) / SR > t_from]
        if not sel:
            return None, None
        t0, y0 = sel[0]
        if t0 < t_from:
            y0 = y0[int((t_from - t0) * SR):]
            t0 = t_from
        return np.concatenate([y0] + [y for _, y in sel[1:]]), t0

    def stop(self) -> None:
        self.running = False


# ─────────────────────────────────────────────────────────────────────────────
# Translation (local LLM over an OpenAI-compatible API: Ollama, LM Studio, llama.cpp, vLLM…)
# ─────────────────────────────────────────────────────────────────────────────
def strip_think(s: str) -> str:
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.S | re.I)
    if "</think>" in s:
        s = s.split("</think>")[-1]
    return s


def clean_line(s: str) -> str:
    s = " ".join(s.replace("\n", " ").split())
    s = re.sub(r"^(translation|tłumaczenie|übersetzung)\s*:\s*", "", s, flags=re.I)
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'“”„«»":
        s = s[1:-1].strip()
    s = s.strip("„”“")
    return s


class Translator:
    def __init__(self, cfg: Config):
        base = cfg.s("llm", "url").rstrip("/")
        for suffix in ("/chat/completions", "/completions"):
            if base.endswith(suffix):
                base = base[: -len(suffix)]
        self.base = base
        self.model = cfg.s("llm", "model")
        self.key = cfg.s("llm", "api_key")
        self.temperature = cfg.f("llm", "temperature")
        self.timeout = max(10, cfg.i("llm", "timeout"))
        style = cfg.s("llm", "prompt_style").lower() or "auto"
        if style == "auto":
            style = "translategemma" if "translategemma" in self.model.lower() else "chat"
        self.style = style
        self.batch_size = max(1, cfg.i("llm", "batch_size"))
        self.context_lines = max(0, cfg.i("llm", "context_lines"))
        self.no_think = "qwen3" in self.model.lower()
        self.opener = _opener_for(self.base)
        self.desc = f"{self.model} @ {self.base} (prompt: {self.style})"

    def _request(self, path: str, payload: Optional[dict] = None, timeout: Optional[float] = None) -> dict:
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + (self.key or "local")}
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=headers,
                                     method="POST" if data is not None else "GET")
        try:
            with self.opener.open(req, timeout=timeout or self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"HTTP {e.code}: {detail}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(tr("err_llm_connect", base=self.base, reason=e.reason)) from None

    def check(self) -> Tuple[bool, str]:
        try:
            data = self._request("/models", timeout=5)
        except Exception as e:
            return False, str(e)
        ids = [m.get("id", "") for m in data.get("data", []) if isinstance(m, dict)]
        if ids and self.model not in ids and f"{self.model}:latest" not in ids:
            hint = f"ollama pull {self.model}" if ":11434" in self.base else tr("hint_load_model")
            return False, tr("err_llm_model", model=self.model, hint=hint, ids=", ".join(ids[:8]))
        return True, "OK"

    def chat(self, messages: List[dict], max_tokens: int) -> str:
        payload = {"model": self.model, "messages": messages, "temperature": self.temperature,
                   "max_tokens": max_tokens, "stream": False}
        data = self._request("/chat/completions", payload)
        try:
            msg = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise RuntimeError(tr("err_llm_response", data=str(data)[:200]))
        return strip_think(msg.get("content") or "").strip()

    # --- TranslateGemma: official template (a single user message, 2 blank lines before the text) ---
    def _tg_prompt(self, text: str, src: str, tgt_code: str, tgt_name: str) -> str:
        sn = lang_name(src)
        return (f"You are a professional {sn} ({src}) to {tgt_name} ({tgt_code}) translator. "
                f"Your goal is to accurately convey the meaning and nuances of the original {sn} text "
                f"while adhering to {tgt_name} grammar, vocabulary, and cultural sensitivities.\n"
                f"Produce only the {tgt_name} translation, without any additional explanations or commentary. "
                f"Please translate the following {sn} text into {tgt_name}:\n\n\n{text}")

    def _translate_tg(self, lines: List[str], src: str, tgt_code: str, tgt_name: str) -> List[str]:
        if len(lines) > 1:
            txt = "\n".join(" ".join(l.split()) for l in lines)
            res = self.chat([{"role": "user", "content": self._tg_prompt(txt, src, tgt_code, tgt_name)}],
                            max_tokens=90 * len(lines) + 60)
            out = [clean_line(x) for x in res.splitlines() if x.strip()]
            if len(out) == len(lines):
                return out
            log.debug("TranslateGemma returned %d lines instead of %d – translating one by one", len(out), len(lines))
        return [clean_line(self.chat([{"role": "user", "content": self._tg_prompt(l, src, tgt_code, tgt_name)}],
                                     max_tokens=200)) for l in lines]

    # --- generic chat model (Gemma, Qwen, Bielik, Llama…) ---
    def _translate_chat(self, lines: List[str], src: str, tgt_name: str, context) -> List[str]:
        n = len(lines)
        sn = lang_name(src)
        system = (f"You are a professional subtitle translator. You translate film and TV subtitles from {sn} into {tgt_name}.\n"
                  "Rules:\n"
                  "- Translate every numbered line separately and keep its number, formatted as: <number>. <translation>\n"
                  f"- Output exactly {n} numbered line(s) and nothing else: no notes, no quotes, no original text.\n"
                  "- Keep it short and natural, like professional subtitles. Keep names unchanged.\n"
                  "- Lines may be fragments of one sentence: translate them so they read naturally in sequence.")
        if self.no_think:
            system += "\n/no_think"
        parts = []
        if context:
            parts.append("Previous subtitles, for context only (do NOT translate or repeat them):")
            for s, t in context:
                parts.append(f"- {s}" + (f"  =>  {t}" if t else ""))
            parts.append("")
        parts.append(f"Translate into {tgt_name}:")
        parts += [f"{i}. {' '.join(l.split())}" for i, l in enumerate(lines, 1)]
        res = self.chat([{"role": "system", "content": system}, {"role": "user", "content": "\n".join(parts)}],
                        max_tokens=90 * n + 60)
        got: Dict[int, str] = {}
        for row in res.splitlines():
            m = re.match(r"^\s*(?:\*\*)?(\d{1,2})(?:\*\*)?\s*[.):\-–]\s*(.+?)\s*$", row)
            if m and 1 <= int(m.group(1)) <= n and int(m.group(1)) not in got:
                got[int(m.group(1))] = clean_line(m.group(2))
        if n == 1 and 1 not in got and res.strip():
            got[1] = clean_line(res)
        out = []
        for i, l in enumerate(lines, 1):
            if got.get(i):
                out.append(got[i])
            else:  # the model skipped a line – translate it on its own
                sys1 = f"Translate the user's text from {sn} into {tgt_name}. Output only the translation."
                if self.no_think:
                    sys1 += " /no_think"
                out.append(clean_line(self.chat([{"role": "system", "content": sys1},
                                                 {"role": "user", "content": l}], max_tokens=200)))
        return out

    def translate(self, lines: List[str], src: str, tgt_code: str, tgt_name: str, context=None) -> List[str]:
        if self.style == "translategemma":
            return self._translate_tg(lines, src or "en", tgt_code, tgt_name)
        return self._translate_chat(lines, src, tgt_name, context or [])


# ─────────────────────────────────────────────────────────────────────────────
# Data: subtitles (cues), timeline coverage, session (= one playing file/stream)
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class Cue:
    id: int
    start: float          # time in the video [s]
    end: float
    src: str              # original text
    lang: str             # original language
    tr: Dict[str, str] = field(default_factory=dict)   # target-language key → translation
    created: float = field(default_factory=time.monotonic)
    slot: Optional[Tuple[float, float]] = None          # live mode: when to display (monotonic time)
    skipped: bool = False


class Coverage:
    """Set of timeline intervals already analyzed by speech recognition."""

    EPS = 0.05

    def __init__(self):
        self.iv: List[List[float]] = []

    def add(self, a: float, b: float) -> None:
        if b <= a:
            return
        out, placed = [], False
        for x, y in self.iv:
            if y < a - self.EPS:
                out.append([x, y])
            elif x > b + self.EPS:
                if not placed:
                    out.append([a, b])
                    placed = True
                out.append([x, y])
            else:
                a, b = min(a, x), max(b, y)
        if not placed:
            out.append([a, b])
        out.sort()
        self.iv = out

    def contains(self, t: float) -> bool:
        return any(x - self.EPS <= t < y for x, y in self.iv)

    def first_gap(self, t: float) -> float:
        for x, y in self.iv:
            if x - self.EPS <= t < y:
                t = y
        return t

    def next_start_after(self, t: float) -> Optional[float]:
        for x, _ in self.iv:
            if x > t + 0.01:
                return x
        return None


class Session:
    _ids = itertools.count(1)

    def __init__(self, uri: str, mode: str, src_setting: str):
        self.id = next(Session._ids)
        self.uri = uri
        self.mode = mode
        self.src_lang: Optional[str] = None if src_setting in ("", "auto") else src_setting
        self.lang_votes: Dict[str, float] = {}
        self.cues: List[Cue] = []
        self.starts: List[float] = []
        self.coverage = Coverage()
        self.duration: Optional[float] = None
        self.error: Optional[str] = None
        self.closed = False
        self.reader: Optional[FileAudioReader] = None   # used only by the ASR thread
        self.live_commit = time.monotonic()
        self.exported = False
        self.done_logged = False
        path = uri_to_path(uri)
        self.title = os.path.basename(path) if path else uri[:80]

    def add_cue(self, cue: Cue) -> None:
        i = bisect.bisect_right(self.starts, cue.start)
        self.starts.insert(i, cue.start)
        self.cues.insert(i, cue)


# ─────────────────────────────────────────────────────────────────────────────
# Engine
# ─────────────────────────────────────────────────────────────────────────────
class Engine:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.stop_event = threading.Event()
        target = (cfg.s("subtitles", "target") or "auto").lower()
        self.settings = {
            "on": False,
            "lang": UI["lang"] if target == "auto" else target,  # default target = interface language
            "lang_name": "",
            "src": (cfg.s("subtitles", "source") or "auto").lower(),
            "mode": "auto",
            "pos": cfg.s("subtitles", "position") or "bottom",
            "orig": cfg.b("subtitles", "show_original"),
            "full": False,
        }
        self.session: Optional[Session] = None
        self.playhead = 0.0
        self.playhead_mono = time.monotonic()
        self.playing = False
        self.rate = 1.0
        self.last_poll = 0.0
        self.asr = None
        self.asr_state = "loading"
        self.asr_error = ""
        self.translator = Translator(cfg)
        self.llm_ok: Optional[bool] = None
        self.llm_msg = ""
        self.inflight: set = set()
        self.asr_fail: Tuple[float, str] = (0.0, "")
        self._dead: List[Session] = []   # sessions to clean up (the ASR thread closes their decoders)
        self.capture: Optional[LoopbackCapture] = None
        self.cue_ids = itertools.count(1)
        self.live_slot_end = 0.0
        self._last_live = 0.0
        # parameters
        self.lookahead = max(10.0, cfg.f("subtitles", "lookahead"))
        self.line_chars = max(20, cfg.i("subtitles", "max_line_chars"))
        self.max_lines = max(1, cfg.i("subtitles", "max_lines"))
        self.min_dur = max(0.5, cfg.f("subtitles", "min_duration"))
        self.cps = max(5.0, cfg.f("subtitles", "chars_per_second"))
        self.commit_delay = max(0.5, cfg.f("loopback", "commit_delay"))
        self.max_lag = max(4.0, cfg.f("loopback", "max_lag"))
        self.context_prompt = cfg.b("asr", "context_prompt")

    # ---------- start / stop ----------
    def start(self) -> None:
        for target, name in ((self._asr_thread, "asr"), (self._translate_thread, "llm"),
                             (self._llm_check, "llm-check")):
            threading.Thread(target=target, name=name, daemon=True).start()

    def stop(self) -> None:
        self.stop_event.set()
        with self.cond:
            self.cond.notify_all()
            self._stop_capture()

    def set_ui(self, code: str) -> None:
        """Interface language sent by VLC (ignored when config/CLI set it explicitly)."""
        if set_ui_lang(code, from_client=True):
            log.info(tr("ui_changed", lang=LANGUAGE_NAMES.get(UI["lang"], UI["lang"])))

    def _llm_check(self) -> None:
        ok, msg = self.translator.check()
        self.llm_ok, self.llm_msg = ok, msg
        if ok:
            log.info(tr("llm_connected", desc=self.translator.desc))
            key, code, name = self.target()
            src, sample = ("de", "Hallo, wie geht es dir?") if code == "en" else ("en", "Hello, how are you?")
            try:
                t0 = time.monotonic()
                r = self.translator.translate([sample], src, code, name)
                log.info(tr("llm_ready", sec=time.monotonic() - t0, src=sample, out=r[0] if r else ""))
            except Exception as e:
                self.llm_ok, self.llm_msg = False, str(e)
                log.warning(tr("llm_warmup_failed", e=e))
        else:
            log.warning("LLM: %s", msg)

    # ---------- helpers ----------
    def target(self) -> Tuple[str, str, str]:
        """(key, code, English name) of the target language."""
        code = self.settings["lang"]
        name = self.settings["lang_name"].strip()
        if code in LANGS and not name:
            return code, code, LANGS[code]
        nm = name or code
        c2 = NAME_TO_CODE.get(nm.lower()) or (re.sub(r"[^a-z]", "", nm.lower())[:3] or "xx")
        return "custom:" + nm.lower(), c2, nm

    def _est_playhead(self, now: Optional[float] = None) -> float:
        now = now or time.monotonic()
        if self.playing:
            return self.playhead + min(5.0, now - self.playhead_mono) * self.rate
        return self.playhead

    def _media_at(self, mono: float) -> float:
        if self.playing:
            return max(0.0, self.playhead + (mono - self.playhead_mono) * self.rate)
        return self.playhead

    def _resolve_mode(self, uri: str) -> str:
        m = self.settings["mode"]
        if m in ("file", "loopback"):
            return m
        return "file" if uri.lower().startswith("file:") else "loopback"

    def _new_session(self, uri: str, mode: str) -> Session:
        self._drop_session()
        s = Session(uri, mode, self.settings["src"])
        self.session = s
        log.info(tr("session_new", mode=tr("mode_file" if mode == "file" else "mode_live"), title=s.title))
        return s

    def _drop_session(self) -> None:
        if self.session is not None:
            self.session.closed = True
            self._dead.append(self.session)
            self.session = None
        self.inflight.clear()

    def _asr_failed(self, e: Exception) -> None:
        self.asr_fail = (time.monotonic(), str(e))
        log.warning(tr("asr_error_log", e=e))
        self.stop_event.wait(2.0)

    def _stop_capture(self) -> None:
        if self.capture is not None:
            self.capture.stop()
            self.capture = None

    def _display_end(self, sess: Session, j: int, key: str) -> float:
        c = sess.cues[j]
        text = c.tr.get(key) or c.src
        end = max(c.end, c.start + min(7.0, max(self.min_dur, len(text) / self.cps)))
        if j + 1 < len(sess.cues):
            end = min(end, max(c.end, sess.cues[j + 1].start - 0.05))
        return end

    def _active_cue(self, sess: Session, t: float, key: str):
        i = bisect.bisect_right(sess.starts, t) - 1
        best = None
        for j in (i, i - 1, i - 2):
            if 0 <= j < len(sess.cues):
                c = sess.cues[j]
                if c.skipped:
                    continue
                end = self._display_end(sess, j, key)
                if c.start <= t < end and (best is None or c.start > best[0].start):
                    best = (c, end)
        return best if best else (None, 0.0)

    def _compose(self, cue: Cue, tr_text: str) -> str:
        text = wrap_text(tr_text, self.line_chars, self.max_lines)
        if self.settings["orig"] and norm_text(tr_text) != norm_text(cue.src):
            text += "\n" + wrap_text("(" + cue.src + ")", self.line_chars + 8, 2)
        return text

    def _global_status(self) -> str:
        if self.asr_state == "loading":
            return tr("st_loading_asr")
        if self.asr_state == "error":
            return tr("st_asr_failed")
        if time.monotonic() - self.asr_fail[0] < 6.0:
            return tr("st_asr_error", msg=self.asr_fail[1][:90])
        if self.llm_ok is False:
            return tr("st_llm_unavailable", msg=self.llm_msg[:90])
        return ""

    # ---------- HTTP: /sub ----------
    def handle_sub(self, q: Dict[str, str]) -> str:
        uri = q.get("uri", "")
        try:  # accept a decimal comma too (older plugin versions under e.g. Polish/German locales)
            t = float((q.get("t") or "0").replace(",", "."))
            rate = float((q.get("rate") or "1").replace(",", "."))
        except ValueError:
            t, rate = 0.0, 1.0
        state = q.get("state", "playing")
        with self.cond:
            now = time.monotonic()
            self.last_poll = now
            pos = self.settings["pos"]
            if not self.settings["on"]:  # e.g. the engine was restarted – Lua will resend the settings
                return self._resp(0.0, pos, "", "", "off")
            if not uri:
                return self._resp(0.0, pos, "", "")
            mode = self._resolve_mode(uri)
            sess = self.session
            if sess is None or sess.uri != uri or sess.mode != mode:
                sess = self._new_session(uri, mode)
            self.playhead, self.playhead_mono, self.rate = t, now, (rate if rate > 0 else 1.0)
            self.playing = state == "playing"
            self.cond.notify_all()
            text, remaining, status = self._display(sess, t, now)
            return self._resp(remaining, pos, status, text)

    def _display(self, sess: Session, t: float, now: float) -> Tuple[str, float, str]:
        key = self.target()[0]
        gstat = self._global_status()
        if sess.error:
            return "", 0.0, tr("st_error", msg=sess.error)
        if sess.mode == "file":
            cue, end = self._active_cue(sess, t, key)
            if cue is not None:
                tr_text = cue.tr.get(key)
                if tr_text is None:
                    return "", 0.0, gstat or tr("st_translating")
                return self._compose(cue, tr_text), max(0.0, end - t), gstat
            at_end = sess.duration is not None and t >= sess.duration - 0.5
            if self.asr is not None and not at_end and not sess.coverage.contains(t):
                return "", 0.0, gstat or tr("st_analyzing")
            return "", 0.0, gstat
        best = None  # live mode: the subtitle whose display window is running right now
        for c in reversed(sess.cues[-30:]):
            if c.slot and c.slot[0] <= now < c.slot[1] and key in c.tr:
                if best is None or c.slot[0] > best.slot[0]:
                    best = c
        if best is not None:
            return self._compose(best, best.tr[key]), best.slot[1] - now, gstat
        return "", 0.0, gstat

    @staticmethod
    def _resp(remaining: float, pos: str, status: str, text: str, flags: str = "") -> str:
        """Response for Lua: '<ms until end>\t<position>\t<flags>\t<status>\n<subtitle text>'."""
        status = status.replace("\t", " ").replace("\n", " ")
        return f"{int(max(0.0, remaining) * 1000)}\t{pos}\t{flags}\t{status}\n{text}"

    # ---------- HTTP: /config ----------
    def handle_config(self, q: Dict[str, str]) -> str:
        truthy = ("1", "true", "yes", "on")
        with self.cond:
            s = self.settings
            reset = False
            if "on" in q:
                s["on"] = q["on"].lower() in truthy
            if q.get("lang"):
                s["lang"] = q["lang"].strip().lower()
            if "lang_name" in q:
                s["lang_name"] = q["lang_name"].strip()[:40]
            if "src" in q:
                src = (q["src"].strip().lower() or "auto")
                if src != s["src"]:
                    s["src"], reset = src, True
            if q.get("mode") in ("auto", "file", "loopback") and q["mode"] != s["mode"]:
                s["mode"], reset = q["mode"], True
            if q.get("pos") in ("bottom", "top"):
                s["pos"] = q["pos"]
            if "orig" in q:
                s["orig"] = q["orig"].lower() in truthy
            if "full" in q:
                s["full"] = q["full"].lower() in truthy
            if reset:
                self._drop_session()
            self.cond.notify_all()
            key, code, name = self.target()
            extra = (tr("with_original") if s["orig"] else "") + (tr("whole_file") if s["full"] else "")
            log.info(tr("settings_log", state=tr("state_on" if s["on"] else "state_off"), target=name,
                        src=s["src"], mode=s["mode"], pos=s["pos"], extra=extra))
        return self.status_text()

    # ---------- HTTP: /status ----------
    def status_text(self) -> str:
        with self.lock:
            key, code, name = self.target()
            sess = self.session
            asr_desc = getattr(self.asr, "desc", self.cfg.s("asr", "model"))
            state = {"loading": tr("status_loading"), "ready": tr("status_ready"),
                     "error": tr("status_error", msg=self.asr_error[:120])}
            if self.llm_ok:
                llm_state = "OK"
            elif self.llm_ok is None:
                llm_state = tr("status_checking")
            else:
                llm_state = self.llm_msg[:140]
            lines = {
                "version": VERSION,
                "ui": UI["lang"],
                "on": "1" if self.settings["on"] else "0",
                "asr": f"{asr_desc} – {state.get(self.asr_state, self.asr_state)}",
                "llm": f"{self.translator.model} – {llm_state}",
                "target": name,
                "mode": self.settings["mode"],
                "session": sess.title if sess else "",
                "session_mode": sess.mode if sess else "",
                "error": (sess.error or "") if sess else "",
            }
            if sess:
                done = sum(1 for c in sess.cues if key in c.tr)
                lines["cues"] = f"{done}/{len(sess.cues)}"
                if sess.mode == "file":
                    ph = self._est_playhead()
                    lines["ahead"] = f"{max(0.0, sess.coverage.first_gap(ph) - ph):.0f}"
                    if sess.duration:
                        lines["duration"] = f"{sess.duration:.0f}"
        return "\n".join(f"{k}={v}" for k, v in lines.items())

    # ---------- HTTP: /export ----------
    def handle_export(self, q: Optional[Dict[str, str]] = None) -> str:
        with self.lock:
            sess = self.session
            key, code, name = self.target()
            if sess is None or not sess.cues:
                return "error\t" + tr("exp_none")
            items = [(c.start, self._display_end(sess, j, key), c.tr[key])
                     for j, c in enumerate(sess.cues) if key in c.tr and not c.skipped and c.tr[key]]
            path = uri_to_path(sess.uri) if sess.mode == "file" else None
        if not items:
            return "error\t" + tr("exp_none_translated")
        body = []
        for n, (a, b, text) in enumerate(items, 1):
            body.append(f"{n}\n{srt_ts(a)} --> {srt_ts(max(b, a + 0.3))}\n{wrap_text(text, self.line_chars, self.max_lines)}\n")
        data = "\n".join(body)
        suffix = re.sub(r"[^\w-]", "", code) or "tr"
        candidates = []
        if path:
            stem = os.path.splitext(os.path.basename(path))[0]
            candidates.append(os.path.join(os.path.dirname(path), f"{stem}.{suffix}.srt"))
        else:
            stem = time.strftime("live_%Y%m%d_%H%M%S")
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports", f"{stem}.{suffix}.srt"))
        for out in candidates:
            try:
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out, "w", encoding="utf-8-sig", newline="\r\n") as f:
                    f.write(data)
                log.info(tr("exp_saved", n=len(items), path=out))
                return f"ok\t{out}\t{len(items)}"
            except OSError as e:
                log.warning(tr("exp_write_failed", path=out, e=e))
        return "error\t" + tr("exp_failed")

    # ---------- ASR thread ----------
    def _asr_thread(self) -> None:
        try:
            self.asr = make_asr(self.cfg)
            self.asr_state = "ready"
            log.info(tr("asr_ready", desc=self.asr.desc))
        except Exception as e:
            self.asr_state, self.asr_error = "error", str(e)
            log.exception(tr("asr_load_failed", e=e))
            return
        while not self.stop_event.is_set():
            try:
                job = self._next_asr_job()
                if job is None:
                    continue
                if job[0] == "file":
                    self._file_step(*job[1:])
                else:
                    self._live_step(job[1])
            except Exception as e:
                log.exception(tr("asr_thread_error", e=e))
                self.stop_event.wait(1.0)

    def _next_asr_job(self):
        with self.cond:
            while not self.stop_event.is_set():
                while self._dead:  # close decoders of abandoned sessions (only this thread uses them)
                    d = self._dead.pop()
                    if d.reader is not None:
                        d.reader.close()
                        d.reader = None
                sess = self.session
                if not self.settings["on"] or sess is None or sess.error:
                    self._stop_capture()
                    self.cond.wait(0.5)
                    continue
                now = time.monotonic()
                if sess.mode == "loopback":
                    if self.capture is None or not self.capture.alive():
                        self._stop_capture()
                        cap = LoopbackCapture(self.cfg.s("loopback", "device"))
                        try:
                            cap.start()
                        except Exception as e:
                            sess.error = str(e)
                            continue
                        self.capture = cap
                        sess.live_commit = time.monotonic()
                        log.info(tr("listening", desc=cap.desc))
                    return ("live", sess)
                self._stop_capture()
                full = self.settings["full"]
                if now - self.last_poll > 15 and not full:  # VLC stopped asking (closed/stuck)
                    self.cond.wait(0.5)
                    continue
                ph = self._est_playhead(now)
                probe = ph if sess.coverage.contains(ph) else max(0.0, ph - 1.0)
                start = sess.coverage.first_gap(probe)
                if sess.duration is not None and start >= sess.duration - 0.05:
                    if not sess.done_logged and sess.coverage.first_gap(0.0) >= sess.duration - 0.05:
                        sess.done_logged = True
                        log.info(tr("file_done", dur=fmt_ts(sess.duration)))
                    self.cond.wait(0.5)
                    continue
                lead = start - ph
                if lead > (math.inf if full else self.lookahead):
                    self.cond.wait(0.3)
                    continue
                win = 8.0 if lead < 3 else (16.0 if lead < 12 else 28.0)
                nxt = sess.coverage.next_start_after(start)
                if nxt is not None:
                    win = min(win, nxt - start)
                if sess.duration is not None:
                    win = min(win, sess.duration - start)
                if win < 0.6:
                    sess.coverage.add(start, start + max(win, 0.0) + 0.01)
                    continue
                prompt = None
                if self.context_prompt:
                    prev = [c.src for c in sess.cues if start - 8.0 <= c.end <= start + 0.2][-2:]
                    prompt = " ".join(prev)[-200:] or None
                return ("file", sess, start, win, nxt, prompt)
        return None

    def _file_step(self, sess: Session, start: float, win: float, nxt: Optional[float], prompt: Optional[str]) -> None:
        if sess.reader is None:
            try:
                src = uri_to_path(sess.uri) or sess.uri
                reader = FileAudioReader(src, self.cfg.s("file", "audio_stream") or "auto",
                                         self.cfg.s("file", "audio_language"))
            except Exception as e:
                with self.lock:
                    sess.error = tr("err_open_audio", e=e)
                log.error(tr("open_failed_log", title=sess.title, e=e))
                return
            with self.lock:
                if self.session is not sess:
                    reader.close()
                    return
                sess.reader = reader
                sess.duration = reader.duration
            log.info(tr("audio_info", desc=reader.desc, dur=fmt_ts(reader.duration) if reader.duration else "?"))
        reader = sess.reader
        attempt_win = win
        while True:
            t0 = time.monotonic()
            try:
                audio = reader.read(start, attempt_win)
            except Exception as e:
                with self.lock:
                    sess.error = tr("err_decode", e=e)
                log.error(tr("decode_failed_log", title=sess.title, ts=fmt_ts(start), e=e))
                return
            got = len(audio) / SR
            at_eof = reader.eof and got < attempt_win - 0.05
            if got < 0.3:
                with self.lock:
                    if at_eof:
                        sess.duration = min(sess.duration or math.inf, start + got)
                    sess.coverage.add(start, start + max(got, attempt_win))
                    self.cond.notify_all()
                return
            try:
                segs, lang, prob = self.asr.transcribe(audio, sess.src_lang, prompt)
            except Exception as e:
                self._asr_failed(e)
                return
            dt = time.monotonic() - t0
            segs = [s for s in segs if not is_hallucination(s)]
            is_last = at_eof or (nxt is not None and start + attempt_win >= nxt - 0.01) or (
                sess.duration is not None and start + got >= sess.duration - 0.05)
            commit_to, kept = decide_commit(segs, got, is_last, 1.5 if attempt_win <= 10 else 2.5)
            if kept is None and attempt_win < 28:
                attempt_win = 28.0 if nxt is None else min(28.0, nxt - start)
                if sess.duration is not None:
                    attempt_win = min(attempt_win, sess.duration - start)
                if attempt_win > win + 0.5:
                    continue
                commit_to, kept = got, segs
            if kept is None:
                commit_to, kept = got, segs
            break
        with self.cond:
            if self.session is not sess:
                return
            if sess.src_lang is None and kept and lang:  # auto-detection → lock the language after a few confident windows
                sess.lang_votes[lang] = sess.lang_votes.get(lang, 0.0) + len(kept) * max(prob, 0.3)
                best = max(sess.lang_votes, key=sess.lang_votes.get)
                if sess.lang_votes[best] >= 3.0 and best == lang and prob >= 0.6:
                    sess.src_lang = best
                    log.info(tr("lang_detected", lang=lang_name(best)))
            recent = [norm_text(c.src) for c in sess.cues[-3:]]
            added = 0
            for s in kept:
                for a, b, txt in split_long(s, self.line_chars * 2):
                    A, B = start + a, start + max(b, a + 0.3)
                    if nxt is not None and A >= nxt - 0.2:
                        continue
                    nt = norm_text(txt)
                    if len(nt) >= 12 and nt in recent:  # Whisper looping on itself
                        continue
                    sess.add_cue(Cue(next(self.cue_ids), A, B, txt, lang or sess.src_lang or "en"))
                    recent.append(nt)
                    added += 1
            sess.coverage.add(start, start + commit_to)
            self.cond.notify_all()
        log.info(tr("asr_window", a=fmt_ts(start), b=fmt_ts(start + commit_to), audio=got, dt=dt,
                    rtf=got / max(dt, 1e-3), n=added))

    def _live_step(self, sess: Session) -> None:
        wait = 0.8 - (time.monotonic() - self._last_live)
        if wait > 0:
            self.stop_event.wait(wait)
        self._last_live = time.monotonic()
        cap = self.capture
        if cap is None:
            return
        with self.lock:
            commit = sess.live_commit
        audio, a0 = cap.get_since(commit)
        if audio is None:
            return
        dur = len(audio) / SR
        if dur > 28.0:  # too far behind – take only fresh audio
            cut = dur - 28.0
            audio, a0, dur = audio[int(cut * SR):], a0 + cut, 28.0
        if dur < 1.2:
            return
        if float(np.sqrt(np.mean(audio ** 2))) < 1e-4:  # silence
            with self.lock:
                sess.live_commit = a0 + dur - 0.5
            return
        prompt = None
        if self.context_prompt and sess.cues:
            prompt = sess.cues[-1].src[-200:]
        try:
            segs, lang, prob = self.asr.transcribe(audio, sess.src_lang, prompt)
        except Exception as e:
            self._asr_failed(e)
            return
        segs = [s for s in segs if not is_hallucination(s)]
        final = [s for s in segs if s.end <= dur - self.commit_delay]
        if not final and segs and dur >= 15:
            final = segs[:-1] or (segs if dur >= 24 else [])
        if not segs:
            new_commit = a0 + max(0.0, dur - 1.0)
        elif final:
            new_commit = a0 + final[-1].end
        else:
            new_commit = commit
        with self.cond:
            if self.session is not sess:
                return
            recent = [norm_text(c.src) for c in sess.cues[-3:]]
            for s in final:
                for a, b, txt in split_long(s, self.line_chars * 2):
                    nt = norm_text(txt)
                    if len(nt) >= 12 and nt in recent:
                        continue
                    m = self._media_at(a0 + a)
                    sess.add_cue(Cue(next(self.cue_ids), m, m + (b - a), txt, lang or sess.src_lang or "en"))
                    recent.append(nt)
            sess.live_commit = max(sess.live_commit, new_commit)
            self.cond.notify_all()

    # ---------- translation thread ----------
    def _translate_thread(self) -> None:
        while not self.stop_event.is_set():
            with self.cond:
                job = self._pick_tr_job()
                if job is None:
                    self._maybe_autoexport()
                    self.cond.wait(0.5)
                    continue
                sess, cues, ctx, src, key, code, name = job
                for c in cues:
                    self.inflight.add(c.id)
            t0 = time.monotonic()
            try:
                res = self.translator.translate([c.src for c in cues], src, code, name, ctx)
                if len(res) != len(cues):
                    raise RuntimeError(tr("err_count_mismatch"))
                self.llm_ok, self.llm_msg = True, "OK"
            except Exception as e:
                res = None
                self.llm_ok, self.llm_msg = False, str(e)
                log.warning("LLM: %s", e)
            dt = time.monotonic() - t0
            with self.cond:
                for c in cues:
                    self.inflight.discard(c.id)
                if res is not None and self.session is sess:
                    for c, r in zip(cues, res):
                        c.tr[key] = r or c.src
                        if sess.mode == "loopback":
                            self._schedule_live(c, c.tr[key])
                        log.info("💬 %s  %s\n          → %s", fmt_ts(c.start), c.src, c.tr[key])
                    log.debug("LLM: %d lines in %.1f s", len(cues), dt)
                self.cond.notify_all()
            if res is None:
                self.stop_event.wait(3.0)

    def _schedule_live(self, cue: Cue, text: str) -> None:
        now = time.monotonic()
        dur = min(7.0, max(self.min_dur, len(text) / self.cps)) + 0.3
        start = max(now, self.live_slot_end - 0.1)
        if start - now > 3.0:  # falling behind – show the newest one right away
            start = now
        cue.slot = (start, start + dur)
        self.live_slot_end = start + dur

    def _pick_tr_job(self):
        if not self.settings["on"]:
            return None
        sess = self.session
        if sess is None or not sess.cues:
            return None
        key, code, name = self.target()
        now = time.monotonic()
        live = sess.mode == "loopback"

        def needs(c: Cue) -> bool:
            return key not in c.tr and c.id not in self.inflight and not c.skipped

        if live:
            order = range(len(sess.cues))
            for c in sess.cues:  # in live mode, lines older than a few seconds are not translated
                if needs(c) and now - c.created > self.max_lag:
                    c.skipped = True
        else:
            ph = self._est_playhead(now)
            i0 = max(0, bisect.bisect_left(sess.starts, ph - 8.0) - 1)
            order = list(range(i0, len(sess.cues))) + list(range(0, i0))
        first = None
        for j in order:
            c = sess.cues[j]
            if not needs(c):
                continue
            if c.lang == code:  # same language – nothing to translate
                c.tr[key] = c.src
                if live:
                    self._schedule_live(c, c.src)
                continue
            first = j
            break
        if first is None:
            return None
        head = sess.cues[first]
        if live:
            limit = 3
        else:
            urgent = head.start - self._est_playhead(now) < 4.0
            limit = 2 if urgent else self.translator.batch_size
        batch, j = [head], first + 1
        while len(batch) < limit and j < len(sess.cues):
            c = sess.cues[j]
            if not needs(c) or c.lang != head.lang:
                break
            batch.append(c)
            j += 1
        ctx, k = [], first - 1
        while k >= 0 and len(ctx) < self.translator.context_lines:
            c = sess.cues[k]
            if c.start < head.start - 30:
                break
            if not c.skipped:
                ctx.append((c.src, c.tr.get(key, "")))
            k -= 1
        ctx.reverse()
        return sess, batch, ctx, head.lang, key, code, name

    def _maybe_autoexport(self) -> None:
        sess = self.session
        if (sess is None or sess.exported or not self.settings["full"] or sess.mode != "file"
                or not sess.duration or sess.coverage.first_gap(0.0) < sess.duration - 0.05):
            return
        key = self.target()[0]
        if any(key not in c.tr and not c.skipped for c in sess.cues):
            return
        sess.exported = True
        threading.Thread(target=self.handle_export, name="export", daemon=True).start()


# ─────────────────────────────────────────────────────────────────────────────
# HTTP server
# ─────────────────────────────────────────────────────────────────────────────
class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows SO_REUSEADDR would let two engines share the port


class Handler(BaseHTTPRequestHandler):
    server_version = "LiveTranslate/" + VERSION
    protocol_version = "HTTP/1.0"
    engine: Engine = None  # type: ignore

    def do_GET(self) -> None:
        u = urllib.parse.urlsplit(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query, keep_blank_values=True).items()}
        code = 200
        try:
            if q.get("ui"):  # VLC's interface language, sent with every request
                self.engine.set_ui(q["ui"])
            if u.path == "/sub":
                body = self.engine.handle_sub(q)
            elif u.path == "/config":
                body = self.engine.handle_config(q)
            elif u.path in ("/status", "/"):
                body = self.engine.status_text()
            elif u.path == "/export":
                body = self.engine.handle_export(q)
            elif u.path == "/ping":
                body = "pong"
            else:
                code, body = 404, "not found"
        except Exception as e:
            log.exception(tr("http_error", path=u.path))
            code, body = 500, f"error\t{e}"
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args) -> None:
        log.debug("HTTP %s", fmt % args)


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    UI["lang"] = detect_system_lang()  # needed already for --help
    ap = argparse.ArgumentParser(description=tr("cli_desc"))
    ap.add_argument("--config", default=os.path.join(here, "config.ini"), help=tr("cli_config"))
    ap.add_argument("--lang", help=tr("cli_lang"))
    ap.add_argument("--port", type=int, help=tr("cli_port"))
    ap.add_argument("--asr-backend", help=tr("cli_asr_backend"))
    ap.add_argument("--asr-model", help=tr("cli_asr_model"))
    ap.add_argument("--device", help=tr("cli_device"))
    ap.add_argument("--llm-url", help=tr("cli_llm_url"))
    ap.add_argument("--llm-model", help=tr("cli_llm_model"))
    ap.add_argument("-v", "--verbose", action="store_true", help=tr("cli_verbose"))
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")

    cfg = Config(args.config)
    for sec, key, val in (("general", "language", args.lang), ("server", "port", args.port),
                          ("asr", "backend", args.asr_backend), ("asr", "model", args.asr_model),
                          ("asr", "device", args.device), ("llm", "url", args.llm_url),
                          ("llm", "model", args.llm_model)):
        if val is not None:
            cfg.set(sec, key, val)
    lang = cfg.s("general", "language").lower()
    if lang[:2] in MESSAGES:  # set explicitly → VLC must not change it
        UI["lang"], UI["locked"] = lang[:2], True

    engine = Engine(cfg)
    Handler.engine = engine
    host, port = cfg.s("server", "host") or "127.0.0.1", cfg.i("server", "port") or 8765
    try:
        httpd = Server((host, port), Handler)
    except OSError as e:
        log.error(tr("port_busy", host=host, port=port, e=e))
        return 2

    lang_label = LANGUAGE_NAMES.get(UI["lang"], UI["lang"]) + ("" if UI["locked"] else " (auto)")
    log.info("═" * 66)
    log.info(tr("banner_title", v=VERSION))
    log.info(tr("banner_server", host=host, port=port))
    log.info(tr("banner_asr", backend=cfg.s("asr", "backend"), model=cfg.s("asr", "model")))
    log.info(tr("banner_llm", desc=engine.translator.desc))
    log.info(tr("banner_config", path=cfg.path if cfg.path and os.path.exists(cfg.path) else tr("banner_default")))
    log.info(tr("banner_lang", lang=lang_label))
    log.info(tr("banner_hint"))
    log.info("═" * 66)
    engine.start()
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        log.info(tr("shutting_down"))
    finally:
        engine.stop()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
