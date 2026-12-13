# Pomiary pamięci PoloqP

Pierwsze próby z 13 grudnia 2026 r. na Windows 11 x64. W [katalogu wyników](results/) są surowe pomiary. Wnioski dotyczą tego komputera i krótkich prób.

Aktualny etap obejmuje [weryfikację pełnych plików PQMODEL i rozmowy z użyciem GPU](PERFORMANCE.md). Poniżej zachowano wcześniejsze pomiary.

## Odczyt wiedzy z PQMEM

Test `test_selective_retrieval_16_mib` w [zestawie silnika](../tests/test_engine.py) tworzy 16 plików po 1 MiB. Każdy ma wspólny początek oraz własny identyfikator i liczbę na końcu. Po deduplikacji 256 logicznych bloków zajęło 17 osobnych obiektów. Indeksowanie przeczytało wszystkie 256 bloków. Następnie dla każdego z 16 identyfikatorów wyszukiwarka odczytała jeden blok, zwróciła właściwe źródło i liczbę. Największy fragment miał 1276 B. To próba na powtarzalnych danych z dokładnym dopasowaniem słów.

W osobnej próbie okna rozmowy modele Qwen3 4B i 8B na CPU zwróciły kod `BURSZTYN-7249`. Czytnik odczytał po indeksowaniu jeden z trzech bloków przykładu i przekazał 217 B tekstu z `knowledge/Przyklad.md`. Rozmiar może zmienić się po zmianie zakończeń wierszy. Mierzymy treść źródła, bez instrukcji, historii i metadanych. Wpływ samego PQMEM na VRAM podczas rozmowy pozostaje do zmierzenia.

## Pamięć GPU i szybkość generowania

NVIDIA GeForce MX570 A, Vulkan1, 6 wątków CPU, modele Q4_K_M. [llama-bench b13146](https://github.com/ggml-org/llama.cpp/blob/b13146/tools/llama-bench/README.md) z kompilacji `ade310008` generował po 32 tokeny na głębokości 512, z włączonym Flash Attention. Każda liczba w ostatniej kolumnie jest średnią dwóch próbek w jednej serii. NVML mierzył pamięć całej karty co około 50 ms. Przed każdą próbą było zajęte 113,8 MiB. Krótsze skoki mogły nie zostać zarejestrowane. Równoległe obciążenie komputera mogło wpływać na pomiary.

| Model | Warstwy GPU | Pamięć KV | Szczyt całej karty w MiB | Tokeny/s w kolejnych seriach |
|---|---:|---|---:|---|
| 4B | 0 | F16 | 113,8 | 8,371 / 10,394 |
| 4B | 0 | Q8_0 | 113,8 | 7,261 / 10,045 |
| 4B | 10 | F16 | 1316,2 | 6,386 / 8,177 |
| 4B | 10 | Q8_0 | 1304,3 | 6,154 / 7,125 |
| 8B | 0 | F16 | 113,8 | 5,925 / 5,507 / 5,640 |
| 8B | 0 | Q8_0 | 113,8 / 120,9 / 113,8 | 5,675 / 2,680 / 6,110 |
| 8B | 6 | F16 | 1549,3 | 4,517 / 5,854 |
| 8B | 6 | Q8_0 | 1542,8 | 4,107 / 2,746 |
| 8B | 2 | F16 | 1085,5 | 3,743 |
| 8B | 2 | Q8_0 | 1068,3 | 3,377 |

Przy 8B i KV F16 zmniejszenie liczby warstw na GPU z sześciu do dwóch obniżyło zaobserwowany szczyt o 463,8 MiB (29,9%). Generowanie w tej próbie było wolniejsze. Przy sześciu warstwach przejście z KV F16 na Q8_0 dało tylko 6,5 MiB różnicy. Na tym etapie okno rozmowy używało CPU. Pomiary GPU wykonano osobnym programem bez włączania go w zainstalowanym agencie.

## Bezstratna kompresja plików GGUF

[Prototyp](bench_blocks.py) dla każdego bloku 2 MiB porównuje dane surowe, Zstandard na poziomie 3 i dwa warianty przegrupowania bajtów przed użyciem Zstandard. Okresy 144 i 210 bajtów odpowiadają rozmiarom rekordów Q4_K i Q6_K. Kontrola wybiera mniejszy z dwóch pierwszych wariantów. Obie metody doliczają jeden bajt kodu na blok. Oszczędność to `100 × (1 − suma rozmiarów bloków / rozmiar GGUF)`.

| Model | GGUF w B | Kontrola w B | Prototyp w B | Oszczędność kontroli | Oszczędność prototypu |
|---|---:|---:|---:|---:|---:|
| [4B](results/blocks4.json) | 2 497 280 256 | 2 424 463 193 | 2 362 753 456 | 2,92% | 5,39% |
| [8B](results/blocks8.json) | 5 027 783 488 | 4 931 297 869 | 4 815 297 317 | 1,92% | 4,23% |

Każdy blok odtworzono i porównano bajt po bajcie. SHA-256 źródeł i odtworzonych danych są identyczne. Mierzone są rozmiary strumieni bez kosztu indeksu i kontenera. Próba nie zapisuje drugiego pliku modelu i nie zmienia oryginału. Nie ma jeszcze uruchamiania GGUF bezpośrednio ze skompresowanych bloków.

## Powtórzenie prób

Z katalogu repozytorium po kompilacji testowej uruchom polecenia poniżej. Do prób GPU potrzebne są sterowniki NVIDIA z NVML i Vulkan. Skrypt sprawdza, czy nazwa wybranego urządzenia Vulkan zgadza się z nazwą pierwszej karty NVML. Na innym sprzęcie skoryguj `--device`. Tryb CPU w tabeli jest kontrolą wykonywaną w ramach tego samego skryptu.

- Rozpakuj [llama.cpp b13146 dla Vulkan x64](https://github.com/ggml-org/llama.cpp/releases/download/b13146/llama-b13146-bin-win-vulkan-x64.zip) do `build/gpu`. SHA-256 ZIP to `58b409381586c749e74fca92e13223056a1723180e15600c27fc421a69b32257`.
- Umieść [Qwen3 8B Q4_K_M](https://huggingface.co/Qwen/Qwen3-8B-GGUF/blob/7c41481f57cb95916b40956ab2f0b139b296d974/Qwen3-8B-Q4_K_M.gguf) w `build/gpu`. SHA-256 pliku to `d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785`.
- Lokalny obraz Qwen3 4B użyty przez LocalDev AI ma SHA-256 `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`. Sprawdź pobrane pliki poleceniem `Get-FileHash -Algorithm SHA256 <plik>`.

```powershell
$small = '..\..\local AI\LocalDev-AI-PoloqP\work\ai-fs-qwen3-runtime\volume\model-r1.image.gguf'
$large = '.\build\gpu\Qwen3-8B-Q4_K_M.gguf'
$bench = '.\build\gpu\llama-bench.exe'
python .\experiments\bench_gpu.py $bench $small .\build\bench4.json --layers 10
python .\experiments\bench_gpu.py $bench $large .\build\bench8.json --layers 6
python .\experiments\bench_gpu.py $bench $small .\build\bench4steady.json --layers 10
python .\experiments\bench_gpu.py $bench $large .\build\bench8steady.json --layers 6
python .\experiments\bench_gpu.py $bench $large .\build\bench8low.json --layers 2
python .\experiments\bench_blocks.py $small .\build\blocks4.json
python .\experiments\bench_blocks.py $large .\build\blocks8.json
```

## Pierwotne kryteria kolejnego etapu

1. Porównać wspólny zestaw pytań z pełnymi dokumentami oraz z dobranymi fragmentami. Przy tym samym modelu, długości kontekstu i liczbie warstw mierzyć trafność źródeł, liczbę tokenów wejścia, czas do pierwszego tokenu, szczyt RAM i VRAM. Powtórzyć co najmniej pięć razy dla każdej konfiguracji.
2. Przed włączeniem prototypu GGUF dodać indeks bloków i sprawdzić losowe odczyty względem oryginału. Zmierzyć rozmiar całego pliku i czas uruchomienia. Wdrażać dopiero po bezbłędnym odtworzeniu i wykazaniu korzyści względem zwykłego GGUF.
3. Przed wydaniem sprawdzić pakiety na czystych systemach docelowych oraz przetestować kolejne warianty RAR i ZIP64.
