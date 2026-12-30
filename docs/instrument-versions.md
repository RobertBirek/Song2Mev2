# Wersje instrumentów w Song2Me

## Źródła i porównanie

Standard to zapisane cztery partie i wcześniejsze wydzielenie pianina i gitary z „Pozostałych”. Bezpośredni HTDemucs 6s przetwarza oryginał. Banquet przetwarza oryginał, wykorzystując do rozpoznania barwy najgłośniejsze dziesięć sekund odpowiedniej wydzielonej partii. To eksperyment zależny od jakości wzorca. Dla wzorca poniżej −60 dBFS RMS zachowujemy tę partię bez zmian. Gdy oba wzorce są zbyt ciche, analiza kończy się bez publikacji. Pojedynczy nietrafiony wybór można poprawić w mikserze.

Adaptacja CPU współdzieli obliczenia dla dwóch instrumentów. Używa okien 6 s, kroku 3 s, okna Hanna i zera poza granicą nagrania. Oryginalny eksperyment autorów stosował inne parametry i osobne wzorce. Jego wyniki nie opisują wdrożenia w Song2Me.

W prywatnym teście z 30 grudnia 2026 r. użyto czterech lokalnych wycinków po 12 s. Wybór według najwyższej energii dotychczasowej partii pianina w pełnych 12-sekundowych oknach faworyzuje dotychczasowy sposób separacji. Porównano fragment istniejącego zapisu z ponowną analizą samego wycinka. Przetwarzanie w izolacji miało limit 2 CPU i 5 GiB RAM. Bezpośredni Demucs potrzebował około 18–23 s, a Banquet około 70–92 s na taki wycinek, wliczając uruchomienie. Dla każdej wersji suma PCM zgadzała się z zapisanym miksem sześciu ścieżek. W starszych projektach ten miks różnił się od sumy czterech wejściowych ścieżek. Podstawą porównania jest wersja faktycznie odtwarzana w mikserze.

Liczba zdarzeń wykrytych przez analizator pianina różniła się pomiędzy modelami. Brak oryginalnych partii wzorcowych tych projektów uniemożliwia obliczenie poprawności nut lub SNR poszczególnych instrumentów. W szczególności cichsza ścieżka może oznaczać utratę instrumentu. Standard pozostaje domyślny.

## Kolejka i pliki

* Jedna kolejka robocza, limit czterech godzin i możliwość anulowania. Nowe zlecenia wersji ustępują pozostałym oczekującym zadaniom. Restart oznacza przerwaną próbę, którą można ponowić. Obecny miks pozostaje dostępny.
* Pole `refinement.versions` w bibliotece zawiera wybraną wersję, dostępne silniki, przygotowane zestawy i stan pracy. `POST /api/projects/{id}/versions` przyjmuje `code`, poprzedni wybór `previous` oraz `apply`. Bez zastosowania można przygotować wyłącznie cały zestaw danego silnika. `DELETE` anuluje oczekującą lub trwającą pracę.
* Pięć liter koduje wokal, bas, perkusję, gitarę i pianino. `s` oznacza standard, `d` bezpośredni Demucs, `b` Banquet, a `c` dostrojony model. Dwie ostatnie opcje dotyczą gitary i pianina. Przykładowo `ssssd` zmienia tylko pianino. Katalog wyniku zawiera zmienione partie i nowe „Pozostałe”. Zmiany amplitudy, które spowodowałyby przesterowanie, są ograniczane w obu kanałach jednocześnie, z zachowaniem całkowitej sumy PCM.
* Publikacja następuje po walidacji długości i formatu oraz atomowej zmianie nazwy katalogu. Ścieżki, ZIP i analizy pianina mają przypisaną konkretną wersję. Ponowne wybranie przygotowanego zestawu korzysta z istniejących plików. Wersje należą do projektu i są usuwane razem z nim.

## Wagi i uczenie

Wykorzystano [Banquet autorstwa Karna Watcharasupata i Alexandra Lercha](https://arxiv.org/abs/2406.18747) oraz [implementację referencyjną](https://github.com/kwatcharasupat/query-bandit/tree/79ed5bb75e5c3a40cd319d9d990cee913fc65c26) na [licencji MIT](banquet-LICENSE.txt). [Wagi z Zenodo](https://zenodo.org/records/13694558) mają licencję CC BY-NC-SA 4.0. Plik `vdbgp-pre-aug-bal.ckpt` umieszcza się w wolumenie modeli jako `song2me/banquet.ckpt` z prawem odczytu dla workera. Sprawdzany SHA-256 znajduje się w module `model_files`. Wagi i nagrania pozostają poza repozytorium. Silniki są wykrywane przy starcie workera.

Opcjonalne strojenie uczy 1536 parametrów reprezentujących dwa instrumenty przy zamrożonym modelu bazowym. Trening jest odrębnym narzędziem poza aplikacją. Wymaga własnych albo dopuszczonych do uczenia, zsynchronizowanych plików stereo PCM16 44,1 kHz o długości od 6 s do 10 minut. W katalogach `train`, `validation` i `test` umieść odrębne podkatalogi nagrań z `mix.wav`, `piano.wav` i `guitar.wav`. Rozdziel nagrania według wykonawcy i utworu. Uwzględnij także fragmenty z ciszą w wybranej partii. Nie używaj wyników separacji jako prawidłowych odpowiedzi.

W środowisku workera z lokalnymi wagami, a dla CUDA z odpowiednim wariantem PyTorch, polecenia mają postać

```bash
python -m song2me.instrument_model /dataset /results/instruments.pt --device cuda --epochs 10
PYTHONPATH=. python tests/measure_versions.py /dataset/test/recording --candidate /results/instruments.pt
```

Drugie polecenie porównuje izolację według SNR lub poziom przesłuchu na pustej partii i sprawdza sumę PCM. Powtórz je dla wszystkich utworów testowych. Przed aktywacją sprawdź wynik dla obu instrumentów, odsłuch przy wyrównanych poziomach, błędy ataków nut, czas i RAM. Dopiero po potwierdzeniu przewagi umieść w katalogu wag `instruments.pt` oraz `instruments.approved` zawierający sam SHA-256 zatwierdzonego pliku. Zastąpienie wag nie zmienia wcześniej przygotowanych ścieżek. Próba techniczna na sygnałach kontrolnych pozostaje poza produkcją.

### Kontrola techniczna z osobnymi partiami

W izolowanym środowisku CPU wykonano jedną epokę diagnostyczną na próbkach pojedynczych klawiszy Salamander (autor Alexander Holm, atrybucja w pliku licencyjnym sampli), syntetycznym sygnale harmonicznym z zanikiem i szumie. Rozdzielono próbki do uczenia, walidacji i testu. Na sześciu sekundach kontrolnych uzyskano następujące wartości SNR.

| Tryb | Klawisz | Sygnał imitujący strunę |
| --- | ---: | ---: |
| Standard | 0,00 dB | −1,27 dB |
| Demucs 6s z oryginału | 9,36 dB | 5,83 dB |
| Banquet | 0,00 dB¹ | 0,03 dB |
| Wagi diagnostyczne po jednej epoce | 0,12 dB | 0,38 dB |

¹ Automatyczny powrót do standardu z powodu zbyt cichego wzorca. Maksymalny RSS procesów potomnych wyniósł około 1215 MiB. Ten test potwierdza działanie kodu uczenia, pomiaru i odczytu wag. Nie pozwala przewidzieć jakości na rzeczywistych nagraniach gitarowych. Wagi diagnostyczne nie zostały dopuszczone do użytku.
