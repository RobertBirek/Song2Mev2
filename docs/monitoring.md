# Kontrola Song2Me na VPS

`song2me-monitor.timer` uruchamia jednorazową kontrolę 5 minut po starcie hosta, potem co 5 minut (dokładność 5 s). Wynik trafia do dziennika systemd. Monitor nie wysyła powiadomień, nie otwiera portów i nie podejmuje prób naprawy.

## Instalacja i kontrola na żądanie

Na hoście z projektem Compose `song2me` oraz [skonfigurowanymi kopiami lokalnymi i S3](../README.md#kopie-projektów-na-vps) wykonaj jako root:

```bash
cd /opt/song2me
systemd-analyze verify deploy/song2me-monitor.{service,timer}
install -m 644 deploy/song2me-monitor.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now song2me-monitor.timer
systemctl list-timers --all song2me-monitor.timer
```

W dowolnym momencie możesz zlecić kontrolę i odczytać wynik:

```bash
systemctl start song2me-monitor.service
journalctl -u song2me-monitor.service -n 20 --no-pager
```

Przykład: `Song2Me: OK; running=1 queued=2 failed=1`. Kod `0` oznacza brak alarmów. Po sukcesie usługa typu `oneshot` wraca do `inactive (dead)`. Przy kodzie `1` sprawdź przyczyny w wierszu `ALARM` i porównaj z poprzednimi wpisami. Kod `2` oznacza próbę przekazania parametrów. Przy braku wpisów sprawdź timer monitora i dziennik samej jednostki. Limit uruchomienia to 50 s, w tym do 8 s na każde z czterech poleceń i do 2 s oczekiwania na blokadę SQLite przy pojedynczej próbie odczytu.

## Co oznacza alarm

- **Compose:** `docker compose ps --all` powinno pokazać po jednym kontenerze `api` i `worker` w stanie `running` i `healthy`. Kontrole Compose sprawdzają prywatne API i sygnał życia właściciela blokady workera. W czasie wymiany obrazów sprawdź też następną próbkę. Monitor nie sprawdza publicznego HTTPS ani Caddy.
- **Kolejka:** w tabelach `projects`, `refinement_jobs`, `lyrics_jobs` i `harmony_jobs` może być najwyżej jedno zadanie `running`. Najdłuższe zadanie, karaoke, ma limit 4 h. Alarm po 4 h 15 min uwzględnia jeszcze 90 s ważności sygnału, 120 s na reakcję workera i dwa odstępy kontroli. Krótsze limity poszczególnych zadań obsługuje worker.
- **Oczekiwanie:** przy zajętym workerze kolejne zadania mogą czekać. Alarm pojawia się, gdy to samo zadanie pozostaje `queued` przez co najmniej 15 min obserwacji bez `running`. To trzy odstępy kontroli przy zwykłym sprawdzaniu kolejki przez workera co 2 s. Zmiana zadania lub przerwa w obserwacjach dłuższa niż 12 min (dwa odstępy z zapasem) rozpoczyna pomiar od nowa.
- **Nieudane zadania:** `failed` podaje liczbę zapisanych niepowodzeń. Pierwszy odczyt ustala stan odniesienia. Nowo zauważony błąd wywołuje alarm raz. Z dziennika odczytasz go także po powrocie monitora do `OK`.
- **Miejsce:** utrzymuj co najmniej 8 GiB wolnego na każdym systemie plików z wolumenem projektów, lokalnym repozytorium Restic i katalogami roboczymi obu kopii. Sama rezerwa nie gwarantuje miejsca na dane kolejnej kopii.
- **Systemd:** sprawdź aktywność `song2me-backup.timer`, wynik `song2me-backup.service` i `song2me-s3.service` oraz powiązanie `OnSuccess` między nimi. Po udanej kopii usługa zeruje licznik ponowień i może pozostawać bezczynna.

W stanach `activating` i `deactivating` monitor porównuje `NRestarts` z `StartLimitBurst`. Pierwsza próba ma `NRestarts=0`. Alarm pojawia się przy `NRestarts >= StartLimitBurst`, czyli od czwartej próby S3 i piątej lokalnej, także przy świeżych potwierdzeniach. Brak poprawnych liczników też powoduje alarm. Długie próby mogą przekroczyć okno, w którym systemd ogranicza liczbę uruchomień. Przykładowo po trzech próbach S3 po 2 h z przerwami po 30 min czwarta próba zacznie się po 7 h 30 min, już poza oknem 6 h.

## Potwierdzenia kopii

Monitor sprawdza treść oraz czas modyfikacji dwóch zwykłych plików. Brak pliku, dowiązanie, niepoprawny format lub data w przyszłości powodują alarm.

| Plik | Maksymalny wiek | Jak wyliczono limit |
|---|---:|---|
| `/var/lib/song2me-backup/verified.json` | 30 h | 24 h między kopiami, do 4 h na cztery próby po 45 min i trzy przerwy po 20 min, 2 h na zmianę czasu i opóźnienie startu. |
| `/var/lib/song2me-s3/last-restore` | 8 dni 12 h | Po 7 dniach termin próbnego odtworzenia może przypaść tuż po dziennej kontroli, stąd dodatkowa doba. Zapas obejmuje do 4 h na kopię lokalną, 7 h na trzy próby S3 po 2 h i dwie przerwy po 30 min oraz 1 h na zmianę czasu. |

W `verified.json` muszą być pełne identyfikatory `id`, `sha256`, opcjonalnie `original`, oraz dodatnia całkowita liczba `bytes`. Plik `last-restore` zawiera pełny identyfikator odtworzonej migawki S3. Potwierdza ostatnie próbne odtworzenie. Wynik dziennego kopiowania sprawdź w `journalctl -u song2me-s3.service`. Monitor nie łączy się z S3 i nie uruchamia Restic.

## Dane i ograniczenia

Jednostka korzysta z lokalnych gniazd Dockera i systemd. Dostęp do gniazda Dockera jest uprzywilejowany. Chroń katalog wydania oraz pliki jednostek przed zapisem przez osoby nieuprawnione. Monitor nie wymaga haseł, `.env`, `.secrets` ani profilu S3. Do dziennika trafiają liczniki i stałe komunikaty, bez nazw utworów, identyfikatorów, treści błędów zadań ani wyjścia poleceń.

Systemd udostępnia wolumen do odczytu. Monitor otwiera SQLite w trybie `mode=ro` i uwzględnia zatwierdzone zmiany w WAL. Gdy pliku WAL nie ma, stosuje `immutable=1`, żeby uniknąć tworzenia plików pomocniczych. Odrzuca taki odczyt, jeśli podczas kontroli pojawił się dziennik lub zmienił się plik bazy.

Przy zmianie stanu WAL lub gdy plik WAL pojawi się przed indeksem SHM, monitor ponawia odczyt do dwóch razy z przerwą 100 ms. Pozwala to procesowi zapisującemu przygotować indeks. Łączna przerwa wynosi najwyżej 200 ms. Jeśli nadal brakuje SHM, monitor zgłasza błąd SQLite i pozostawia pliki bez zmian.

`projects.created` oznacza utworzenie projektu, także po ponowieniu separacji. Czas oczekiwania liczy się od pierwszej obserwacji według zegara monotonicznego. W prywatnym `/run/song2me-monitor/queue.json` pozostają tylko czasy i skróty SHA-256 z rodzaju zadania, identyfikatora, pola `created` i stanu. Restart hosta zeruje historię. Zmiany między próbkami mogą pozostać niewidoczne, np. ponowienie separacji i kolejny błąd tego samego projektu w ciągu 5 minut.
