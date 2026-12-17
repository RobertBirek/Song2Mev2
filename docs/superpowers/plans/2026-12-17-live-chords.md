# Live chords Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pokazać gitarzyście grany akord, zgodność i moment zmiany bez przerywania podkładu.

**Architecture:** Web Audio dostarcza widmo mikrofonu. Śpiewnik przekazuje brzmiące akordy i czas odtwarzania do lokalnego trenera.

**Tech Stack:** React, TypeScript, Playwright.

**Spec:** Ustalenia w rozmowie: „Graj dalej”, rozpoznany akord, ocena zgodności i czasu zmiany.

## Global Constraints

Mikrofon tylko na żądanie, bez zapisu i wysyłania. Bez sterowania odtwarzaczem.

## Review Focus

- Cisza i pojedynczy ton nie dają trafienia.
- Przy kapodastrze porównujemy brzmienie.
- Spóźnienie nie zatrzymuje utworu.
- Zmiana instrumentu zwalnia mikrofon również po opóźnionej zgodzie.
- Odmowa dostępu pozwala ponowić próbę.

---

### Task 1: Trener w śpiewniku

**Files:** `web/src/{LiveChords.tsx,liveChord.ts,Songbook.tsx,main.tsx,songbook.css}`, `tests/test_songbook_frontend.py`.

**Interfaces:** `detectChord(spectrum: Float32Array, binHz: number): string`, `LiveChords` przyjmuje znaczniki `Sheet`, tempo, czas i stan odtwarzania.

- [ ] Dodaj testy `test_live_*` dla pięciu przypadków powyżej, np. `expect(panel).to_contain_text("Za późno")`.
- [ ] Uruchom testy Playwright na dotychczasowym buildzie: brak przycisku trenera.
- [ ] Dopasuj szczyty widma do `editableChords`, przyjmij tolerancję ±150 ms i pokaż pierwsze stabilne wejście. Wyłącz stroik na czas treningu.
- [ ] `bash /tmp/opencode/learning-check live-chords build test_songbook_frontend` — oczekiwany sukces.
- [ ] Commit zmian, pełna regresja, przegląd i `song2me-finish`.
