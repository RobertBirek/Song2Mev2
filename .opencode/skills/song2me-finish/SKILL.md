---
name: song2me-finish
description: Use when an agent finishes a Song2Me change, resumes interrupted Git integration or production deployment, or receives a request to merge, push, deploy or clean up branches and worktrees.
---

# Zakończenie pracy w Song2Me

Stała decyzja użytkownika: po weryfikacji scal lokalnie, opublikuj na GitHubie, wdróż zmiany aplikacji na produkcję, sprawdź wynik i posprzątaj bez kolejnego pytania. Obowiązuje również po restarcie. Respektuj nowsze ograniczenia użytkownika, np. „tylko lokalnie” lub „bez wdrożenia”. Przy samej analizie bez zmian nie publikuj.

## Procedura

1. Sprawdź `git status -sb`, `git worktree list --porcelain`, `git branch -avv` oraz adresy pobierania i wysyłania `origin` (wyłącznie GitHub `RobertBirek/Song2Mev2`; nie ujawniaj poświadczeń). Wykonaj `git fetch origin main`. Zidentyfikuj gałąź i SHA zadania. Sprawdź zakres zmian i testy odpowiednie do zadania. Commituj wyłącznie jawnie wybrane pliki zadania, bez sekretów.
2. Obejrzyj `git log --oneline origin/main..main` i zakres gałęzi zadania. Przy obcych commitach, brudnym katalogu integracji, nieudanych testach lub niejasnym pochodzeniu zatrzymaj publikację. Nie włączaj dodatkowych gałęzi produkcyjnych.
3. Przejdź do czystego, nieprodukcyjnego worktree z `main` albo użyj `git switch main`, gdy gałąź jest wolna. Aktualizuj `git merge --ff-only origin/main`. Scal `git merge --ff-only <gałąź-zadania>`, jeśli potrzeba. Jeśli gałąź zadania i aktualny `main` rozeszły się, scal aktualny `main` do własnej gałęzi zadania, sprawdź wynik, ponów testy i fast-forward. Przy konflikcie lub rozbieżności lokalnego i zdalnego `main` zachowaj pracę i zgłoś blokadę.
4. Sprawdź `git diff --check origin/main..main`, zakres publikacji oraz zgodność drzewa `main` z przetestowanym wynikiem. Wypchnij `git push origin refs/heads/main:refs/heads/main`. Potwierdź równość `git rev-parse main` i SHA z `git ls-remote origin refs/heads/main`. Po odrzuceniu push pobierz stan i zdiagnozuj; wstrzymaj sprzątanie do potwierdzenia publikacji.
5. Wykonaj poniższą procedurę produkcyjną. Sprzątaj dopiero po potwierdzonym sukcesie lub świadomym pominięciu wdrożenia.

## Produkcja — song2me.birek.online

1. Ustal zakres ukończonego zadania. Przy zmianach wyłącznie dokumentacji, testów lub skilla bez wpływu na działanie aplikacji pomiń restart i podaj przyczynę. Dla zmian aplikacji, zależności lub konfiguracji wykonaj wdrożenie. Po wznowieniu sprawdź zapis wydania, obrazy, `.env` i działające kontenery. Jeśli właściwa wersja już działa, ponów kontrolę bez restartu.
2. W `/opt/song2me` sprawdź Compose, zdrowie usług, kolejkę, wolne miejsce, brak równoległego wydania i identyfikatory obrazów. Zapisz poza repozytorium z ograniczonym dostępem poprzednią konfigurację, tagi i ID obrazów, SHA GitHub oraz SHA wydania. Zachowaj poprzednie obrazy i wolumeny. Przed zmianami danych sprawdź aktualną odtwarzalną kopię. Wstrzymaj operację przy ryzyku utraty danych, nieodwracalnej migracji lub braku bezpiecznego powrotu.
3. Porównaj kod działającego wydania z publikowanym SHA. Produkcja może zawierać dodatkowe funkcje. W takim przypadku w osobnym worktree wydania na bazie aktualnej produkcji zintegruj wyłącznie sprawdzony zakres zadania z GitHuba. Zachowaj funkcje produkcyjne i zanotuj powiązanie obu SHA. Przy niejasnej bazie, konflikcie lub nieprzetestowanej różnicy zatrzymaj wydanie. Zbuduj lokalnie wersjonowane obrazy ze sprawdzonego drzewa, przetestuj wynik i potwierdź zgodność SHA i ID tuż przed przełączeniem.
4. Użyj istniejącego projektu Compose i wspólnego Caddy. Zachowaj limity, sekrety i wolumeny; nie wystawiaj portu API. Przy samym frontendzie nadaj dotychczasowemu obrazowi workera również nowy tag, sprawdź oba ID i wymień tylko API: `SONG2ME_VERSION="$new" docker compose up -d --no-build --pull never --no-deps api`. Przy zmianie workera wstrzymaj przyjmowanie zadań, poczekaj na zakończenie aktywnych prac i zatrzymaj starą instancję przed uruchomieniem nowej. Nigdy nie uruchamiaj dwóch workerów. Jeśli kolejki nie można bezpiecznie opróżnić, wstrzymaj wydanie.
5. Sprawdź faktyczne ID obrazów, zdrowie API i dokładnie jednego workera, brak portu publicznego API, dostęp przez HTTPS, wersję zasobów, bibliotekę oraz zmienioną funkcję bez nadpisywania danych użytkownika. Przy samym frontendzie sprawdź, że worker nie został odtworzony. Po sukcesie utrwal `SONG2ME_VERSION` w `.env`, zachowując inne ustawienia i prawa dostępu. Sprawdź zgodność Compose z działającymi obrazami, wznowienie kolejki i zapisz wynik.
6. Przed przełączeniem przygotuj rollback. Przy niepowodzeniu po przełączeniu przywróć poprzednie obrazy i konfigurację, jeśli są zgodne z danymi, i ponów kontrole. Nie cofaj danych automatycznie. Przy błędzie, niepewnym stanie lub wycofaniu zachowaj materiały wydania, wstrzymaj porządki i zgłoś blokadę wraz ze stanem usług.

## Porządki i raport

Zrób ponowny spis gałęzi i worktree. Sprzątaj tylko zakończone lokalne zadania, których końcówka jest przodkiem potwierdzonego `origin/main` (`git merge-base --is-ancestor <sha> origin/main`). Wyklucz `main`, bieżące sesje, otwarte PR, produkcję, wydania, kopie, rollback, blokady oraz niepewną własność. Sprawdź `git -C <ścieżka> status --porcelain --ignored=matching` i zależności usług. Zachowaj katalogi z nieznanymi, ignorowanymi lub niezapisanymi danymi. Usuń wyłącznie własne odtwarzalne artefakty zadania. Z bezpiecznego katalogu ponownie sprawdź stan i SHA, następnie `git worktree remove <ścieżka>` i `git branch -d -- <gałąź>`. Gałęzie na GitHubie usuwaj tylko na odrębne polecenie.

Zweryfikuj status, SHA na GitHubie, gałęzie i worktree. Podaj wyniki testów, SHA GitHub, wersję i wynik kontroli produkcji lub powód pominięcia wdrożenia, usunięte elementy i przyczyny zachowania pozostałych.

## Typowe pułapki

| Sytuacja | Decyzja |
|---|---|
| Lokalny `main` już scalony | Zweryfikuj zakres i dokończ push. |
| Lokalne i zdalne SHA identyczne | Sprawdź etap produkcyjny. Sam push nie potwierdza wdrożenia. |
| „Katalog jest czysty” | Sprawdź również ignorowane pliki i użycie przez usługi. |
| Odrzucona operacja | Bez force push, `reset --hard`, `git clean`, `-D` i wymuszonego usuwania worktree. |

Przykład: po publikacji `fix-capo` usuń jego nieużywany, pusty poza plikami Git worktree i scaloną gałąź. Zachowaj `/opt/song2me` z konfiguracją oraz katalog wydania używany do przywracania.
