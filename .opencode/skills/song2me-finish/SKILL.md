---
name: song2me-finish
description: Use when an agent finishes any Song2Me feature, fix, documentation or repository change, resumes interrupted Git integration, or receives a request to merge, push or clean up branches and worktrees.
---

# Zakończenie pracy w Song2Me

Stała decyzja użytkownika: po weryfikacji scal lokalnie, opublikuj na GitHubie i posprzątaj bez kolejnego pytania. Obowiązuje również po restarcie. Respektuj nowsze ograniczenia użytkownika, np. „tylko lokalnie”. Przy samej analizie bez zmian nie publikuj. Wdrożenie wymaga osobnego zlecenia.

## Procedura

1. Sprawdź `git status -sb`, `git worktree list --porcelain`, `git branch -avv` oraz adresy pobierania i wysyłania `origin` (wyłącznie GitHub `RobertBirek/Song2Mev2`; nie ujawniaj poświadczeń). Wykonaj `git fetch origin main`. Zidentyfikuj gałąź i SHA zadania. Sprawdź zakres zmian i testy odpowiednie do zadania. Commituj wyłącznie jawnie wybrane pliki zadania, bez sekretów.
2. Obejrzyj `git log --oneline origin/main..main` i zakres gałęzi zadania. Przy obcych commitach, brudnym katalogu integracji, nieudanych testach lub niejasnym pochodzeniu zatrzymaj publikację. Nie włączaj dodatkowych gałęzi produkcyjnych.
3. Przejdź do czystego, nieprodukcyjnego worktree z `main` albo użyj `git switch main`, gdy gałąź jest wolna. Aktualizuj `git merge --ff-only origin/main`. Scal `git merge --ff-only <gałąź-zadania>`, jeśli potrzeba. Jeśli gałąź zadania i aktualny `main` rozeszły się, scal aktualny `main` do własnej gałęzi zadania, sprawdź wynik, ponów testy i fast-forward. Przy konflikcie lub rozbieżności lokalnego i zdalnego `main` zachowaj pracę i zgłoś blokadę.
4. Sprawdź `git diff --check origin/main..main`, zakres publikacji oraz zgodność drzewa `main` z przetestowanym wynikiem. Wypchnij `git push origin refs/heads/main:refs/heads/main`. Potwierdź równość `git rev-parse main` i SHA z `git ls-remote origin refs/heads/main`. Po odrzuceniu push pobierz stan i zdiagnozuj; wstrzymaj sprzątanie do potwierdzenia publikacji.
5. Zrób ponowny spis gałęzi i worktree. Sprzątaj tylko zakończone lokalne zadania, których końcówka jest przodkiem potwierdzonego `origin/main` (`git merge-base --is-ancestor <sha> origin/main`). Wyklucz `main`, bieżące sesje, otwarte PR, produkcję, wydania, kopie, rollback, blokady oraz niepewną własność. Sprawdź `git -C <ścieżka> status --porcelain --ignored=matching` i zależności usług. Zachowaj katalogi z nieznanymi, ignorowanymi lub niezapisanymi danymi. Usuń wyłącznie własne odtwarzalne artefakty zadania. Z bezpiecznego katalogu ponownie sprawdź stan i SHA, następnie `git worktree remove <ścieżka>` i `git branch -d -- <gałąź>`. Gałęzie na GitHubie usuwaj tylko na odrębne polecenie.
6. Zweryfikuj status, SHA na GitHubie, gałęzie i worktree. Podaj wyniki testów, SHA, usunięte elementy i przyczyny zachowania pozostałych.

## Typowe pułapki

| Sytuacja | Decyzja |
|---|---|
| Lokalny `main` już scalony | Zweryfikuj zakres i dokończ push. |
| Oba SHA identyczne | Przejdź do bezpiecznych porządków. |
| „Katalog jest czysty” | Sprawdź również ignorowane pliki i użycie przez usługi. |
| Odrzucona operacja | Bez force push, `reset --hard`, `git clean`, `-D` i wymuszonego usuwania worktree. |

Przykład: po publikacji `fix-capo` usuń jego nieużywany, pusty poza plikami Git worktree i scaloną gałąź. Zachowaj `/opt/song2me` z konfiguracją oraz katalog wydania używany do przywracania.
