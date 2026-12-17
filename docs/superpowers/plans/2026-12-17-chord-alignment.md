# Dopasowanie akordów do tekstu — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pokazać i poprawiać miejsce zmiany akordu w słowie.

**Architecture:** `arrange` wylicza wspólne segmenty dla ekranu i PDF. `HarmonyPanel` pozostaje właścicielem szkicu i zapisu. Czas odtwarzacza steruje podświetleniem.

**Tech Stack:** React, TypeScript, jsPDF, Python i Playwright.

**Spec:** `docs/superpowers/specs/2026-12-17-chord-alignment.md`

## Global Constraints

Polski interfejs od 360 px. Wyprzedzenia do 180 ms, korekta co 50 ms. Bez zmiany tekstu i automatycznego zapisu. Przetwarzanie lokalne.

## Review Focus

- Dwa akordy na jedno słowo mają osobne miejsca.
- Wstęp i pauza nie znikają przy dopasowaniu.
- Kapodaster nie zmienia zapisanego symbolu.
- Kolizja czasu pozostawia oba znaczniki.
- Zawijanie w PDF i na telefonie nie odrywa symbolu od tekstu.

### Task 1: Wspólny układ słów i akordów

**Files:** `web/src/songbook.ts`, `web/src/Songbook.tsx`, `web/src/songbook.css`, `web/src/songbookPdf.ts`, `tests/test_songbook_frontend.py`.

**Interfaces:** `segments(text: string, start: number, end: number, markers: Marker[]): { text: string; markers: Marker[]; offset: number }[]`. Offset to indeks w tekście. Zachować pojedynczą komórkę słowa dla przewijania.

- [ ] `test_inner_word_changes`: dla „Zażółć” od 1 do 1,9 s sprawdzić `self.assertEqual(parts, ["Za", "żółć"])` z Bm7 i G; D przy 0 pozostaje osobno. Sprawdzić pusty znacznik, `self.assertLessEqual(scroll_width, client_width)` przy 360 px oraz PDF z oboma symbolami nad właściwymi fragmentami.
- [ ] `python -m unittest discover -s tests -p test_songbook_frontend.py` — RED: brak podziału.
- [ ] Oszacować polskie granice sylab na podstawie grup samogłosek, użyć najbliższego początku sylaby względem czasu w słowie. Dla braku granic zachować całe słowo. Nie rozdzielać znaków złożonych. Renderować kolumny symbol–tekst, zachować całe słowo jako cel przewijania i dostępny przycisk. W PDF mierzyć te same kolumny i zawijać całe słowa.
- [ ] Powtórzyć testy na zbudowanym frontendzie; sprawdzić przewijanie, diagramy i brak nakładania symboli.
- [ ] `git commit -m "Align chord changes within lyrics on screen and in PDF"`

### Task 2: Ręczna korekta na osi utworu

**Files:** `web/src/HarmonyPanel.tsx`, `web/src/Songbook.tsx`, `web/src/songbook.css`, `tests/test_songbook_frontend.py`.

**Interfaces:** `moveMarker(index: number, time: number): void` operuje na źródłowym indeksie znacznika, bez transpozycji. Wykorzystać segmenty z zadania 1 i istniejące `save()`.

- [ ] `test_adjust_chord`: z kapodastrem 2 wybrać G w 1,5 s, przesunąć o 50 ms, cofnąć, wskazać sylabę, sprawdzić blokadę kolizji z A7 przy 2 s. Przed zapisem `self.assertEqual(puts, [])`, po zapisie `self.assertEqual(puts[0]["changes"][2]["chord"], "G")` i sprawdzić wybrany czas.
- [ ] Uruchomić testy śpiewnika — RED: brak „Dopasuj akordy”.
- [ ] W trybie korekty wyświetlić klikalne sylaby, wybrany symbol i czas, przyciski ±50 ms, odsłuch, cofnięcie i jawny zapis. Odrzucać czasy poza nagraniem i kolizje; zachować szkic po błędzie zapisu. Zwykłe kliknięcia poza korektą nadal przewijają odtwarzacz.
- [ ] `npm --prefix web run build`, testy śpiewnika i `python -m unittest discover -s tests` na lokalnym serwerze — zero błędów. Zweryfikować ponowne otwarcie, dotyk, klawiaturę, pętlę i transpozycję.
- [ ] `git commit -m "Edit chord timing directly from the songbook"`
