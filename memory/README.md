# Pamięć PoloqP dla LocalDev AI

## Pierwsza rozmowa

W katalogu Archiwów uruchom `Pamiec-LocalDev-AI.cmd`. Wybierz **Wypróbuj przykład** i **Zapytaj**. Porównaj kod `BURSZTYN-7249` z pokazanym fragmentem `knowledge/Przyklad.md`. Do własnych dokumentów użyj **Otwórz pamięć…**. Paczkę utworzysz w Archiwach na karcie **Nowe archiwum** w formacie **PQMEM (AI)**.

Rozmowa korzysta z osobnej sesji usług LocalDev AI. Domyślnie wybiera pierwszy dostępny model i profil **Auto · wydajność**. Wybór 8B pojawia się po umieszczeniu zweryfikowanego [modelu 8B](../experiments/RESULTS.md) w `build/gpu`. Przy zmianie paczki, profilu albo modelu zaczyna się nowa rozmowa. Podczas generowania zamknięcie okna czeka na zakończenie odpowiedzi.

### Profil wydajności

Auto porównuje lokalne pomiary tego samego modelu. Uwzględnia czas uruchomienia i pięciu poprawnych odpowiedzi. Suma zużytej pamięci karty nie wpływa na punktację. Dla każdej konfiguracji z kilkoma poprawnymi seriami liczy się mediana czasu całej serii. Bez lokalnych wyników lub bez właściwego pakietu Vulkan zostaje CPU. Jeśli automatyczne uruchomienie GPU się nie uda, w oknie pojawia się informacja o przejściu na CPU. Profil wymuszony ręcznie zgłasza błąd.

W trybie Vulkan silnik dobiera liczbę warstw do dostępnej pamięci pierwszej wykrytej karty NVIDIA. Ustawienie 6 lub 10 oznacza liczbę wątków CPU współpracujących z GPU. Tryb zachowuje kontekst 8192 tokenów. Rozpoczyna ładowanie modelu po otwarciu paczki, dzięki czemu można wpisać pytanie w trakcie startu. Po pierwszym użyciu model pozostaje załadowany do końca sesji.

Wybierz pozycję bez dopisku „archiwum”, aby użyć przygotowanego GGUF od razu. Wariant **archiwum** wymaga dodatkowego czasu i wolnego miejsca w katalogu tymczasowym na odtworzenie i sprawdzenie modelu. Do pracy z dokumentami wybierasz paczkę `.pqmem` w obu wariantach. [Instrukcja archiwum modeli i wyniki](../experiments/PERFORMANCE.md) zawierają komendy pomiarów i opis plików `.pqmodel`.

### Wymagania lokalne

- Windows x64, Python 3.14 z Tkinter, SQLite FTS5 i `compression.zstd` dostępny jako `python`.
- Zaufana kopia projektu LocalDev AI. Standardowe położenie względem katalogu Archiwów to `..\..\local AI\LocalDev-AI-PoloqP`. W tej kopii potrzebne są katalogi `agent`, `experiments/ai-fs` i zależności agenta w `.venv/Lib/site-packages`.
- Lokalne środowisko uruchomieniowe `..\..\local AI\Program\model-runtime` i przygotowany model `work/ai-fs-qwen3-runtime/volume/model-r1.image.gguf` w projekcie agenta dla trybu 4B. Modele, środowisko i kod agenta są dostarczane oddzielnie. Opcja `-Project` w PowerShell pozwala wskazać inny zaufany katalog projektu.

Poniższe polecenia uruchom z katalogu repozytorium. Pierwsze potrzebuje jedynie Pythona i paczki. Drugie wysyła pytanie do lokalnego modelu. Bez `-Question` można zadawać kolejne pytania. Pusty wiersz kończy sesję.

```powershell
python -B -X utf8 .\memory\pqmem.py .\dist\1.4.0\Przyklad.pqmem --query Latarnia --bytes 3072
.\memory\LocalDev-PQMEM.ps1 -Archive .\dist\1.4.0\Przyklad.pqmem -Question 'Latarnia — podaj wyłącznie kod kontrolny.'
```

Parametr `-Backend` przyjmuje `auto`, `cpu`, `vulkan` lub `vulkan10`. W trybie ręcznym `vulkan` używa sześciu wątków. `-Model` przyjmuje ścieżkę do zaufanego pliku GGUF albo paczki PQMODEL ze znanym modelem. W trybie tylko do odczytu agent zwraca odpowiedź oraz źródła. Nie planuje operacji zapisu ani nauki.

## Zawartość paczki i ograniczenia

- Archiwa przyjmują 1–256 pojedynczych, niepustych plików TXT lub MD w UTF-8 bez bajtu NUL. Limit wynosi 2 MiB na plik i 64 MiB łącznie. Nazwa pliku ma do 255 bajtów UTF-8. Wybierz różne nazwy. Program przypisuje dokumentom ścieżki `knowledge/<nazwa>`.
- PQMEM1 jest kontenerem ZIP STORE. Manifest UTF-8 `poloqp.json` zawiera `format`, `block_bytes` i tablicę `files`. Każdy dokument ma ścieżkę, rozmiar, SHA-256 i uporządkowaną listę identyfikatorów bloków. Rozpakowanie ogólnym narzędziem pokazuje składniki techniczne. Odtworzenie treści w Pythonie umożliwia `Snapshot.read(path, offset, length)`.
- Blok zawiera do 65 536 bajtów danych źródłowych. Obiekt `objects/ab/<sha256>.pqb` używa dwóch pierwszych znaków skrótu jako podkatalogu i nagłówka AI-FS `<8sBII32s`. Pola oznaczają kolejno `PQPFS001`, kodek (0 dla danych surowych, 1 dla Zstandard), długość źródłową, długość zapisaną i 32 bajty SHA-256 treści. Liczby zapisano w kolejności little-endian. Archiwa wybierają Zstandard od 3% oszczędności i zapisują każdy identyczny blok raz.
- Przy otwarciu czytnik sprawdza każdą pozycję i sumy kontrolne, przetwarza po jednym dokumencie i buduje w RAM indeks słów FTS5. Wyszukiwanie jest leksykalne. Pytanie powinno zawierać słowa z dokumentu. Trafienie nie gwarantuje prawdziwości odpowiedzi. Przy braku trafień model nadal może odpowiedzieć z własnej wiedzy.
- Po indeksowaniu narzędzie `fs_context` czyta bloki zawierające trafienia. Agent otrzymuje maksymalnie cztery fragmenty i 3072 bajty ich treści na pytanie. Do pełnego kontekstu dochodzą instrukcje, pytanie, historia i metadane. Zakres w API ma wyłączny koniec. Okno pokazuje numer ostatniego włączonego bajtu. Licznik bloków dotyczy bieżącego zapytania.
- **Paczka jest jawna i niepodpisana.** Używaj zaufanych materiałów bez sekretów. SHA-256 wykrywa niespójne dane. Do potwierdzenia tożsamości manifestu potrzebny jest wcześniej uzyskany z zaufanego źródła skrót, przekazany jako `-ManifestSHA256` lub `--manifest-sha256`. Treść dokumentów może wpływać na odpowiedź modelu.
- Agent ma dostęp do odczytu. Nie może przyznać sobie praw zapisu ani zatwierdzać propozycji w AI-FS. Baza sesji SQLite znajduje się w katalogu tymczasowym usuwanym przy normalnym zamknięciu. Po awarii mogą pozostać pliki. To narzędzie nie uczy wag modelu i nie dodaje dokumentów do stałej bazy LocalDev AI.

## Eksport i testy

Most pozwala odczytać z istniejącego woluminu AI-FS z blokami 64 KiB wyłącznie jawnie wskazane, zatwierdzone dokumenty z `knowledge/` albo `memory/`. Ścieżki poniżej są przykładowe. Plik wynikowy musi być nowy.

```powershell
$project = '..\..\local AI\LocalDev-AI-PoloqP'
python -B -X utf8 .\memory\localdev.py .\wybor.pqmem --project $project --export-volume .\wolumin --path knowledge/notatka.md
```

Po kompilacji Archiwów z `-Smoke` można sprawdzić współpracę z tymczasowym AI-FS, następnie okno z rzeczywistymi modelami. Test eksportu tworzy własny wolumin i sprawdza pominięcie niezatwierdzonej wersji.

```powershell
python -B -X utf8 .\tests\test_engine.py --ai-fs '..\..\local AI\LocalDev-AI-PoloqP\experiments\ai-fs'
python -B -X utf8 .\tests\verify-chat.py
python -B -X utf8 .\tests\verify-chat.py --8b
```
