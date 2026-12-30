# Song2Me

Prywatne studio do ćwiczeń: wgrywasz utwór, a Demucs rozdziela go na wokal, bas, perkusję i pozostałe instrumenty. W przeglądarce możesz wyciszyć swoją partię, zapętlić fragment i pobrać WAV. Karaoke korzysta z tych samych ścieżek: wycisz wokal, aby śpiewać z podkładem, i przygotuj tekst w panelu Karaoke.

Interfejs pobiera kroje DM Sans i Space Grotesk bezpośrednio z serwera Song2Me. Pliki WOFF2 pochodzą z pakietów `@fontsource-variable/dm-sans` i `@fontsource-variable/space-grotesk` w wersji 5.3.1 (SIL OFL 1.1: [DM Sans](web/public/dm-sans-LICENSE.txt), [Space Grotesk](web/public/space-grotesk-LICENSE.txt)).

### Wybór modelu przy imporcie

Przed kliknięciem **Rozdziel ścieżki** możesz zaznaczyć **Alternatywna separacja wokalu (HTDemucs 6s)**. Warto ją wypróbować, gdy w wokalu słychać podkład. Wynik zależy od nagrania. Model szacuje też bas i perkusję, więc te partie mogą brzmieć inaczej. Oba warianty dają cztery ścieżki w mikserze. Gitara i pianino pozostają w „Pozostałych”. Możesz je później wydzielić osobno. Domyślnie działa dotychczasowy HTDemucs.

Możesz też wybrać **Porównaj modele wokalu**. Po przygotowaniu próbek kliknij **Odtwórz próbki** i przełączaj A oraz B bez przerywania pętli. Przycisk wyróżniony kolorem wskazuje model, którego użyje **Rozdziel ścieżki**. Domyślnie jest to A (HTDemucs). Fragment trwa do 12 sekund. Aplikacja szuka śpiewu w miksie, a HTDemucs sprawdza, jak długo słychać głos. Jeśli pierwsza próbka zawiera mało wokalu, analiza może potrwać dłużej, bo obejmie do trzech fragmentów. Przy zbyt słabym sygnale pomijamy wynik podobieństwa. Wartość bliska 1 oznacza podobny przebieg obu sygnałów. Jakość głosu oceń ze słuchu.

### Wersje instrumentów

Po **Wydziel gitarę i pianino** i wczytaniu sześciu ścieżek rozwiń w zakładce **Miks** panel **Wersje instrumentów**. Przygotuj **Dokładny · Demucs 6s z oryginału** albo **Pianino i gitara · Banquet**. Dotychczasowy miks działa w trakcie analizy. Przycisk **Anuluj analizę** zwalnia kolejkę także podczas pracy modelu.

Ustaw kursor, wybierz instrument, włącz **Odsłuchaj** i porównaj ten sam 12-sekundowy fragment. Domyślne wyrównanie głośności dotyczy tylko odsłuchu. Wybierz źródło dla każdej partii, naciśnij **Zastosuj wybór**, a po przygotowaniu miksu **Wczytaj wybrane ścieżki**. **Przywróć standard** pozwala wrócić do pierwszej wersji. Do czasu wczytania mikser i eksport korzystają z poprzednich ścieżek.

Po zmianie źródła wybierz **Nuty → Pianino → Generuj nuty na pianino**. Powstanie oddzielna analiza z oznaczeniem źródła. Wcześniejsze partytury i miksy offline pozostają dostępne. Szczegóły pomiarów i opcjonalnego strojenia są w [opisie wersji instrumentów](docs/instrument-versions.md).

Na telefonie przyciski odtwarzania i pętli pozostają widoczne podczas przewijania ścieżek w mikserze. Przy wysokości okna poniżej 520 px znajdziesz je pod mikserem.

W projekcie porównawczym **Otwórz tylko A** wczytuje 4 z 16 ścieżek. Opcja jest dostępna, gdy wszystkie ścieżki B i C są wyciszone i żadna z nich nie ma włączonego solo. Dla 10 minut stereo same bufory zajmą wtedy około 808 MiB zamiast 3,15 GiB. Przed nagrywaniem, ćwiczeniem z gitarą lub zmianą wariantu wybierz **Wczytaj grupy B i C**. Mikser zachowa ustawienia grupy A. **Zamknij projekt** pozwala zwolnić pamięć przed otwarciem kolejnego utworu.

Podczas przygotowywania miksu WAV lub paczki ZIP z setlistą możesz wybrać **Anuluj eksport**. Przy zmianie tempa lub tonacji przeglądarka może potrzebować czasu na zakończenie przetwarzania dźwięku. Po anulowaniu nie pobierze pliku.

### Synchronizacja karaoke

Edytor pokazuje po 50 słów. Lista **Zakres słów** przenosi do wybranej części, a **Zapisz tekst** zapisuje wszystkie strony. Odtwarzacz HTML i plik LRC w paczce setlisty korzystają z tej samej zapisanej wersji tekstu.

Przeglądarka zachowuje lokalne szkice tekstu, akordów i tabulatur. Po ponownym otwarciu projektu wejdź do właściwego edytora. Sprawdź datę i podgląd, potem wybierz **Przywróć szkic** lub **Odrzuć szkic**. Przywrócenie zmienia zawartość edytora. Dopiero przyciskiem zapisu wyślesz daną wersję do projektu.

W panelu **Nuty i tabulatura** wybierz ten sam instrument i fragment lub cały utwór. Jeśli pętla A–B nie miała nazwy, użyj **Wybierz zakres szkicu**. Przycisk odtworzy granice i wybierze instrument. Następnie możesz przywrócić tabulaturę.

Gdy nazwany fragment usunięto, wybierz zakres szkicu z dopiskiem **z fragmentu** i przywróć tabulaturę. Otworzysz lokalny zakres A–B z pierwotnymi granicami, instrumentem i siatką rytmiczną. Szkic pozostaje oddzielny od nienazwanej pętli i innych fragmentów o tych samych granicach.

W kilku kartach możesz mieć różne szkice tego samego utworu. Aplikacja nie łączy ich automatycznie. Kopie pozostają w tym profilu przeglądarki, poza kopią zapasową serwera. Jeśli widzisz ostrzeżenie o braku miejsca lub dostępu do pamięci, zapisz zmiany w projekcie przed zamknięciem karty. Wyczyszczenie danych witryny usuwa lokalne kopie.

Jeśli projekt usunięto, a w otwartej karcie zostały zmiany, których przeglądarka nie zdołała zapisać, wybierz **Pobierz szkice (JSON)** przed odświeżeniem lub zamknięciem strony. W pliku znajdziesz te zmiany wraz z czasami, instrumentami i zakresami. Możesz z niego ręcznie odtworzyć treść. Aplikacja nie importuje tego pliku. **Odrzuć szkice z tej karty** usuwa kopię po potwierdzeniu.

Kopie zapisane w przeglądarce w trakcie usuwania projektu możesz pobrać także po odświeżeniu. Otwórz **Projekty** i po wczytaniu biblioteki wybierz **Pobierz lokalne szkice (JSON)** przy identyfikatorze brakującego projektu. Plik zawiera wszystkie zachowane, poprawne wersje. Pobieranie pozostawia kopie na urządzeniu.

W **Karaoke** przycisk **Wczytaj propozycję** poprosi o potwierdzenie, jeśli zastąpisz aktywny szkic tekstu i jego lokalną kopię. Pustej propozycji nie można wczytać.

W panelu **Karaoke** wybierz **Dopasuj do wokalu**. Jeśli co najmniej trzy wejścia po pauzach wskazują zgodne przesunięcie, edytor zaproponuje przesunięcie całego tekstu do 1,5 s w obie strony. Osobno sprawdzi granice słów w zakresie 0,25 s. Przy ciągłym śpiewie i powtarzalnych frazach wskazanie właściwej granicy może wymagać ręcznej korekty.

Wybierz słowo z listy zmian i użyj **Odsłuchaj propozycję**. Możesz odrzucić propozycję albo wybrać **Zastosuj czasy słów**. Dopiero **Zapisz tekst** zapisze zmiany w projekcie.

### Brzmienie miksu

- W **Korektorze ścieżek** wybierz instrument i ustaw pięć pasm od 80 Hz do 12 kHz w zakresie ±12 dB. **Wyzeruj EQ** przywraca neutralne brzmienie wybranej ścieżki. Zmianę można cofnąć.
- **Limiter stereo** ogranicza szczyty próbek miksu do −1 dBFS. Oba kanały są ściszane razem. Przy mocnym podbiciu EQ warto najpierw obniżyć głośność miksu. Limiter wymaga obsługi AudioWorklet podczas odsłuchu.
- Domyślnie korektor jest płaski, a limiter wyłączony. Oba ustawienia działają podczas odtwarzania i eksportu miksu. Zachowasz je przyciskiem **Zapisz miks** lub w nazwanym wariancie. Pobieranie osobnych ścieżek omija efekty.

### Eksport miksu i ścieżek

- **Pobierz cały miks** i **Pobierz A–B** zapisują stereo WAV z ustawieniami miksera. Opcja **Eksportuj z tempem i tonacją odsłuchu** uwzględnia zmiany tempa i transpozycji.
- **Wyrównaj głośność pobieranego miksu WAV** jest domyślnie wyłączone. Po włączeniu poziom dąży do −18 dBFS RMS z ograniczeniem szczytów próbek do −1 dBFS i podbicia do 18 dB. Ciche fragmenty poniżej −50 dBFS RMS są pomijane przy pomiarze. To ustawienie nie zmienia odsłuchu.
- W **Pobierz osobne ścieżki** wybierz instrument albo **Wszystkie w ZIP**. Dostajesz pełne pliki po separacji, również dla wyciszonych instrumentów, w oryginalnym tempie i tonacji. Aby pobrać dodatkowo gitarę i pianino, po zakończeniu separacji kliknij najpierw **Wczytaj gitarę i pianino**.

### Śpiewnik na gitarę i pianino

1. W **Karaoke** przygotuj słowa z czasami, a w **Tonacja i akordy** rozpoznaj lub wprowadź akordy. Zapisz oba wyniki, żeby móc wrócić do nich później.
2. Otwórz **Śpiewnik**. Podczas gry turkus wskazuje obecny chwyt i śpiewane słowo, a żółty kolor zapowiada kolejny akord. „—” oznacza brak rozpoznanego akordu. Kliknięcie słowa lub akordu przenosi odtwarzanie do jego początku. Wybór miejsca poza pętlą wyłącza ją i zatrzymuje ewentualną drabinkę tempa. Możesz wyłączyć autoprzewijanie.
3. Dostosuj **Transpozycję odsłuchu** do głosu. Wybierz próg kapodastra, aby zmienić tylko pokazywane chwyty. Dla brzmiącego D z kapodastrem na II progu zagraj C. Diagram pokazuje struny od najgrubszej do najcieńszej, progi od kapodastra. Pianino zawsze pokazuje dźwięki odsłuchu.
4. **Pobierz PDF** zapisuje tekst i symbole akordów z bieżącymi ustawieniami. Plik powstaje w przeglądarce z osadzoną czcionką Lato (SIL OFL 1.1, `web/public/Lato-LICENSE.txt`).

### Tryb sceniczny

Otwórz gotowy utwór w studiu i wybierz **Tryb sceniczny**. Jeśli korzystasz z drabinki tempa, najpierw ją zakończ. Wejście na scenę wstrzymuje odsłuch i wyłącza pętlę A–B. **Pełny ekran** ukrywa interfejs przeglądarki, jeśli urządzenie na to pozwala. Rozmiar słów i akordów zmienisz przyciskami **A− / A+**. Turkus oznacza bieżący chwyt i słowo, żółty zapowiada kolejny chwyt. Kliknij słowo lub akord, aby przejść do niego.

W pauzie ustaw tempo i transpozycję w półtonach. Kapodaster zmienia wyświetlane chwyty. Przeglądarka zapamiętuje te trzy ustawienia osobno dla każdego projektu. Przy pierwszym wejściu scena przejmuje tempo i transpozycję miksera. Odliczanie to cztery uderzenia przed startem od początku utworu, zgodnie z BPM miksera (domyślnie 120) i wybranym tempem. Wznowienie w środku utworu jest natychmiastowe.

Włącz **Widok uproszczony**, aby schować ustawienia i powiększyć przyciski oraz akordy. Nad przyciskami odczytasz tytuł następnego utworu setlisty. Aby zmienić ustawienia, naciśnij **Widok uproszczony** ponownie.

Jeśli pedał działa jak klawiatura, wybierz poza polami formularza jeden z tych skrótów:

| Działanie | Klawisze |
|---|---|
| Graj / pauza | spacja lub klawisz multimedialny odtwarzania |
| Poprzedni utwór | Page Up, ←, ↑ lub poprzedni utwór na klawiaturze multimedialnej |
| Następny utwór | Page Down, →, ↓ lub następny utwór na klawiaturze multimedialnej |

Przytrzymanie klawisza zmienia utwór tylko raz. Sprawdź pedał przed występem: system może przechwycić przyciski multimedialne. **Automatycznie dalej** po zakończeniu utworu wczytuje i uruchamia następny, a po ostatnim zatrzymuje odtwarzanie. Przed występem zapisz zmiany miksu, tekstu i akordów. **Wyjdź** zatrzymuje odsłuch i wraca do studia.

### Asystent gitarzysty

W **Śpiewniku** wybierz **Gitara**, zatrzymaj utwór i kliknij **Włącz stroik**. Zdejmij kapodaster i szarpnij jedną pustą strunę. Tryb **Auto** wybiera najbliższą strunę w stroju E2–A2–D3–G3–B3–E4 (A4 = 440 Hz). Jeśli gitara jest mocno rozstrojona, wybierz strunę ręcznie. Wskazanie „Nastrojona” oznacza odchylenie do 5 centów. Stroik analizuje sygnał lokalnie, bez zapisu. Rozpoczęcie odsłuchu, otwarcie nagrywania albo ukrycie karty wyłącza mikrofon stroika.

Po dopasowaniu tonacji do głosu kliknij **Dobierz kapodaster**. Śpiewnik porówna progi 0–11, uwzględniając częstotliwość chwytów, puste struny, liczbę dociskanych strun i wysokość progu. Ustaw fizyczny kapodaster zgodnie z wyborem. **Łatwiejsze chwyty** pokazują otwarte lub skrócone warianty bez zmiany składników akordu. Graj tylko struny bez znaku ×. Możesz osobno zmienić próg i wrócić do pełnych diagramów.

### Logowanie i urządzenia

Wpisz dotychczasowe hasło Song2Me. Opcja **Zapamiętaj mnie na 90 dni** zapisuje sesję w danym profilu przeglądarki do 90 dni od zalogowania. Bez zaznaczenia tej opcji przeglądarka dostaje ciasteczko sesyjne ważne najwyżej 12 godzin. Po wygaśnięciu sesji zaloguj się w tej samej karcie, aby wrócić do otwartego projektu. Jeśli zapis się nie udał, ponów go po zalogowaniu.

W **Bezpieczeństwo** (ikona tarczy) sprawdzisz przeglądarkę, system, ostatnią aktywność i termin wygaśnięcia każdej sesji. Możesz wylogować wybrane urządzenie lub wszystkie naraz. Nazwy urządzeń są przybliżone. Przed wylogowaniem zapisz zmiany we wszystkich otwartych kartach. Unieważnienie sesji blokuje następne żądania do serwera. Aktywna karta sprawdza sesję również co 30 sekund i po powrocie do karty.

**Wyloguj** kończy sesję w bieżącym profilu. Lokalne dane i miksy zostają na urządzeniu. Link **Ćwiczenia offline** na ekranie logowania prowadzi do lokalnego odtwarzacza. Każdy z dostępem do tego profilu może odtwarzać zapisane tam miksy bez hasła.

### Ćwiczenia offline (PWA)

Otwórz Song2Me przez HTTPS. W menu przeglądarki wybierz instalację aplikacji lub dodanie do ekranu początkowego. W uruchomionej aplikacji otwórz projekt, ustaw miks, tempo, tonację i A–B. Kliknij **Zapisz do ćwiczeń offline** i poczekaj na potwierdzenie. Zapis zawsze uwzględnia tempo i tonację odsłuchu. Kolejny zapis zastąpi poprzedni miks tego projektu.

Wybierz **Offline** lub otwórz aplikację bez sieci. Możesz odtwarzać gotowy miks z tekstem, zwolnić go i powtarzać A–B. Edycja ścieżek i separacja wymagają połączenia. Kopie działają bez logowania w tym samym profilu przeglądarki. Usunięcie projektu z serwera nie usuwa ich z urządzeń. Użyj **Usuń z urządzenia** w odtwarzaczu. Wyczyszczenie danych witryny usuwa także nagrania i miksy offline.

### Studio wielościeżkowe

1. Ustaw tempo, tonację i poziomy podkładu w mikserze. W **Nagraj partię** zapisz podejście lub skorzystaj z wcześniejszych nagrań. Przy wybranych podejściach kliknij **Dodaj do miksu** (do czterech ścieżek).
2. Wybierz cały utwór lub A–B w polu **Zakres nagrania**. Studio dopasowuje nagrania do osi utworu, uwzględniając ich tempo, tonację i zapisaną korektę czasu. Aktywna ścieżka zastępuje odpowiednią partię oryginału w całym zakresie. Gitara pozostaje w podkładzie, jeśli nie została wydzielona. Odznacz **Dodaj podkład**, żeby usłyszeć wyłącznie własne partie.
3. Dla każdej ścieżki ustaw głośność, panoramę i efekty: barwę wysokich tonów, pogłos oraz kompresor. Kliknij **Odsłuchaj miks**. Przy dłuższych nagraniach przygotowanie odsłuchu może potrwać. Ścieżki, efekty, zakres, tempo i tonacja są zapamiętywane w tej przeglądarce. Po zmianie ustawień miksera możesz je przenieść do studia przyciskiem **Użyj bieżącego zakresu, tempa i tonacji miksera**. Poziomy podkładu i Master zawsze pochodzą z miksera. **Usuń z miksu** pozostawia nagranie na liście podejść.
4. Aby dograć kolejną partię, załóż słuchawki, wybierz wokal lub gitarę i kliknij **Dograj do miksu**. Usłyszysz dotychczasowe ścieżki, a nowe podejście zapisze tylko mikrofon. Po nagraniu zapisz je i dodaj do miksu.
5. **Pobierz wykonanie WAV** eksportuje miks stereo 44,1 kHz, 16 bitów w wybranym zakresie. Nagrania i efekty są przetwarzane lokalnie.

**Montaż.** Przy każdej partii wpisz **Początek (s)** i **Koniec (s)** na osi utworu, z dokładnością do trzech miejsc po przecinku. Zatwierdź przez Enter lub wyjście z pola. Esc przywraca ostatnią wartość, a **Cofnij cięcie** przywraca całą partię. Cięcie dotyczy odsłuchu, dogrywki i eksportu. Zachowujesz całe nagranie. Aktywna partia nadal zastępuje oryginał w całym wybranym zakresie miksu.

Jeśli po przesunięciu mikrofonu wycinek nie zawiera żadnych próbek, studio pomija tę partię. Jeśli zapis cięcia jest uszkodzony, odsłuch tej partii wymaga użycia **Przywróć całe nagranie**. Przed kolejnym eksportem ustaw ponownie granice.

Jeśli w innej karcie zapisano zmianę montażu, studio blokuje edycję i odtwarzanie starszej wersji, dogrywkę oraz pobieranie wykonania. Zamknij i ponownie otwórz **Nagraj partię**, żeby wczytać aktualny miks. Przy braku miejsca lub dostępu do pamięci możesz nadal odsłuchać i pobrać bieżące wykonanie, o ile studio nie wykryło konfliktu. Przed zamknięciem panelu wybierz **Ponów zapis montażu**. Dopóki widzisz ostrzeżenie o niezapisanym montażu, ostatnie zmiany są tylko w otwartym panelu.

**Porównanie.** Klikaj **Solo** przy kolejnych podejściach. Zależnie od ustawienia **Dodaj podkład** usłyszysz wybraną partię z muzyką lub sam mikrofon. Solo nie zmienia eksportu ani ustawień wyciszenia. **Wyrównaj głośność podejść** dobiera poziom z zachowanego fragmentu każdego nagrania (cel −18 dBFS RMS, szczyt do −1 dBFS, wzmocnienie do +18 dB). Efekty i suma ścieżek mogą podnieść poziom końcowy. Odznacz opcję, aby wrócić do ręcznych poziomów.

### Plan ćwiczeń na 15 minut

Zapisz fragment i wykonaj próbę w trenerze riffów. W **Ćwiczeniach** znajdziesz do trzech fragmentów, zaczynając od najtrudniejszego. Wykres pokazuje trafienia wysokości i rytmu dla tego samego fragmentu, instrumentu, tempa, transpozycji i liczby nut. Po zmianie nut bez zmiany ich liczby wcześniejsze wyniki mogą dotyczyć poprzedniej wersji. Próby z zerem w obu ocenach mogą oznaczać ciszę i nie wpływają na plan.

Otwarty plan odświeża się po zapisaniu lub usunięciu wyników w innej karcie tego samego profilu przeglądarki.

Jeśli słabszy wynik spadnie poniżej 70%, dostaniesz propozycję wolniejszego tempa, o ile mikser je oferuje. Po dwóch kolejnych porównywalnych próbach powyżej 90% w obu ocenach możesz przyspieszyć. **Ćwicz w pętli** otwiera tabulaturę, ustawia granice A–B i transpozycję ostatniej próby. Po czterech uderzeniach odliczania ruszy pętla z proponowanym tempem.

Po wczytaniu utworu możesz wybrać **Anuluj przygotowanie ćwiczenia**. Mikser pozostanie otwarty, a pętla nie wystartuje. Przeglądarka może jeszcze przez chwilę kończyć przygotowanie zmiany tempa.

### Nauczyciel gitary

W **Tonacja i akordy** sprawdź i zapisz akordy utworu. Wybierz **Nagraj partię → Gitara**, zagraj w słuchawkach i kliknij **Oceń grę**. Możesz też wybrać wcześniej zapisane podejście gitarowe. Analiza odbywa się w przeglądarce. Porównuje brzmienie, nie układ palców: uwzględnia transpozycję, tempo i korektę czasu nagrania. Jeśli używasz kapodastra, graj chwyty ze śpiewnika.

- **Akordy** — procent rozpoznanego czasu zgodny z zapisaną harmonią. Fragmenty bez oznaczeń są pomijane.
- **Zmiany** — odsetek rozpoznanych przejść między kolejnymi akordami w granicach ±150 ms. Kreska oznacza brak zmian do oceny.
- **Pokrycie** — część oznaczonego czasu, dla której udało się rozpoznać akord. Niskie pokrycie ogranicza wiarygodność wyniku. Najlepiej działają pełne chwyty bez śpiewu i dodatkowych instrumentów.

Zapisz podejście, żeby zachować wynik w historii i wybrać **Ćwicz w pętli** przy trudnym przejściu.

### Nagrywanie wokalu i gitary

W mikserze ustaw tempo, tonację i proporcje podkładu. Zakończ drabinkę tempa, załóż słuchawki i wybierz **Nagraj partię**. Wybierz wokal lub gitarę oraz cały utwór albo jeden przebieg A–B. Po kliknięciu **Rozpocznij nagrywanie** udziel przeglądarce dostępu do mikrofonu. Własny sygnał usłyszysz dopiero w odsłuchu. Jeśli gitara jest w podkładzie, najpierw wydziel ją osobno. W projekcie 16-ścieżkowym mikser nagrań zastępuje słyszalne „A · Pozostałe” jego składowymi z grupy C.

Przed pierwszym podejściem możesz wybrać **Opóźnienie mikrofonu → Zmierz opóźnienie**. Zdejmij słuchawki i przyłóż jedną słuchawkę do mikrofonu. Pozwól przeglądarce odtworzyć trzy sygnały w ciszy. Kiedy zobaczysz wynik w milisekundach, załóż słuchawki i rozpocznij nagrywanie. Pomiar dotyczy kolejnych podejść, dogrywek i ćwiczeń z mikrofonem w trenerze riffów w tej karcie. Próbka z pomiaru nie jest zapisywana. Po zmianie sprzętu lub odświeżeniu strony wykonaj pomiar ponownie. **Wróć do oszacowania** przywraca ustawienie przeglądarki.

Kliknij **Odsłuchaj podejście** i przełączaj **Moja partia** / **Partia oryginalna** bez zatrzymywania podkładu. Odsłuch używa tempa i tonacji z chwili nagrywania. Przy podejściu zobaczysz zastosowaną kompensację opóźnienia. Domyślnie aplikacja korzysta z danych przeglądarki. Jeśli partia brzmi za późno, wpisz ujemną korektę w milisekundach, a jeśli za wcześnie — dodatnią. Przesunięcie zachowuje długość nagrania i przycina dźwięk wychodzący poza jego granice.

**Zapisz podejście** tworzy lokalną kopię w pamięci tej przeglądarki (IndexedDB). Nagrania nie trafiają na serwer ani do kopii zapasowej projektów. **Pobierz nagranie WAV** zapisuje samą partię z korektą i ustawioną głośnością, bez podkładu.

Usunięcie projektu usuwa też jego podejścia i wyniki ćwiczeń w tym profilu przeglądarki. Jeśli połączenie się zerwie, aplikacja poczeka z usuwaniem nagrań, aż serwer potwierdzi brak projektu w bibliotece. Gdy przeglądarka zablokuje usunięcie nagrań, zamknij pozostałe karty Song2Me i wybierz **Ponów usuwanie nagrań**. Miksy offline pozostają na urządzeniu.

W pozostałych kartach zapis podejść do usuniętego projektu zostaje zablokowany. Pobierz niezapisane podejście przed zamknięciem panelu. Jeśli zmieniono głośność lub korektę czasu, wybierz **Pobierz surowy WAV**, żeby zachować całą partię. Po przywróceniu projektu z kopii odśwież stronę i otwórz go ponownie, żeby nagrywać nowe podejścia.

Po nagraniu wokalu wybierz **Oceń śpiew**. Wykres porównuje Twój głos z wyseparowanym wokalem (w projekcie 16-ścieżkowym z grupą A), uwzględniając tempo, transpozycję i korektę nagrania. Intonacja oznacza trafienia w granicach ±50 centów podczas wspólnego śpiewu, pokrycie — część melodii, w której wykryto Twój głos, a rytm — zgodność wejść po pauzach z tolerancją ±120 ms. Chórki lub gitara słyszalna w mikrofonie mogą zaburzyć pomiar. Najlepiej nagrać sam wokal w słuchawkach.

**Ćwicz w pętli** ustawia A–B, tempo i transpozycję zapisanego podejścia. Naciśnij **Odtwórz** albo nagraj kolejną próbę w zakresie A–B. Historia przechowuje lokalnie ostatni wynik każdego zapisanego podejścia. Usunięcie podejścia usuwa też jego wynik.

Opcjonalnie wybierz „Wydziel gitarę i pianino”. Demucs 6s przetworzy tylko ścieżkę „Pozostałe”. Po wczytaniu wyniku mikser zachowa wokal, bas i perkusję oraz pokaże gitarę, pianino i resztę pierwotnej ścieżki.

Suwak **Głośność miksu** pod ścieżkami reguluje cały podkład bez zmiany proporcji instrumentów. Ustawienie trafia do zapisanego miksu i jego wariantów. Starsze miksy otwierają się z wartością 100%. Eksport WAV uwzględnia głośność miksu i zachowuje oryginalną tonację i tempo. Opcja wyrównywania głośności setlisty dodatkowo dopasowuje poziom każdego utworu. Eksport mierzy i koduje dźwięk w blokach po 0,4 s; źródłowe ścieżki nadal są dekodowane w całości.

Zielony suwak **L–P** ustawia panoramę instrumentu. Kliknij wartość obok suwaka, aby wrócić na środek. Panorama jest zapisywana w miksie i wariantach, działa też przy eksporcie. Mierniki L i P pokazują szczyty od −60 do 0 dBFS. Jeśli zapala się czerwony wskaźnik, obniż głośność miksu.

**Cofnij** i **Ponów** obejmują ostatnie 50 zmian miksu, w tym ustawienia ścieżek i granice A–B. Jedno przeciągnięcie suwaka to jedna zmiana. Historia jest lokalna dla otwartego miksera i zeruje się przy zmianie projektu lub załadowaniu nowego zestawu ścieżek.

W panelu **Rytm i metronom** kliknij **Wykryj BPM**. Przeglądarka szuka stałego pulsu w pierwszych 90 sekundach perkusji (lub podkładu) w zakresie 60–190 BPM. Jeśli wolisz liczyć co drugie uderzenie albo dwa razy gęściej, użyj **½ BPM** lub **2× BPM**. Początek taktu pozostaje w tym samym miejscu. Przy zmiennym tempie lub synkopach popraw BPM ręcznie. Wybierz metrum 2/4, 3/4 albo 4/4 i użyj **Tu zaczyna się takt** na pierwszym uderzeniu. Siatka pokazuje takty, a na długich nagraniach grupy taktów. Metronom podąża za pętlą, tempem i drabinką. Kliknij **Zapisz miks**, żeby zachować rytm, metrum, siatkę, przyciąganie i metronom w projekcie. Nazwane warianty też pamiętają te ustawienia. Klik metronomu słychać tylko w odsłuchu.

**Wykryj zmiany tempa** analizuje cały utwór. Detektor szuka odcinków o utrzymującym się tempie. Krótkie przejścia, stopniowe przyspieszenie i słaba perkusja mogą wymagać ręcznej korekty. Złote linie oznaczają początek nowego tempa. Każda zmiana zaczyna nowy takt. Wpisz czas w sekundach i BPM w wierszu zmiany albo ustaw pozycję odtwarzania i kliknij **Dodaj zmianę w miejscu odtwarzania**. Edycję zatwierdzasz po opuszczeniu pola. Możesz usunąć znacznik lub cofnąć ostatnią zmianę. Udane **Wykryj BPM** zastępuje mapę stałym tempem. Ustawienia siatki nie zmieniają szybkości nagrania.

Włącz **Przyciągaj A–B do taktów**, aby przyciski A i B wybierały najbliższy początek taktu lub krawędź nagrania. Jeśli nowa granica skróciłaby pętlę poniżej 0,05 s, pozostanie poprzednia.

Po ustawieniu rytmu wybierz **Części utworu → Rozpoznaj części**. Przeglądarka porównuje poziomy instrumentów w kolejnych taktach przed wyciszeniem i regulacją głośności (w porównaniu modeli bierze grupę A). Podobne, głośne partie wokalne mogą być refrenami. To sugestie: podobna aranżacja różnych melodii, zmienne tempo i krótkie partie mogą zmylić analizę. Wybierz odcinek, popraw A i B oraz nazwę, a następnie kliknij **Zapisz fragment A–B**. Ponowna analiza nie zmienia zapisanych fragmentów.

Zaznacz **Eksportuj z tempem i tonacją odsłuchu**, aby przetworzyć cały miks lub A–B przed pobraniem WAV. Tempo jest stałe, pobierane w momencie kliknięcia. Metronom, odliczanie i przewodnik nutowy nie trafiają do pliku. Zmiana tempa lub tonacji wymaga AudioWorklet i dodatkowej pamięci na przetworzone stereo. Standardowy eksport i setlisty zachowują źródłowe tempo i tonację.

W mikserze **Drabinka tempa** przyspiesza pętlę A–B po pełnych powtórkach. **Nuty i tabulatura** analizują lokalnie pojedynczą linię gitary lub basu z fragmentu do 30 sekund. Możesz poprawić wynik, zapisać go przy nazwanym fragmencie i pobrać MIDI. W **Ćwiczeniach** utworzysz też osobny podkład MIDI z własnego BPM, metrum i akordów. Utwór z Suno możesz wyeksportować do WAV/MP3 i wgrać przez **Projekty**.

W panelu **Nuty i tabulatura** wybierz **Cały utwór**, aby przeanalizować gitarę lub bas w kolejnych odcinkach. Edytor wyświetla 40 nut na stronie. Zapis dotyczy wyłącznie bieżącego instrumentu i pozostawia osobne szkice A–B. Po błędzie wybierz **Ponów odczyt**. Edycja i analiza będą dostępne po udanym odczycie. Podczas ćwiczenia utworu zapisany riff z nutami zastępuje pełną tabulaturę w granicach swojego fragmentu. Pusty riff pozostawia nuty z pełnej tabulatury.

## Pianino 2.0

Otwórz **Nuty → Pianino** po wydzieleniu osobnej ścieżki pianina. Dla projektu czterościeżkowego najpierw użyj dodatkowej separacji w mikserze. Nuty pochodzą ze ścieżki pianina. Perkusja pomaga określić tempo. Przed ćwiczeniem sprawdź pierwszą mocną część taktu, metrum i tonację. Znak zapytania przy tonacji oznacza niepewną propozycję.

- **Dokładna · VPS** analizuje cały utwór lub A–B w kolejce. Możesz zamknąć projekt. Po powrocie otwarcie panelu przygotuje trzy zapisy z zapisanego wyniku. Model CRNN i wagi są instalowane wraz z obrazem workera. Pierwszeństwo w kolejce ma separacja. Przerwane zadanie można ponowić.
- **Szybka · przeglądarka** korzysta z Basic Pitch. Pozostaw panel otwarty do końca analizy. Przeglądarka wysyła do projektu wynik rozpoznania i nuty.
- **Wierna** zachowuje dynamikę, czasy wykrytych uderzeń i informacje o pedale, jeśli model je rozpoznał. W partyturze rytm jest zaokrąglony. **Uproszczona** ma dwa poziomy. Średniozaawansowany dopuszcza do pięciu klawiszy i oktawy na rękę, łatwy do dwóch klawiszy i dziesięciu półtonów. Limity dotyczą automatycznego opracowania. Po ręcznej edycji sprawdź chwyt. Filtr pod partyturą pokazuje miejsca zmienione podczas generowania.
- Wybierz **Odtwórz nuty** albo **Nagranie pianina**, aby porównać ten sam fragment. Wybór ręki dotyczy nut, ich odsłuchu i eksportu. Nagranie zawiera obie ręce. Pętla odtwarza wybrany zakres. Metronom i odliczanie działają również przy zwolnionym odtwarzaniu.
- **Ćwicz** otwiera wybrany zapis na dwie ręce. Domyślnie odtwarza takty 1–4 przy 75% tempa. Ustaw własny zakres lub **Całość**. Song2Me pamięta zakres i tempo na tym urządzeniu osobno dla każdej analizy i wersji trudności. Zmiany w ćwiczeniu nie zapisują się w partyturze.
- Wybierz **Pokaz → lewa** i **Zacznij**. Po odliczaniu usłyszysz obie ręce, a w kolejnych powtórzeniach lewą. Zagraj prawą, śledząc podświetlone klawisze. Kliknij takt, aby do niego przejść. Możesz zmienić słyszaną rękę w trakcie grania.
- W menu **Pobierz** znajdziesz cztery przebiegi MP3 (obie ręce, dwukrotnie lewa, obie), osobne odsłuchy, PDF, MIDI, MusicXML i odtwarzacz HTML. ZIP zawiera wszystkie pliki. Otwórz pobrany HTML lokalnie, by ćwiczyć bez połączenia i logowania. Zawiera wybrane nuty i próbki fortepianu. MP3 powstaje w przeglądarce przy użyciu [LAME](https://lame.sourceforge.io/) przez [@breezystack/lamejs](https://github.com/shijinyu/lamejs) 1.2.7 (LGPL-3.0). Eksportuj prywatne pliki na własnym urządzeniu.
- Kliknięcie nuty otwiera korektę. W **Piano Roll** przeciągnij nutę lub jej prawy brzeg. Włącz **Rysuj nuty** i dotknij siatki, aby dodać dźwięk. **Zapisz partyturę** tworzy wersję. Historia pozwala otworzyć wcześniejszy zapis i przywrócić go jako nową wersję. Zapisz poprawki przed wyjściem z panelu. Nowa analiza A–B ma osobny wynik. Wstawienie go do pełnej partytury zmienia uderzenia rozpoczynające się w A–B i wymaga zapisu.
- Panel otwiera średniozaawansowane opracowanie z najnowszej pełnej analizy. W wyborze analizy można wrócić do wcześniejszego wyniku, także do archiwum sprzed wersji 2.0. Pliki PDF, MusicXML i MIDI obejmują otwarty zapis.

Kod modelu [Piano Transcription Inference](https://github.com/qiuqiangkong/piano_transcription_inference) i [wagi Qiuqianga Konga i współautorów](https://doi.org/10.5281/zenodo.4034264) działają na CPU. Informacje o pochodzeniu wag i próbek Salamander Grand Piano znajdują się w [licencjach pianina](web/public/piano/LICENSE.txt). Testy wykorzystują syntetyczne zdarzenia. Pliki użytkowników i wyniki ich analizy pozostają poza repozytorium.

## VPS

- Adres: `https://song2me.birek.online`. Reguła dla istniejącego Caddy jest w `deploy/Caddyfile`; API ma alias `song2me-api` w istniejącej sieci `proxy`.
- Dostęp właściciela wymaga tylko hasła z `/opt/song2me/.secrets/access`. Plik musi być czytelny dla UID `10001` w kontenerze. Nie umieszczaj go w Git ani w obrazie. Po zmianie pliku odtwórz kontener API poleceniem `docker compose up -d --force-recreate --no-deps --no-build --pull never api`. Przy uruchomieniu zmiana hasła unieważni sesje. Limit to 10 błędnych prób w ciągu minuty dla całego studia.
- Sesje są osobno w `/data/sessions.sqlite3`. Baza zawiera skróty tokenów, weryfikator hasła oraz informacje o przeglądarkach. Kopie projektów nie zawierają tej bazy. Przy odtwarzaniu na nowym wolumenie zaloguj się ponownie. Nigdy nie przywracaj dawnej bazy sesji.
- Opcjonalne rozpoznawanie wymaga pliku `.secrets/acr/config.json`, czytelnego dla UID `10001`, z polami `host`, `access_key` i `access_secret` z ACRCloud. Po kliknięciu „Rozpoznaj utwór” aplikacja wysyła maksymalnie trzy fragmenty po 10 sekund z pierwszego strumienia audio, bez tagów i rozdziałów oryginału. Każdy fragment może zużywać limit usługi. Jeśli wyniki różnią się tytułem lub wykonawcą, wybierz właściwe wykonanie przed zapisem. Krótkie nagrania wymagają mniej prób. Bez konfiguracji odczyt tagów, edycja i separacja pozostają dostępne. Nie umieszczaj kluczy w Git.
- Opcjonalne uzupełnianie danych z ACRCloud Metadata API wymaga tokenu Bearer zapisanego jako sam tekst w `.secrets/acr/metadata-token`, czytelnego dla UID `10001`. To oddzielne API, którego dostępność, limity, koszty oraz warunki korzystania z okładek należy sprawdzić w konsoli ACRCloud. Żądanie zawiera identyfikator utworu, a okładka jest wyświetlana z zewnętrznego serwisu; awaria metadanych nie blokuje rozpoznawania.
- W widoku oryginału przycisk „Uzupełnij z linku Spotify” wysyła do Metadata API wyłącznie link do utworu, nie plik audio. Wynik należy sprawdzić i osobno zapisać w projekcie.
- Opcjonalna rezerwowa okładka Spotify wymaga pliku `.secrets/acr/spotify.json` z polami `client_id` i `client_secret`. Spotify używane jest tylko, gdy ACRCloud nie zwróciło okładki, a wynik rozpoznania zawiera identyfikator Spotify.
- `docker compose up -d --build` uruchamia API i jeden proces roboczy. Pierwsze zadanie może trwać dłużej ze względu na pobranie wag modelu do wolumenu `models`.
- `SONG2ME_EXTENDED_HARMONY=1` w środowisku Compose udostępnia rozszerzone rozpoznawanie akordów. Najpierw zaktualizuj obraz workera, gdy kolejka jest pusta. LV Chordia korzysta z tej samej kolejki i analizuje ścieżki lokalnie, bez wysyłania nagrania. Po analizie trzeba wczytać propozycję do edytora i jawnie ją zapisać.
- Limit importu: 100 MiB i 10 minut; jedno zadanie na raz. Czas i obecność ścieżki audio sprawdzamy przy imporcie, liczbę próbek dodatkowo podczas dekodowania. Każdy etap separacji 4s → 6s ma limit 60 minut. Biblioteka ma 5 miejsc (starsze projekty porównawcze zajmują dwa). Przy imporcie i zlecaniu separacji, również po błędzie, serwer sprawdza rezerwę na wszystkie oczekujące i aktywne prace. Liczy 1 GiB na import lub zwykłą separację, 2 GiB na porównanie i 512 MiB na dodatkowy podział. Przy braku miejsca zwraca HTTP 507 i zachowuje dotychczasowe dane.
- `docker compose logs -f api worker` pokazuje stan usług. Wolumen `projects` zawiera audio i bazę SQLite.

### Kopie projektów na VPS

`deploy/song2me-backup.timer` uruchamia usługę codziennie o 05:30 czasu serwera. Skrypt tworzy kopię SQLite z WAL i katalogami projektów, odrzuca zmiany bazy podczas kopiowania i aktywne zadania. Weryfikacja wymaga oryginału także po nieudanej separacji. Sprawdza format PCM stereo 16 bitów przy 44,1 kHz, zgodną liczbę ramek ścieżek w projekcie oraz odczyt ostatniej ramki. Dla ukończonego porównania wokali sprawdza również oba pliki WAV i `audition.json`. Systemd ponawia nieudaną próbę do trzech razy co 20 minut.

Zostaw 8 GiB rezerwy na każdym używanym systemie plików. Katalog roboczy i repozytorium wymagają dodatkowo miejsca na jedną kopię danych każdy, czyli na dwie kopie, gdy dzielą partycję. Próbne odtworzenie z S3 wymaga miejsca na jedną kopię. Skrypt uwzględnia przydzielone bloki, katalogi, 4 KiB narzutu na wpis i 256 MiB marginesu dla Restic. To szacunek: rozmiary bloków, metadane, pliki tymczasowe i równoległe zapisy mogą zwiększyć zużycie. Po odtworzeniu skrypt ponownie sprawdza rezerwę przed potwierdzeniem kopii.

Obie usługi sprzątają pod blokadą własny katalog `work` w `/var/lib/song2me-backup` lub `/var/lib/song2me-s3` przy starcie i po zakończeniu, także przez `ExecStopPost`. Przed kopią lokalną `ExecStartPre` próbuje usunąć pozostałości przerwanego odtworzenia S3. Pomija brakujący lub zajęty katalog. Błąd tego kroku trafia do dziennika, a usługa lokalna kontynuuje własną kontrolę miejsca i wykonuje kopię, jeśli ma wystarczający zapas. Nie przechowuj w `work` innych plików. Plik `.env` jest opcjonalny i pozostaje niedostępny dla obu usług.

**Jednorazowo po aktualizacji:** gdy obie usługi są nieaktywne i nie trwa ręczne odtwarzanie, sprawdź stare katalogi `tmp*` w obu katalogach stanu. Usuń wyłącznie rozpoznane pozostałości przerwanych prób. Skrypty pozostawiają te katalogi do ręcznej oceny. Zachowaj `verified.json`, `last-restore` i wszystkie pliki o nieznanym pochodzeniu.

Po poprawnym zakończeniu każda z dwóch usług kopii zeruje własny licznik uruchomień przez `ExecStartPost`. Udane kopie przy kolejnych wdrożeniach nie zużywają limitu ponowień. Przy kolejnych błędach obowiązują nadal 4 próby w 3 godziny lokalnie i 3 próby w 6 godzin dla S3.

Po sprawdzeniu podstawowej rezerwy, przed obliczeniem miejsca na kolejną kopię, skrypt usuwa migawki oznaczone wyłącznie `song2me-pending`, jeśli pozostały po przerwaniu próby i repozytorium przeszło `restic check`. Przed zapisem do Restic oblicza SHA-256 każdego przygotowanego pliku. Nowa migawka ma tag `song2me-pending`. Po odtworzeniu z `--verify` skrypt porównuje listę plików i sumy, ponownie sprawdza SQLite oraz WAV i uruchamia `restic check`. Dopiero wtedy nadaje oba tagi: `song2me` i `song2me-verified`. Błąd weryfikacji pozostawia dotychczasowe potwierdzenie bez zmian.

Rotacja lokalna obejmuje wyłącznie migawki z oboma tagami (`restic snapshots --tag song2me,song2me-verified`). Zachowuje ostatnie 3 kopie, 7 dziennych i 4 tygodniowe. Historyczne migawki z samym `song2me` tworzą zamkniętą grupę poza automatyczną rotacją. Starsze wersje nadawały ten tag także przed weryfikacją. Przed decyzją o usunięciu którejkolwiek starej kopii oceń ją osobno na podstawie dziennika i próbnego odtworzenia.

Repozytorium i hasło są lokalne. Przechowuj też niezależną kopię repozytorium i osobno hasło poza serwerem. Kopia nie zawiera `.env`, `.secrets`, modeli ani danych przeglądarki.

Na nowym serwerze z Restic 0.16.4 i Pythonem 3.12 utwórz jako root prywatne katalogi `/etc/song2me` i `/opt/backups/song2me-restic` (0700), zapisz losowe hasło w `/etc/song2me/restic-password` (0600). Dla nowego repozytorium wykonaj `restic -r /opt/backups/song2me-restic -p /etc/song2me/restic-password init`. Z `/opt/song2me`:

```sh
install -m 644 deploy/song2me-backup.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl start song2me-backup.service
journalctl -u song2me-backup.service -n 10
systemctl enable --now song2me-backup.timer
```

Odtwarzanie: jako root ustaw `export RESTIC_REPOSITORY=/opt/backups/song2me-restic RESTIC_PASSWORD_FILE=/etc/song2me/restic-password`. Wybierz sprawdzony identyfikator z dziennika i `restic snapshots --tag song2me`. Użyj `restic restore ID --verify --target /ścieżka/do/pustego/katalogu`. Sprawdź `python3 -c 'from deploy.backup import verify, Path; print(verify(Path("/ścieżka/do/pustego/katalogu")))'`. Dopiero po kontroli zatrzymaj timer, usługę kopii i oba kontenery, zachowaj dotychczasowe dane, przenieś zawartość odtworzonego katalogu do pustego wolumenu `song2me_projects`, ustaw właściciela 10001:10001 rekurencyjnie. Uruchom `docker compose up -d --no-build --wait`, sprawdź projekty i włącz ponownie timer.

### Oddzielna kopia w Contabo S3

Po sukcesie lokalnej kopii systemd uruchamia `song2me-s3.service`. Skrypt kopiuje do prywatnego bucketu `song2me` wyłącznie migawkę potwierdzoną przez `/var/lib/song2me-backup/verified.json` w ciągu ostatniej doby. Restic 0.16.4 zmienia ID przy zmianie tagu. Pole `id` wskazuje lokalną migawkę po weryfikacji, a `original` zawiera jej pierwotne ID, które zachowuje także kopia w S3. Dla starszych potwierdzeń bez `original` skrypt używa `id` do obu celów.

Skrypt wymaga dokładnie jednej pasującej migawki w S3 i uruchamia `restic check`. Przy pierwszej kopii, a potem po upływie siedmiu dni, odtwarza dane na próbę i sprawdza SHA-256, SQLite oraz WAV. W razie błędu usługa ponawia próbę po 30 minutach, maksymalnie dwukrotnie. Błąd S3 nie usuwa lokalnej kopii. S3 zachowuje wszystkie migawki. Kontroluj zajętość bucketu, zwłaszcza po dodaniu dużych projektów.

Usługa pobiera profil `contabo` z `/root/.aws/credentials` przez systemd LoadCredential. Wspólny klucz ma dostęp także do innych bucketów. Aplikacja i worker nie dostają tego pliku. Oddzielne hasło Restic dla S3 jest w `/etc/song2me/restic-s3-password` (0600). Zachowaj je poza VPS w menedżerze haseł. Utrata hasła uniemożliwi odczyt danych z S3.

Na serwerze z istniejącym repozytorium przywróć oba hasła i profil Contabo. Tylko przy pierwszej konfiguracji pustego bucketu wygeneruj nowe losowe hasło dla S3 i wykonaj `python3 -B -m deploy.backup_s3 --init`. Zainstaluj obie jednostki poleceniem `install -m 644 deploy/song2me-{backup,s3}.service /etc/systemd/system/` oraz dodaj powiązanie przez `install -D -m 644 deploy/song2me-backup-s3.conf /etc/systemd/system/song2me-backup.service.d/s3.conf`. Wykonaj `systemctl daemon-reload`. Kontrolę nowej kopii rozpocznij poleceniem `systemctl start song2me-backup.service`. Sprawdź osobno `journalctl -u song2me-s3.service -n 20`. Ręczne powtórzenie z pełną kontrolą umożliwia `python3 -B -m deploy.backup_s3 --restore` uruchomione jako root z katalogu projektu po zakończeniu usług.

W razie utraty VPS można odtworzyć samą kopię S3 bez lokalnego repozytorium. Na czystym serwerze ze skonfigurowanym profilem Contabo, klientem Restic i odzyskanym hasłem użyj poniższych poleceń. Wybierz pełny identyfikator migawki S3 z dziennika po udanej próbie odtworzenia. Po kontroli postępuj jak przy lokalnym odtworzeniu, zachowując istniejące wolumeny do czasu weryfikacji.

```bash
export AWS_PROFILE=contabo AWS_DEFAULT_REGION=eu2
export RESTIC_REPOSITORY=s3:https://eu2.contabostorage.com/song2me/song2me-restic
export RESTIC_PASSWORD_FILE=/etc/song2me/restic-s3-password
restic -o s3.region=eu2 -o s3.bucket-lookup=path snapshots --tag song2me
target=$(mktemp -d)
restic -o s3.region=eu2 -o s3.bucket-lookup=path restore "${SNAPSHOT_ID:?}" --verify --target "$target"
python3 -B -c 'from deploy.backup import verify, Path; import sys; print(verify(Path(sys.argv[1])))' "$target"
```

## Wersje i stan usług

[Monitor hosta](docs/monitoring.md) co pięć minut sprawdza kontenery, kolejkę, wolne miejsce i stan kopii lokalnej oraz S3. Ostatnie wyniki odczytasz przez `journalctl -u song2me-monitor.service -n 20 --no-pager`. Alarmy trafiają do dziennika systemowego.

Lokalny plik `.env` w katalogu Compose może przechowywać aktywny tag `SONG2ME_VERSION` i flagę `SONG2ME_EXTENDED_HARMONY`. Uaktualnij tag po sprawdzeniu wdrożenia, żeby kolejne polecenia Compose wskazywały działającą wersję.

Przed wydaniem sprawdź `git status -sb`, stan kolejki i aktualność kopii. W czystym katalogu ustaw `export SONG2ME_VERSION=$(git rev-parse --short=12 HEAD)` przed budowaniem i uruchamianiem Compose. Zachowaj tag oraz ustawienia wdrożenia (w tym `SONG2ME_EXTENDED_HARMONY`) dla kolejnych poleceń. Domyślne `latest` służy do pracy lokalnej.

Przed wycofaniem wydania sprawdź zgodność bazy serwera, IndexedDB i ustawień studia w przeglądarce. Interfejs sprzed wprowadzenia montażu może odtworzyć lub wyeksportować całą partię mimo zapisanego cięcia. Użyj sprawdzonego obrazu awaryjnego z obsługą cięć. Jeśli ID obrazu workera pozostaje to samo, po ustawieniu właściwego tagu wymień samo API: `docker compose up -d --no-build --pull never --no-deps --wait api`. Na urządzeniach muzyków odśwież starsze karty przed edycją i pobieraniem miksów.

`docker compose ps` pokazuje stan kontroli. Prywatne `GET /api/health` zwraca wersję API. Kontener sprawdza bazy projektów i sesji osobnym tymczasowym tokenem dostępnym tylko wewnątrz API. Monitoring nadal korzysta ze stanu zdrowia Compose. Worker w spoczynku co 30 sekund odnawia sygnał aktywności w pliku blokady. Kontrola wymaga zajętej blokady i sygnału ważnego przez 90 sekund. Na czas obliczeń worker wydłuża ten okres o limit zadania.

Jeżeli sygnał pozostaje nieważny przez kolejne 120 sekund, wewnętrzny wątek diagnostyczny zapisuje stos wywołań i kończy proces. Docker uruchamia kontener ponownie zgodnie z polityką `unless-stopped`. Po restarcie worker sprawdza przerwane zadania i obsługuje kolejkę. Przerwaną separację oznaczoną jako nieudaną można ponowić z zachowanego oryginału. Przy powtarzających się restartach sprawdź `docker compose logs --tail 100 worker` oraz wolne miejsce. Zatrzymanie całego kontenera przez `docker pause` wstrzymuje również wątek diagnostyczny.

## Weryfikacja

[Raport z 20 grudnia 2026](docs/jakosc-2026-12-20.md) zawiera porównanie modeli na nagraniach OnAir, test importu i eksportu WAV, pomiary API, wyniki kontroli kopii oraz instrukcję powtórzenia pomiarów.

Wymagane: Node 22, Python 3.12, FFmpeg z ffprobe, Restic, pakiety z `requirements.txt`, `httpx`, `playwright` i Chromium (`python3 -m playwright install chromium`). Testy obliczeń wymagają też CPU PyTorch i NumPy. Wersje i kompletne polecenia znajdują się w `.github/workflows/checks.yml`.

```sh
npm --prefix web ci
npm --prefix web run build
python3 -m http.server 5173 --bind 127.0.0.1 --directory web/dist
```

W drugim terminalu:

```sh
python3 -m unittest discover -s tests
docker compose config --quiet
```

Test przeglądarkowy `tests/test_frontend.py` wymaga Pythona z Playwright i zainstalowanego Chromium; przechwytuje API i używa wyłącznie syntetycznych próbek audio.

### Nuty na pianino

1. Otwórz utwór i wybierz **Nuty → Pianino**. Jeżeli w mikserze są cztery ścieżki, przejdź do **Miks → Wydziel gitarę i pianino**, a po separacji wczytaj szczegółowe ścieżki. Projekty z samym wokalem i podkładem wymagają ponownego importu i separacji na cztery ścieżki.
2. Wybierz cały utwór albo zakres A–B i kliknij **Generuj nuty na pianino**. Basic Pitch działa lokalnie w przeglądarce. Źródłem wysokości dźwięków jest wyłącznie pianino. Przy porównaniu modeli aplikacja wybiera dostępne pianino B, następnie C. Perkusja pomaga ustalić tempo. Gdy detekcja zawiedzie, punktem wyjścia jest 120 BPM. Domyślne metrum to 4/4.
3. Porównaj **Odtwórz nuty** z **Nagranie pianina**. Wybór ręki dotyczy syntezy, zapisu nutowego i eksportu. Nagranie zawiera obie ręce, a jego zwalnianie zmienia również wysokość dźwięku. Włącz pętlę i wybierz zakres A–B do ćwiczenia fragmentu.
4. Kliknij nutę lub otwórz **Korekta rytmu i nut**. Sprawdź podział rąk, tempo, pierwszy takt i metrum. Zmiany pól liczbowych zatwierdza opuszczenie pola. Siatka dotyczy pięciolinii i MusicXML. MIDI zachowuje czasy wykonania.
5. Kliknij **Zapisz partyturę** przed zmianą projektu lub narzędzia. Projekt przechowuje jedną partyturę. Zapis fragmentu zastępuje cały poprzedni zapis po potwierdzeniu. Pobierz PDF A4, MusicXML lub MIDI. Skład nut korzysta z Verovio 6.5.0 (LGPL-3.0, zobacz web/public/verovio-LICENSE.txt).
