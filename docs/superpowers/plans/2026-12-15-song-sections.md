# Song2Me – części utworu i pętle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pozwolić muzykowi znaleźć powtarzającą się część utworu i ćwiczyć ją w pętli z granicami na początku taktów.

**Architecture:** Analiza na żądanie w przeglądarce wykorzysta zdekodowane ścieżki i siatkę rytmu. Wybrana propozycja trafi do istniejącej pętli i formularza zapisu fragmentów.

**Tech Stack:** React, TypeScript, Web Audio, Playwright, unittest.

**Spec:** [Wymagania użytkowe](#wymagania-użytkowe) poniżej.

## Wymagania użytkowe

W panelu „Rytm i metronom” użytkownik może włączyć przyciąganie A–B do taktów. W panelu „Części utworu” uruchamia analizę i widzi chronologiczny pasek odcinków oraz listę sugerowanych nazw z czasami. Wybór części ustawia pętlę i głowicę na jej początku. Użytkownik może poprawić granice przyciskami A i B, zmienić nazwę i zapisać fragment. Ponowna analiza nie zapisuje ani nie usuwa fragmentów.

## Global Constraints

- Domyślnie przyciąganie wyłączone. Zachować czas źródłowy, próg pętli 0,05 s i limit nazwy 80 znaków.
- Bez nowych zależności, migracji SQLite i dodatkowych procesów roboczych.
- Nazwy części są sugestiami, nie rozstrzygnięciem o formie muzycznej.

## Review Focus

- Przesunięty początek taktu i metrum 3/4: liczyć od kotwicy.
- Niepełny ostatni takt: koniec utworu jest dopuszczalną granicą.
- Bardzo bliskie A i B: nie tworzyć pustej pętli.
- Cisza i stały sygnał: nie sugerować fikcyjnych refrenów.
- Zmiana projektu: wyczyścić propozycje i roboczą nazwę.

---

### Task 1: Przyciąganie A–B

**Files:** `web/src/beat.ts`, `web/src/RhythmPanel.tsx`, `web/src/main.tsx`, `tests/test_beat_frontend.py`.

**Interfaces:** `snapBar(time: number, rhythm: Rhythm, duration: number): number`, `Rhythm.snap: boolean`.

- [ ] Dodać `test_snap_bar`: 120 BPM, 3/4, kotwica 0,25 s, długość 8 s. Sprawdzić `assertEqual([A, B], [1.75, 8])` dla 1,6 i 7,99 s oraz odrzucenie B równego A. Po wyłączeniu sprawdzić `assertAlmostEqual(A, 1.6, places=2)`.
- [ ] Przy serwerze `web/dist` na porcie 5173 uruchomić `python -m unittest discover -s tests -p test_beat_frontend.py -k snap_bar`; oczekiwany brak kontrolki.
- [ ] Dodać przełącznik i obliczać najbliższą granicę spośród początku, końca i taktów co `60 * beats / bpm` od kotwicy. Stosować tylko przy ręcznym ustawianiu A i B, z użyciem `updateLoop`.
- [ ] Wykonać `npm --prefix web run build`, powtórzyć test i sprawdzić cofnięcie zmiany.
- [ ] Zatwierdzić `git commit -m "Snap manual loop boundaries to the current bar grid"` po dodaniu plików zadania.

### Task 2: Rozpoznanie i ćwiczenie części

**Files:** nowe `web/src/sections.ts`, `web/src/SectionsPanel.tsx`, `tests/test_sections_frontend.py`; zmiany `web/src/main.tsx`, `web/src/SavedFragments.tsx`, `web/src/style.css`, `README.md`.

**Interfaces:** `detectSections(buffers: Buffers, rhythm: Rhythm): Section[]`, `type Section = { name: string; start: number; end: number }`; panel wywołuje `onSelect(section: Section)`.

- [ ] Dodać `test_repeated_chorus` z pięcioma ośmiosekundowymi częściami przy 120 BPM: instrumentalne intro, zwrotka, głośny refren, zwrotka, powtórzony refren. Sprawdzić `assertEqual(chorus_starts, [16, 32])` i po wyborze drugiego `assertEqual((A, B), (32, 40))`. Po edycji sprawdzić zapis własnej nazwy i granic dopiero po kliknięciu zapisu.
- [ ] Dodać `test_silence_and_project_switch`: po zmianie projektu `assertEqual(suggestions.count(), 0)` i `assertEqual(name.input_value(), "")`; po analizie ciszy i stałego tonu oczekiwać braku podziału.
- [ ] Uruchomić `python -m unittest discover -s tests -p test_sections_frontend.py`; oczekiwany brak panelu.
- [ ] Dla każdego taktu zmierzyć energię wokalu, perkusji i innych instrumentów przed regulacją miksu. W porównaniu 16 ścieżek użyć grupy A. Wykryć trwałe zmiany proporcji, grupować podobne odcinki; powtarzalne, mocne partie wokalne oznaczyć jako możliwe refreny, instrumentalny początek jako intro, eksponowaną gitarę bez wokalu jako możliwe solo. Przy niepewności stosować neutralne nazwy.
- [ ] Zbudować panel z proporcjonalnym paskiem i przyciskami z czasem. Przekazywać wybór do `updateLoop(true, updated, section.start)` i formularza nazwy. Resetować propozycje po zmianie projektu lub siatki. Opisać obsługę i ograniczenia w README.
- [ ] Zbudować frontend, powtórzyć testy panelu, sprawdzić ekran 320 px i wykonać `python -m unittest discover -s tests` oraz testy PyTorch w obrazie workera. Sprawdzić `git diff --check`.
- [ ] Zatwierdzić `git commit -m "Suggest song sections for practice and saved loops"` po dodaniu plików zadania.
- [ ] Zbudować obrazy z tagiem commitu. Przy wolnej kolejce wdrożyć przez Compose, sprawdzić oba healthchecki, wersję, projekty, zasoby HTTPS i odpowiedź 401 bez logowania.
