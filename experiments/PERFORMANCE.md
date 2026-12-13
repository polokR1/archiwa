# Archiwa PoloqP 1.3.1 • wydajność rozmów i archiwizacja modeli

13 grudnia 2026 r. Lokalny test na Windows 11 x64, Intel Core i5-1235U i NVIDIA GeForce MX570 A z 2048 MiB VRAM. Poniższe wyniki dotyczą pytań o dokumenty i uzupełniają [wcześniejszy pomiar generowania tokenów](RESULTS.md).

## Dobór profilu

W oknie **Pamięć LocalDev AI** wybierz **Auto · wydajność**. Dla tej konfiguracji wygrywa Vulkan z 10 wątkami CPU dla 4B i 6 wątkami dla 8B. Priorytetem jest czas całej sesji. Zajętość VRAM nie uczestniczy w punktacji. Rozmowa używa standardowego GGUF i pozostawia model załadowany między pytaniami. Silnik nie obniża precyzji KV w celu oszczędzania pamięci. Vulkan używa `--gpu-layers auto --fit on --fit-target 0` z kontekstem 8192. Liczba warstw zależy od pamięci dostępnej podczas startu. Nie gwarantuje to maksymalnej szybkości we wszystkich obciążeniach.

Zmierzono uruchomienie i pięć krótkich pytań o kod oraz termin przeglądu w paczce demonstracyjnej. Dla każdej serii pracował jeden proces modelu. Każde pytanie miało pustą historię. Próba wymuszała `cache_prompt=false` i `seed=123`. Rozmowa w oknie zachowuje ostatnie cztery wiadomości i standardowe ustawienia pamięci podręcznej silnika. W każdej próbie sprawdzano obecność oczekiwanej frazy w odpowiedzi i nazwy właściwego źródła w trafieniach. Warunek spełniono 40 razy na 40. Jest to test dwóch faktów z jednego dokumentu.

| Model | Profil | Warstwy GPU | Start w s | Pierwsza odpowiedź ze startem w s | Mediana 5 odpowiedzi bez startu w s | Cała seria w s |
|---|---|---:|---:|---:|---:|---:|
| 4B | CPU, 6 wątków | 0 | 5,620 | 14,600 | 8,980 | 52,548 |
| 4B | Vulkan, 6 wątków | 14 | 11,511 | 28,425 | 2,039 | 35,931 |
| 4B | Vulkan, 6 wątków | 14 | 9,851 | 11,869 | 2,018 | 20,147 |
| 4B | Vulkan, 10 wątków | 14 | 9,200 | 11,210 | 2,010 | 19,215 |
| 8B | CPU, 6 wątków | 0 | 9,215 | 23,403 | 14,405 | 94,166 |
| 8B | Vulkan, 6 wątków | 8 | 12,162 | 15,531 | 3,518 | 30,856 |
| 8B | Vulkan, 6 wątków | 8 | 13,714 | 17,711 | 3,997 | 33,358 |
| 8B | Vulkan, 10 wątków | 8 | 13,755 | 37,694 | 4,210 | 53,005 |

Źródłem są [wyniki CPU i Vulkan](results/chat-speed.json) oraz [dodatkowe próby Vulkan](results/chat-vulkan.json). Czas serii jest sumą startu i czasów obsługi pięciu pytań. Dla powtórzonych profili Auto bierze medianę sum. Otrzymano 19,215 s wobec 52,548 s dla 4B oraz 32,107 s wobec 94,166 s dla 8B. Różnice wynikają głównie z przetwarzania wejścia. Dla 8B mediana szybkości samego generowania wyniosła 6,16 tokena/s na CPU i 5,70 oraz 5,48 na Vulkanie z sześcioma wątkami. Długie odpowiedzi mogą więc mieć inny optymalny profil.

**Pierwsze pytanie może trwać znacznie dłużej.** W osobnym teście okna 4B, podczas równoległego pakowania modelu 8B, pierwsza odpowiedź zajęła 20,65 s po starcie trwającym 12,30 s. Liczba powtórzeń jest mała i obciążenie komputera zmieniało się. Pomiary nie określają zysku samej kompresji ani maksymalnej wydajności sprzętu.

### Ponowna kalibracja

Wymagany jest [lokalny projekt agenta](../memory/README.md), gotowe pliki GGUF oraz oryginalny [pakiet Vulkan b13146](https://github.com/ggml-org/llama.cpp/releases/download/b13146/llama-b13146-bin-win-vulkan-x64.zip) w `build/deps/llama-b13146-bin-win-vulkan-x64.zip`. Program sprawdza jego SHA-256 i rozpakowuje serwer z bibliotekami do katalogu sesji. Wymaga działającego sterownika Vulkan dla NVIDIA. Do testów potrzebny jest również przykład tworzony przez `.\build.ps1 -Smoke`.

Poniższe polecenia z katalogu repozytorium aktualizują lokalne wyniki Auto. Bez 8B podaj wyłącznie `--model 4`. Dane w `experiments/results` stanowią zapis poprzedniej próby. Program korzysta wyłącznie z plików w `build`. Na innym sprzęcie wykonaj własną kalibrację.

```powershell
python -B -X utf8 experiments/bench_chat.py --modes vulkan cpu --model 4 8 --output build/chat-speed.json
python -B -X utf8 experiments/bench_chat.py --modes vulkan10 vulkan --model 8 4 --output build/chat-vulkan.json
python -B -X utf8 tests/test_inference.py
python -B -X utf8 tests/verify-chat.py --expect-gpu
python -B -X utf8 tests/verify-chat.py --8b --expect-gpu
python -B -X utf8 tests/verify-chat.py --cpu
```

Flaga `--expect-gpu` jest asercją dla stanowiska, na którym wygrał Vulkan. Po zmianie sterowników, karty lub profilu zasilania warto powtórzyć kalibrację. Jeśli tryb automatyczny nie uruchomi Vulkan, wyświetli informację o przejściu na CPU. Wymuszony ręcznie tryb Vulkan zgłosi problem.

## PQMODEL1

Format przechowuje pliki modeli. Plik `.pqmem` nadal służy wyłącznie do wiedzy agenta. Program preferuje zwykły GGUF. Wariant **archiwum** najpierw tworzy pełny GGUF w katalogu tymczasowym, sprawdza zgodność z dozwolonym modelem i blokuje zapis na czas sesji. Wagi są dostępne dla silnika bez dekompresji przy każdym tokenie. Przy normalnym zamknięciu plik tymczasowy jest usuwany. Po awarii może pozostać na dysku.

| Model | GGUF w B | PQMODEL z indeksem w B | Oszczędność | Pakowanie z kontrolą w s | Odtworzenie w s | Średni odczyt 4 KiB w ms |
|---|---:|---:|---:|---:|---:|---:|
| [4B](results/Qwen3-4B-Q4_K_M.json) | 2 497 280 256 | 2 362 796 416 | 5,3852% | 46,024 | 14,834 | 10,224 |
| [8B](results/Qwen3-8B-Q4_K_M.json) | 5 027 783 488 | 4 815 383 729 | 4,2245% | 114,419 | 34,004 | 10,057 |

Sprawdzono skrót SHA-256 całego pliku po ponownym odczycie z dysku oraz 64 pseudolosowe zakresy, początek, granicę dwóch bloków i koniec każdego modelu. Wszystkie 134 zakresy zgadzały się z GGUF. Próby korzystały z systemowej pamięci podręcznej. Czas przywracania obejmuje dekodowanie, kontrolę i zapis przed oddzielnym pomiarem skrótu pliku. Zachowanie obu archiwów obok oryginałów zajmuje dodatkowo 7 178 180 145 B. Nie usunięto żadnego oryginału.

### Obsługa plików

Z poziomu Pythona 3.14 można tworzyć paczki i pobierać fragmenty bez ładowania całych modeli. Poniższe nazwy wynikowe muszą być wolne. Konsolowe `read` zwraca długość, liczbę odczytanych bloków oraz skrót wybranego fragmentu. W kodzie `Image.read(offset, length)` zwraca bajty, do 64 MiB na wywołanie.

```powershell
python -B -X utf8 tests/test_pqmodel.py
python -B -X utf8 memory/pqmodel.py pack build/gpu/Qwen3-8B-Q4_K_M.gguf build/test-8B.pqmodel
python -B -X utf8 memory/pqmodel.py verify build/test-8B.pqmodel --sha256 d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785
python -B -X utf8 memory/pqmodel.py read build/test-8B.pqmodel --offset 2097151 --length 4096
python -B -X utf8 memory/pqmodel.py restore build/test-8B.pqmodel build/odzyskany.gguf
```

Pełny eksperyment `python -B -X utf8 experiments/bench_pqmodel.py` wymaga obu oryginałów i wolnych nazw archiwów w `build/models`. Pliki `Qwen3-4B-Q4_K_M.pqmodel` i `Qwen3-8B-Q4_K_M.pqmodel` z tego katalogu pojawią się w oknie rozmowy. Polecenia weryfikujące tryb archiwalny na tym stanowisku są następujące.

```powershell
python -B -X utf8 tests/verify-chat.py --packed --expect-gpu
python -B -X utf8 tests/verify-chat.py --packed --8b --expect-gpu
```

### Struktura binarna

Nagłówek `<8sIQ32s32s` zawiera `PQMODEL1`, rozmiar bloku 2 MiB, długość GGUF, SHA-256 GGUF i SHA-256 indeksu. Każdy wpis indeksu `<BI32s` zawiera tryb, długość zapisaną i SHA-256 nieskompresowanego bloku. Liczby są zapisane w porządku little-endian. Liczba wpisów jest ilorazem długości modelu i 2 MiB zaokrąglonym w górę. Dane następują po indeksie w kolejności bloków. Maksymalna logiczna długość wynosi 256 GiB.

Tryb 0 oznacza surowe bajty, 1 oznacza Zstandard, 144 i 210 oznaczają odwracalne przegrupowanie bajtów przed Zstandard. Zapis wybiera najkrótszy wariant dla każdego bloku. Odczyt zakresu sprawdza indeks i użyte bloki. Pełne sprawdzenie wymaga `verify`. Format jest jawny i niepodpisany. Skrót porównuj z niezależnym zaufanym wzorcem. Rozmowa akceptuje tylko dwa znane skróty i rozmiary archiwizowanych modeli. Obsługa arbitralnego GGUF w narzędziu do pakowania nie potwierdza jego poprawności jako modelu.

Kolejny test powinien objąć długie odpowiedzi, różne dokumenty oraz serię powtórzeń po zimnym starcie. Odczyt wybranych bloków podczas samej inferencji wymaga odrębnej integracji z silnikiem. Włączenie go domyślnie wymaga wcześniejszego wykazania braku spowolnienia.
