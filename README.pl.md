[English](README.md) | **Polski**

# Live Translate – napisy tłumaczone na żywo w VLC (lokalny Whisper + LLM)

Wtyczka do VLC, która rozpoznaje mowę z odtwarzanego filmu, tłumaczy ją **lokalnym** modelem
językowym na wybrany język i pokazuje jako napisy na obrazie. Nic nie wychodzi do internetu
(poza jednorazowym pobraniem modeli).

![Live Translate w VLC](docs/screenshot_pl.png)

<sub>Środowisko testowe (syntetyczne głosy, przygotowane tłumaczenia). Mówi kobieta, więc napis ma formy żeńskie: *bałam, myślałam* –
patrz [Kontekst i płeć mówiącego](#kontekst-i-płeć-mówiącego).</sub>

```
 VLC ─────────────────────────────────────────────────────────────┐
 │  Widok → Live Translate   (okno: język, tryb, Start/Stop, .srt)│  lua/extensions/live_translate.lua
 │  moduł napisów w tle      (co 150 ms: „która godzina?” → OSD)  │  lua/intf/live_translate_intf.lua
 └──────────────┬──────────────────────────────────────────────────┘
                │ HTTP 127.0.0.1:8765
 Silnik (Python)▼  engine/live_translate_engine.py
   dźwięk ─► Whisper (faster-whisper / whisper.cpp) ─► LLM (Ollama / LM Studio / llama.cpp) ─► napisy
```

**Dlaczego dwie części?** Skrypty Lua w VLC nie mają dostępu do próbek dźwięku, a Whisper + LLM
i tak nie powinny działać w procesie odtwarzacza. Dlatego VLC robi interfejs i wyświetlanie,
a ciężką pracę wykonuje osobny silnik.

## Dwa tryby

| Tryb | Kiedy | Jak działa | Opóźnienie napisów |
|---|---|---|---|
| **Plik** (domyślnie dla plików lokalnych) | filmy z dysku/NAS | silnik sam czyta ścieżkę audio pliku **z wyprzedzeniem** (domyślnie 45 s przed odtwarzaniem) | **brak** – napis pojawia się razem z kwestią |
| **Dźwięk systemowy** (streamy, płyty, radio) | YouTube/IPTV w VLC, DVD | nasłuch tego, co leci w głośnikach (WASAPI loopback, Windows) | ok. 1,5–3 s po końcu zdania |

Przewijanie działa: po skoku silnik zaczyna od nowego miejsca (pierwszy napis po ok. 1–3 s),
a raz przetworzone fragmenty są zapamiętane. Zmiana języka docelowego nie wymaga ponownego
rozpoznawania mowy – przetłumaczone zostają tylko istniejące kwestie.

## Wymagania

- Windows 10/11 (Linux: patrz [niżej](#linux)), **VLC 3.0.x**
- **Python 3.10–3.12** (3.9+ też zadziała) – z https://www.python.org, z zaznaczonym „Add python.exe to PATH”
- **Ollama** (https://ollama.com) albo inny serwer z API zgodnym z OpenAI (LM Studio, llama.cpp server)
- Model tłumaczący, domyślnie `translategemma:12b` (~8 GB; mieści się na karcie z 16 GB)

## Instalacja (Windows)

1. Rozpakuj folder np. do `C:\LiveTranslate` (najlepiej ścieżka **bez polskich znaków i spacji**).
2. Uruchom **`install.bat`** – skopiuje wtyczkę do `%APPDATA%\vlc\lua\`, utworzy środowisko Pythona
   (`.venv`) i zainstaluje zależności.
3. Pobierz model tłumaczący:
   ```
   ollama pull translategemma:12b
   ```
4. Uruchom **`start_engine.bat`**. Przy pierwszym starcie pobierze się model Whisper (`small` ≈ 0,5 GB).
   W oknie konsoli zobaczysz m.in. `Rozpoznawanie mowy gotowe` i `LLM gotowy`.
5. **Jednorazowo** w VLC: *Widok → Live Translate → „Włącz moduł napisów”*, potem zamknij i uruchom VLC
   ponownie. (Ustawia to `extraintf=luaintf` i `lua-intf=live_translate_intf` w preferencjach VLC.)

## Użycie

1. Uruchom `start_engine.bat` (albo przycisk *„Uruchom silnik”* w oknie wtyczki).
2. Odtwórz film → *Widok → Live Translate* → wybierz język → **Start**.
3. Okno wtyczki można zamknąć – napisy działają dalej. **Stop** wyłącza tłumaczenie.

Opcje w oknie:
- **Tłumacz na** – 36 języków z listy albo dowolny inny wpisany po angielsku (np. `Esperanto`).
- **Język mowy** – „Wykryj automatycznie” (silnik ustala język po kilku zdaniach) lub wymuszony.
- **Źródło dźwięku** – Automatycznie / Plik / Dźwięk systemowy (patrz tabela wyżej).
- **Język interfejsu** – Automatycznie (jak VLC) / English / Polski.
- **Pokaż też oryginał** – pod tłumaczeniem w nawiasie tekst oryginalny (dobre do nauki języka).
- **Analizuj cały plik** – silnik przetwarza film do końca niezależnie od odtwarzania i sam zapisze `.srt`.
- **Rozpoznawaj płeć mówiącego** – zgaduje po głosie, czy mówi mężczyzna, czy kobieta, i przekazuje to tłumaczowi
  (*zrobiłem / zrobiłam*, *byłem gotowy / byłam gotowa* – szczegóły niżej).
- **Nie łagodź wulgaryzmów** – prosi model, żeby przekleństwa tłumaczył tak dosadnie jak w oryginale.
- **Zapisz napisy .srt** – zapisuje to, co już przetłumaczone, obok filmu jako `film.pl.srt`
  (VLC wczyta je automatycznie przy kolejnym odtwarzaniu).

## Kontekst i płeć mówiącego

Pojedyncza kwestia bywa niejednoznaczna: *„I did it”* to *zrobiłem* albo *zrobiłam* zależnie od tego, kto mówi,
*„you”* to *ty* albo *wy*, a zdanie potrafi ciągnąć się przez dwa napisy. Dlatego każda kwestia trafia do modelu razem z:

- **poprzednimi kwestiami** (`[context] previous_lines`, domyślnie 4) wraz z ich tłumaczeniami – spójne słownictwo,
  zaimki, ciągłość rozmowy;
- **następnymi kwestiami** (`next_lines`, 2) – w trybie plikowym są już znane dzięki wyprzedzeniu, więc zdanie
  rozbite na dwa napisy jest tłumaczone w całości;
- **powtarzającymi się imionami** (`names`) – słowa z wielkiej litery, które wracają w filmie (*Frodo, Gandalf*),
  żeby wszędzie miały tę samą pisownię (i poprawną odmianę: *Froda, Frodzie*);
- **płcią mówiącego** – zgadywaną z wysokości głosu: mediana tonu kwestii poniżej 155 Hz → mężczyzna, powyżej
  170 Hz → kobieta. Kwestie pomiędzy, zagłuszone muzyką albo z dwoma głosami (szybka wymiana zdań) **nie dostają
  podpowiedzi** – wtedy model decyduje sam, jak dotąd. Modele czatowe dostają etykiety `[woman]` / `[man]` przed
  kwestiami, TranslateGemma – jedno zdanie w swoim prompcie (*„The text is spoken by a woman.”*).

**Dźwięk 5.1 / 7.1:** dialogi w filmach są miksowane prawie wyłącznie do **kanału centralnego**. Silnik słucha tylko
jego (`[file] center_channel = auto`), więc muzyka i efekty z pozostałych kanałów nie trafiają do Whispera – mniej
błędów rozpoznawania i dużo pewniejsze rozpoznanie płci. Ścieżki stereo działają jak wcześniej.

**Ograniczenia rozpoznawania płci:** to heurystyka. Dzieci, bardzo niskie głosy kobiet albo bardzo wysokie głosy
mężczyzn mogą zostać oznaczone źle albo wcale, a płeć osoby, *do której* się mówi, model wnioskuje tylko z dialogu.
Jeśli w danym filmie bardziej szkodzi, niż pomaga – odznacz *Rozpoznawaj płeć mówiącego* (progi można też
dostroić: `male_below_hz`, `female_above_hz`).

**Wulgaryzmy:** *Nie łagodź wulgaryzmów* dodaje polecenie, żeby niczego nie cenzurować ani nie łagodzić. Modele
czatowe stosują się do tego dobrze; TranslateGemma była uczona ostrożności i nadal może złagodzić – do napisów bez
cenzury spróbuj `SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M` (polski Bielik) albo `qwen3:14b` (`[llm] model`).

## Język interfejsu

Wtyczka, komunikaty na obrazie, konsola silnika i instalator są dostępne po **angielsku** i po **polsku**.

- **Okno w VLC i komunikaty na obrazie** – domyślnie w języku, w jakim działa VLC; można to zmienić w oknie
  (*Język interfejsu*). Wybór jest przekazywany do silnika.
- **Konsola silnika** – domyślnie język systemu; można go ustawić na stałe w `engine\config.ini`
  (`[general] language = pl`) albo przez `start_engine.bat --lang pl`. Tak ustawionego języka VLC nie zmienia.
- **`install.bat` / `start_engine.bat`** – język wyświetlania Windows; zmienna środowiskowa `LT_LANG=pl`
  (albo `en`) wymusza język i skryptów, i silnika.

**Dodanie kolejnego języka** – opis w [angielskim README](README.md#interface-language).

## Modele

**Rozpoznawanie mowy (Whisper)** – `[asr] model` w `engine\config.ini`:

| Model | Jakość | Na CPU (8 rdzeni) | Uwagi |
|---|---|---|---|
| `small` (domyślny) | dobra | ok. 5–7× szybciej niż czas rzeczywisty | bezpieczny wybór |
| `medium` | lepsza | ok. 2× | wymaga mocnego CPU |
| `large-v3-turbo` | najlepsza / szybka | ok. 1,5–2× na CPU | świetny na GPU |

W konsoli silnika każda linia `🎙 … (28 s audio w 4.1 s, x6.8)` pokazuje zapas mocy: liczba po `x`
powinna być wyraźnie > 1,5. Jeśli z `small` masz np. `x6`, spróbuj `medium`.

**Tłumaczenie (LLM)** – `[llm] model`:
- `translategemma:12b` (domyślny) – model Google wyspecjalizowany w tłumaczeniu (55 języków, w tym polski).
  Silnik automatycznie używa jego oficjalnego formatu promptu.
- `translategemma:4b` – dla słabszych kart.
- Dowolny model czatowy (np. `gemma3:12b`, `qwen3:14b`, polski Bielik
  `SpeakLeash/bielik-11b-v3.1-instruct:Q4_K_M`) – wtedy silnik używa promptu „tłumacz napisów” z kontekstem
  opisanym wyżej; modele czatowe wykorzystują go najlepiej. Modele „myślące” są obsługiwane (tag `<think>` jest
  wycinany), ale są wolniejsze – lepiej wybierać wersje bez rozumowania.

## Karty AMD (Radeon)

- **LLM**: Ollama na Windows obsługuje wiele Radeonów (np. serię RX 7000) – model tłumaczący działa na GPU.
- **Whisper**: `faster-whisper` korzysta z GPU tylko na kartach NVIDIA (CUDA), więc na Radeonie liczy się
  na **CPU** – przy modelu `small` w zupełności wystarcza, a GPU zostaje w całości dla LLM.
- Chcesz Whispera na Radeonie? Zbuduj **whisper.cpp** z Vulkanem (`cmake -B build -DGGML_VULKAN=1`)
  i uruchom serwer, np.:
  ```
  whisper-server -m ggml-large-v3-turbo.bin -l auto --port 8080
  ```
  a w `config.ini`:
  ```ini
  [asr]
  backend = openai
  url = http://127.0.0.1:8080/inference
  ```
  (`-l auto` jest ważne – bez tego serwer zakłada angielski.)

## Konfiguracja – najważniejsze opcje (`engine\config.ini`)

| Sekcja / klucz | Znaczenie |
|---|---|
| `[general] language` | język interfejsu silnika: `auto`, `en`, `pl` |
| `[asr] backend` | `faster-whisper` (w procesie), `openai` (zewnętrzny serwer), `dummy` (test bez modelu) |
| `[asr] initial_prompt` | podpowiedź dla Whispera, np. imiona bohaterów – poprawia ich pisownię |
| `[llm] url` / `model` | adres API zgodnego z OpenAI i nazwa modelu (LM Studio: `http://127.0.0.1:1234/v1`) |
| `[llm] keep_profanity` | domyślne ustawienie opcji *Nie łagodź wulgaryzmów* (okno w VLC je nadpisuje) |
| `[llm] translategemma_hints` | `false` = prompt TranslateGemmy dokładnie jak w oryginale, bez zdań o płci i wulgaryzmach |
| `[context] previous_lines`, `next_lines` | ile wcześniejszych / następnych kwestii model widzi jako kontekst |
| `[context] names` | przekazuj modelowi listę powtarzających się imion |
| `[context] speaker_gender` | domyślne ustawienie opcji *Rozpoznawaj płeć mówiącego*; `male_below_hz` / `female_above_hz` = progi |
| `[subtitles] lookahead` | o ile sekund analiza wyprzedza odtwarzanie (tryb plikowy) |
| `[subtitles] max_line_chars`, `max_lines` | łamanie napisów |
| `[file] audio_language` | przy kilku ścieżkach audio wybierz po języku, np. `eng` |
| `[file] center_channel` | `auto` = przy 5.1/7.1 słuchaj tylko kanału centralnego (dialogi); `off` = cały miks |
| `[loopback] device` | fragment nazwy urządzenia wyjściowego, gdy nie chcesz domyślnego |

Komentarze w `config.ini` są po angielsku. Port (`8765`) jest wpisany także na początku obu plików `.lua` –
zmieniaj go we wszystkich trzech miejscach.

## Rozwiązywanie problemów

| Objaw | Co zrobić |
|---|---|
| Na filmie napis *„silnik nie odpowiada”* | uruchom `start_engine.bat`; sprawdź http://127.0.0.1:8765/status w przeglądarce |
| W oknie *„Moduł napisów: nie działa”* | kliknij „Włącz moduł napisów” i **zrestartuj VLC** |
| *„LLM niedostępny”* | czy Ollama działa (ikona w zasobniku)? czy model jest pobrany (`ollama list`)? |
| Napisy *„analizuję dźwięk…”* zbyt często | komputer nie nadąża – mniejszy model Whisper albo `beam_size = 1` |
| Napisy za duże / za małe | VLC: *Narzędzia → Preferencje → Napisy/OSD → Rozmiar czcionki* (dotyczy też tych napisów) |
| Brak napisów przy plikach audio | napisy rysowane są na obrazie – w samym audio nie ma gdzie ich pokazać |
| Zła ścieżka dźwiękowa (film z dubbingiem i oryginałem) | `[file] audio_language = eng` lub `audio_stream = 1` |
| Tryb dźwięku systemowego łapie też inne aplikacje | wycisz inne źródła albo użyj trybu plikowego |
| Napisy się dublują | obok filmu leży zapisany wcześniej `film.xx.srt`, który VLC wczytał sam – wyłącz go (*Napisy → Ścieżka napisów → Wyłącz*) albo zatrzymaj Live Translate |
| Brak napisów w ogóle | VLC: *Narzędzia → Preferencje → Napisy/OSD* – wyświetlanie OSD musi być włączone |
| Złe formy (zrobiłem zamiast zrobiłam) | odznacz *Rozpoznawaj płeć mówiącego* albo dostrój `male_below_hz` / `female_above_hz` (konsola silnika pokazuje `[K]` / `[M]` przed każdą kwestią) |
| TranslateGemma zwraca dziwny tekst (np. tłumaczy samą podpowiedź) | `[llm] translategemma_hints = false` |
| Film 5.1 z dialogami poza kanałem centralnym (rzadkie) | `[file] center_channel = off` |

**Test bez modeli:** `start_engine.bat --asr-backend dummy` – silnik nie rozpoznaje mowy, tylko wykrywa,
że „ktoś mówi”, i wysyła do LLM zdanie testowe. Tak sprawdzisz VLC + LLM, zanim pobierzesz Whispera.

**Wyłączenie modułu na stałe:** *Narzędzia → Preferencje → (Pokaż ustawienia: Wszystkie) → Interfejs →
Główne interfejsy* → odznacz interpreter Lua („Lua interpreter”).

## Linux

Silnik i wtyczka działają też na Linuksie (testowane z VLC 3.0.20); tylko skrypty `.bat` są windowsowe:

```bash
mkdir -p ~/.local/share/vlc/lua/extensions ~/.local/share/vlc/lua/intf
cp vlc/lua/extensions/live_translate.lua ~/.local/share/vlc/lua/extensions/
cp vlc/lua/intf/live_translate_intf.lua ~/.local/share/vlc/lua/intf/
python3 -m venv .venv && .venv/bin/pip install -r engine/requirements.txt
.venv/bin/python engine/live_translate_engine.py
```

Tryb dźwięku systemowego powstał z myślą o Windows (WASAPI) i nie był testowany na Linuksie.

## Ograniczenia

- Przetestowane z VLC 3.0.x. VLC 4 ma inne API Lua – kod ma ścieżkę zgodności, ale nie był z nim testowany.
- Jakość zależy od Whispera: muzyka i nakładające się głosy obniżają trafność; filtr ciszy (VAD) i filtr
  typowych „halucynacji” (np. *„Napisy stworzone przez społeczność Amara.org”*) ograniczają śmieci.
- Napisy OSD VLC nie mają stylów (kolorów, kursywy) – to zwykły tekst z obrysem.
- Płeć mówiącego jest zgadywana z wysokości głosu – to heurystyka, nie rozpoznawanie mówców (patrz wyżej).

## Pliki

```
LiveTranslate/
├─ install.bat                  instalacja (wtyczka + Python + zależności)
├─ start_engine.bat             uruchomienie silnika
├─ engine/
│  ├─ live_translate_engine.py  silnik: audio → Whisper → LLM → serwer HTTP dla VLC
│  ├─ config.ini                konfiguracja (z komentarzami)
│  └─ requirements.txt
├─ vlc/lua/
│  ├─ extensions/live_translate.lua   okno w menu Widok
│  └─ intf/live_translate_intf.lua    wyświetlanie napisów (działa w tle)
└─ docs/                        zrzuty ekranu
```

API silnika (dla ciekawych): `/status`, `/config?on=1&lang=pl&src=auto&mode=auto&pos=bottom&gender=1&profanity=1&ui=pl`,
`/sub?uri=…&t=…` (używa moduł napisów), `/export`.
