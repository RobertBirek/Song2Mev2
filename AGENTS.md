# Song2Me

- Rozmawiaj z użytkownikiem zawsze po polsku.
- [Poprzednie Song2Me](https://github.com/RobertBirek/Song2Me) to prototyp referencyjny. Główny scenariusz nowej wersji: import → separacja → zsynchronizowany mikser → eksport.
- Wdrożenie `song2me.birek.online` korzysta ze współdzielonego Caddy. `compose.yaml` ogranicza CPU i RAM kontenerów Song2Me; nie wystawiaj portu API bezpośrednio na VPS-ie.
- Kolejka i projekty są w tym samym wolumenie SQLite/audio. Uruchamiaj tylko jeden proces roboczy. Hasło dostępu jest plikiem lokalnym ignorowanym przez Git.
