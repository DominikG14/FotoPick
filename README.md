# FotoPick

Biblioteka zdjęć w Django.

## Uruchomienie

Najprościej: kliknij dwukrotnie **FotoPick.bat**. Serwer uruchomi się w tle (bez okna terminala), a aplikacja otworzy się w przeglądarce. Ponowne kliknięcie tylko otwiera przeglądarkę. Aby wyłączyć serwer, kliknij **Zatrzymaj FotoPick.bat**. Komunikaty serwera trafiają do pliku `fotopick.log`.

Ręcznie:

```powershell
.\.venv\Scripts\Activate.ps1
python manage.py migrate
python manage.py runserver
```

Aplikacja: http://127.0.0.1:8000/ · panel admina: http://127.0.0.1:8000/admin/ (`python manage.py createsuperuser`).

Testy: `python manage.py test photos`

## Funkcje

- **Dodawanie** pojedynczych zdjęć i całych archiwów ZIP (zdjęcia wyodrębniane automatycznie, z zachowaniem polskich znaków w nazwach). Przeciągnij i upuść.
- **Nawigacja** – menu po lewej: Zdjęcia, Albumy, Do wywołania, Osoby.
- **Nowe zdjęcia** – każde dodane zdjęcie jest „nowe”, dopóki go nie odznaczysz: pojedynczo (✓ na kafelku / na stronie zdjęcia), zaznaczone, albo wszystkie naraz. Nowe zdjęcia są podświetlone; obejrzenie zdjęcia od razu zdejmuje oznaczenie. Gdy są nowe zdjęcia lub duplikaty, w galerii u góry pojawiają się ikonki „Nowe” / „Duplikaty”.
- **Duplikaty** – zdjęcia o tej samej nazwie trafiają do sekcji „Duplikaty”, gdzie dla każdego wybierasz *Zachowaj* / *Usuń*. Aplikacja podpowiada, które pliki są identyczne, i umie automatycznie usunąć identyczne kopie.
- **Data zdjęcia** – odczytywana z EXIF, a gdy brak – z nazwy pliku (`IMG_20230512_…`, `IMG-20230512-WA0001`, `2023-05-12`, `12.05.2023`…). Można ją edytować ręcznie (pojedynczo lub masowo).
- **Osoby** – tagi osób; dodawane masowo do zaznaczonych zdjęć.
- **Galeria** – same kwadraty miniatur; kliknięcie otwiera podgląd pełnoekranowy (strzałki ← →), w którym po prawej widać i od razu edytujesz osoby na zdjęciu. „Więcej informacji” otwiera stronę ze szczegółami (data, osoby, albumy, do wywołania — wszystko zapisuje się od razu).
- **Filtry** – w galerii po prawej: „+ Dodaj filtr” otwiera okno wyboru: Osoby, Bez osób, Zakres dat, Dzień/miesiąc/rok (kilka lat, miesięcy i dni naraz), Albumy (razem z folderami w środku); w „Zaawansowane”: Rozmiar pliku (MB), Wymiary (min. szerokość/wysokość, orientacja).
- **Albumy** – działają jak zagnieżdżane foldery (np. 2026 → Święta → U babci), z okładką wybraną spośród zdjęć (★ Okładka). Kilka albumów naraz zaznaczasz kółkiem w rogu kafelka (Shift+klik – zakres, „Zaznacz wszystkie” na liście albumów); pasek na dole pozwala je przenieść, dodać do wywołania, pobrać jednym ZIP-em lub usunąć. W menu „⋯” albumu: Edytuj, Przenieś, Pobierz album (ZIP z nazwą albumu, razem z folderami w środku), Dodaj do wywołania (cały album do istniejącej lub nowej listy) i Usuń. Przełącznik „Ten folder / Cały album” pokazuje zdjęcia tylko z danego folderu albo z całego albumu razem z folderami. Przeglądanie zdjęć (podgląd i szczegóły) obejmuje tylko zdjęcia z bieżącego widoku. „+ Dodaj zdjęcia” otwiera okno z galerią i filtrami. Miejsce albumu wybiera się w oknie przeglądania folderów; „Przenieś” w menu „⋯” albumu (na kafelku lub na stronie albumu) przenosi cały album razem z folderami w środku do innego folderu, na poziom główny albo do nowego folderu. Przy usuwaniu albumu z folderami w środku można usunąć je razem z nim albo tylko ten album – wtedy foldery przechodzą poziom wyżej (zdjęcia zawsze zostają w bibliotece).
- **Do wywołania** – zestawy zdjęć do druku ze statusem; listy widoczne jako kafelki z podglądem zdjęć i statusem. Na stronie listy „+ Dodaj zdjęcia” wybiera pojedyncze zdjęcia z galerii, a „Dodaj album” – cały album w oknie folderów; w menu „⋯”: Edytuj, Drukuj (widok do druku z przeglądarki), Pobierz zdjęcia (ZIP, pliki numerowane `001_2023-05-12_nazwa.jpg`) i Usuń.

Zaznaczanie w siatce: najedź na zdjęcie i kliknij kółko w rogu (potem kliknięcie w zdjęcie też zaznacza), Shift+klik – zakres, Ctrl+A – wszystkie, Esc – odznacz. Pasek akcji masowych pojawia się na dole ekranu. „Osoby”, „Albumy” i „Do wywołania” otwierają okno, w którym widać, co już mają zaznaczone zdjęcia (✓ – wszystkie, – – część); klik zmienia stan (dodaj / usuń), można też utworzyć nowe. Wybrane zmiany i datę zapisuje jeden przycisk „Zapisz” na pasku, a liczba przy przyciskach pokazuje, ile zmian czeka. Pasek zaznaczonych albumów działa tak samo: „Przenieś” i „Do wywołania” czekają na „Zapisz”. „Przenieś” przenosi zaznaczone do innego albumu: w albumie – z tego albumu (w widoku „Cały album” także z folderów w środku), w galerii – ze wszystkich albumów, w których były.

Pliki zdjęć zapisywane są w katalogu `media/`, baza w `db.sqlite3`.
