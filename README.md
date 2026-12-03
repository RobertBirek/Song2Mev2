# Song2Me

Prywatne studio do ćwiczeń: wgrywasz i odsłuchujesz utwór, a następnie wybierasz rozdzielenie na cztery lub sześć ścieżek albo tryb karaoke (wokal i podkład). W przeglądarce możesz wyciszyć swoją partię, zapętlić fragment i pobrać WAV. Odtwarzanie i eksport działają w przeglądarce. Pierwsze wydanie obsługuje wspólną, prywatną bibliotekę jednego konta.

W trybie karaoke dostępny jest szybszy Demucs (podkład to suma basu, perkusji i pozostałych instrumentów) oraz wolniejszy Mel-Band. Nie ma gwarancji, że jeden model zabrzmi lepiej dla każdego utworu.

Tryb testowy porównuje trzy przebiegi Demucs: cztery ścieżki z oryginału (A), sześć z oryginału (B) oraz sześć ze ścieżki „Pozostałe” grupy A (C). Grupa C zawiera bezpośredni wynik modelu, a nie resztę wyliczoną przez odejmowanie. Mikser odtwarza i eksportuje wyłącznie aktywną grupę; pozostałe są pobierane dopiero po ich wybraniu. Wszystkie grupy mają jednakowy zapas 12 dB, aby zachować porównywalny poziom bez osobnej normalizacji ścieżek. Test może zająć do 45 minut i rezerwuje dwukrotnie więcej miejsca niż zwykły projekt.

## VPS

- Adres: `https://song2me.birek.online`. Reguła dla istniejącego Caddy jest w `deploy/Caddyfile`; API ma alias `song2me-api` w istniejącej sieci `proxy`.
- Nazwa użytkownika to `song2me`; hasło jest w `/opt/song2me/.secrets/access`. Plik musi być czytelny dla UID `10001` w kontenerze. Nie umieszczaj go w Git ani w obrazie.
- `docker compose up -d --build` uruchamia API i jeden proces roboczy. Pierwsza separacja może trwać dłużej, bo worker pobiera wagi Demucs lub Mel-Band RoFormer Kim do wolumenu `models`.
- Licencja wag Mel-Band Kim wymaga weryfikacji przed komercyjnym lub publicznym użyciem: [karta oryginalnego modelu](https://huggingface.co/KimberleyJSN/melbandroformer) oznacza MIT, natomiast [rejestr biblioteki](https://github.com/openmirlab/melband-roformer-infer/blob/02099e62325506a1a52d81a923f5f678bdc9285d/src/mel_band_roformer/config/checkpoints.toml) podaje CC-BY-NC-SA-4.0.
- Limit importu: 100 MiB i 5 minut; jedno zadanie na raz, maks. 15 minut dla Demucs lub 4 godziny dla karaoke. Karaoke na CPU może zajmować kolejkę wiele godzin. Biblioteka przyjmuje do 10 projektów, rezerwując 512 MiB na każdy (starsze projekty pozostają dostępne). Usuń niepotrzebne projekty w interfejsie.
- `docker compose logs -f api worker` pokazuje stan usług. Wolumen `projects` zawiera audio i bazę SQLite; kopie wykonuj razem, najlepiej przy zatrzymanym Song2Me.

## Weryfikacja

```sh
cd web && CHOKIDAR_USEPOLLING=1 npm exec vite -- --host 127.0.0.1 --port 5173
```

W drugim terminalu:

```sh
python3 -m unittest discover -s tests
npm --prefix web ci
npm --prefix web run build
docker compose config --quiet
```

Test przeglądarkowy `tests/test_frontend.py` wymaga Pythona z Playwright i zainstalowanego Chromium; przechwytuje API i używa wyłącznie syntetycznych próbek audio.
