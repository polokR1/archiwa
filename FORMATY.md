# Formaty w Archiwach PoloqP 1.4.0

## Wybór formatu

| Format | Zapis | Odczyt | Zastosowanie i ograniczenia |
| --- | --- | --- | --- |
| ZIP, ZIP64 | tak | tak | Oba zapisują plik `.zip`. Zwykły ZIP automatycznie przechodzi na ZIP64 dla dużych danych. Wybór ZIP64 wymusza ten wariant. Opcjonalne hasło AES-256. |
| 7z | tak | tak | Pliki i foldery. Zapis bez hasła. |
| TAR, TAR.GZ, TAR.BZ2, TAR.XZ, TAR.ZST, TAR.LZ4 | tak | tak | Wiele plików i foldery. Do odczytu można też użyć nazw z końcówką `.tgz`, `.tbz`, `.tbz2`, `.txz` i `.tzst`. |
| GZ, BZ2, XZ, ZST, LZ4 | tak | tak | Jeden plik. Nazwa po rozpakowaniu pochodzi od nazwy archiwum po usunięciu ostatniego rozszerzenia. Podgląd odczytuje strumień do końca, aby ustalić rozmiar. |
| ISO 9660 | tak | tak | Obraz danych z Joliet. Każdy człon nazwy może mieć do 64 znaków z podstawowej płaszczyzny Unicode. Dłuższe nazwy i znaki spoza niej zatrzymują zapis. |
| RAR, CAB | brak | tak | Sprawdzono przykładowy RAR bez kompresji oraz CAB utworzony przez `makecab.exe`. Brak gwarancji dla każdego wariantu i szyfrowania. |
| WIM | brak | eksperymentalny | Wymaga funkcji dostępnych w systemowej `wimgapi.dll`. Osobny katalog dla każdego numeru obrazu, np. `1\test\hello.txt`. Program pomija montowanie i odmawia wypakowania dowiązań. |
| PQA | tak | tak | Eksperymentalny kontener PoloqP z blokami Zstandard i SHA-256. Do czasu ustabilizowania specyfikacji zachowuj drugą kopię danych. |
| PQMEM (AI) | tak | tak | Pamięć dokumentów TXT i MD. Archiwa pokazują zawartość kontenera. Do wyszukiwania użyj [narzędzia pamięci](memory/README.md). |

Dla przykładu `raport.txt.gz` daje po rozpakowaniu `raport.txt`, a `raport.tar.gz` otwiera zawartość TAR. Pliki z rozszerzeniem `.pqa` i `.pqmem` służą różnym celom. Tylko PQMEM ma indeks dokumentów dla agenta. Archiwizacja modeli GGUF w [PQMODEL](experiments/PERFORMANCE.md) pozostaje osobnym narzędziem.

Przy odczycie samodzielnych strumieni XZ dekoder ma limit 256 MiB pamięci operacyjnej, a w ZST limit okna wynosi 256 MiB. Strumienie wymagające większych zasobów mogą się nie otworzyć. Te limity dotyczą dekoderów CPU. Ustawienia VRAM lokalnego agenta pozostają bez zmian.

## Podział ZIP lub 7z

1. Na karcie **Zawartość archiwum** otwórz gotowy ZIP albo 7z. Przed podziałem warto sprawdzić dane.
2. Wybierz 1, 10, 100 lub 700 MiB albo 1, 2 lub 4 GiB. Kliknij **Podziel**. Wynik musi obejmować od 2 do 999 części.
3. Dla `dane.zip` powstanie sąsiedni folder `dane.zip.parts` z plikami `dane.zip.001`, `dane.zip.002` itd. Program zachowuje oryginał. Potrzebujesz dodatkowego miejsca na kopię całego archiwum.
4. Przenieś wszystkie części razem i otwórz `.001`. Kliknij **Sprawdź**, a potem rozpakuj. Archiwa czytają części kolejno bez zapisywania dodatkowej scalonej kopii.

Podział zachowuje dokładną kolejność bajtów. Scalenie wszystkich plików w kolejności numerów odtwarza oryginał. Zestawy ZIP z końcówkami `.z01`, `.z02` i wieloczęściowe RAR pozostają poza zakresem tej funkcji.

## Odzyskiwanie ZIP

Na karcie **Zawartość archiwum** kliknij **Odzyskaj ZIP…**. Wskaż uszkodzony ZIP, następnie nową nazwę docelową. Oryginał pozostaje bez zmian. Program odczytuje lokalne nagłówki i dane, po czym tworzy nowy ZIP z katalogiem. Wymaga kompletnych wpisów bez szyfrowania. Wykryte błędy danych, niebezpieczne ścieżki i niepełne wpisy zatrzymują zapis.

**Sprawdź liczbę i treść odzyskanych plików.** Po utracie całych wpisów z końca archiwum i katalogu nie da się ustalić, ile plików zniknęło. Funkcja nie rekonstruuje brakujących bajtów. Nowy ZIP może mieć inne parametry kompresji i metadane. Przetestowano wpisy Store i Deflate oraz ZIP64.

## Struktura PQA w wersji 1

Wszystkie liczby są bez znaku i zapisane w porządku little-endian. Nagłówek zajmuje 48 bajtów.

| Pozycja w bajtach | Długość | Pole |
| --- | --- | --- |
| 0 | 8 | Sygnatura ASCII `PQPARCH1` |
| 8 | 8 | Rozmiar nieskompresowanego strumienia TAR w bajtach |
| 16 | 32 | SHA-256 całego nieskompresowanego strumienia TAR |

Za nagłówkiem następują kolejne bloki. Każdy zawiera czterobajtową długość skompresowanych danych oraz ramkę Zstandard o tej długości. Po dekompresji każdy blok poza ostatnim ma 256 KiB. Wewnątrz znajduje się TAR z rozszerzeniami PAX. Odczyt sprawdza długość i skrót oraz odrzuca nadmiarowe dane. SHA-256 służy wykrywaniu uszkodzeń. PQA nie zapewnia szyfrowania ani potwierdzenia tożsamości autora.

## Jak powtórzyć testy

Po [kompilacji z opcją `-Smoke`](README.md#budowanie-i-weryfikacja) na Windows x64 uruchom w katalogu repozytorium poniższe polecenia.

```powershell
python -B -X utf8 .\tests\test_formats.py
python -B -X utf8 .\tests\verify-large-zip.py
python -B -X utf8 .\tests\verify-windows.py .\dist\1.4.0
```

Test dużego ZIP tworzy tymczasowo plik o długości 4 295 000 064 bajtów. Python odczytuje wszystkie dane i sprawdza końcowy znacznik, a silnik Archiwów sprawdza archiwum. Zapewnij ponad 4 GiB wolnego miejsca. Ten dodatkowy test uruchamia się oddzielnie od standardowej kontroli CI.

Test PQA niezależnie odczytuje nagłówek, rozpakowuje ramki w Pythonie, porównuje skrót i sprawdza pliki TAR. Test WIM korzysta z małego syntetycznego obrazu bez kompresji. Pełne obrazy instalacyjne Windows oraz obrazy wieloczęściowe wymagają dalszych prób. Przy implementacji wykorzystano [definicje funkcji WIM](https://github.com/jeffkl/ManagedWimgApi/blob/main/wimgapi.h) i [opis struktury pliku WIM](https://github.com/libyal/assorted/blob/main/documentation/Windows%20Imaging%20%28WIM%29%20file%20format.asciidoc). Do kompilacji dołączono [LZ4 1.11.1](https://github.com/lz4/lz4/releases/tag/v1.11.1).
