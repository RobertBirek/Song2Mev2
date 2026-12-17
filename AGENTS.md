# Song2Me

- Rozmawiaj z użytkownikiem zawsze po polsku.
- [Poprzednie Song2Me](https://github.com/RobertBirek/Song2Me) to prototyp referencyjny. Główny scenariusz nowej wersji: import → separacja → zsynchronizowany mikser → eksport.
- Wdrożenie `song2me.birek.online` korzysta ze współdzielonego Caddy. `compose.yaml` ogranicza CPU i RAM kontenerów Song2Me; nie wystawiaj portu API bezpośrednio na VPS-ie.
- Kolejka i projekty są w tym samym wolumenie SQLite/audio. Uruchamiaj tylko jeden proces roboczy. Hasło dostępu jest plikiem lokalnym ignorowanym przez Git.

## Zamykanie prac

Po każdej ukończonej funkcji, poprawce lub operacji zmieniającej repozytorium Song2Me obowiązkowo użyj skilla `song2me-finish` przed końcowym raportem. Jeśli narzędzie go nie widzi, przeczytaj i wykonaj [.opencode/skills/song2me-finish/SKILL.md](.opencode/skills/song2me-finish/SKILL.md).

Użytkownik wybrał na stałe: weryfikacja, scalenie lokalne z `main`, push do GitHub `origin/main`, wdrożenie zmian aplikacji na `song2me.birek.online`, kontrola działania i dopiero potem bezpieczne porządki. Nie pytaj ponownie o zgodę na standardową integrację i wdrożenie. Nowsze polecenie użytkownika ma pierwszeństwo. Zmiany wyłącznie dokumentacji, testów lub instrukcji agenta bez wpływu na aplikację nie wymagają restartu usług.
