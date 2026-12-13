# Archiwa PoloqP 1.4.0

Wersja testowa dla Windows x64. W [GitHub Releases](https://github.com/polokR1/archiwa/releases) wybierz `Archiwa-Setup-x64.exe` do instalacji dla bieżącego użytkownika albo `Archiwa.exe` do uruchomienia bez instalacji. Wersja beta 1.4.0 nie ma podpisu Windows Authenticode. Przed uruchomieniem możesz [sprawdzić pochodzenie pliku](#weryfikacja-pobranego-pliku). Aplikacja działa offline. Przetestowano ją na Windows 11. Minimalna wersja w konfiguracji pakietów to kompilacja 19041. Windows 10 wymaga jeszcze osobnego testu.

Aplikacja zawiera własną warstwę obsługi archiwów oraz zapis pamięci PQMEM. Silnik korzysta ze statycznie dołączonych bibliotek libarchive, zlib, liblzma, bzip2, Zstandard i LZ4. Działa bez `archiveint.dll` i zewnętrznych programów do kompresji. Opcjonalny odczyt WIM korzysta z systemowej biblioteki `wimgapi.dll`. Wersje i sumy kontrolne źródeł są w [skrypcie budowania](tools/build_codecs.py). Licencje można przeczytać w oknie **Informacje**.

## Pamięć dla lokalnego agenta

1. Na karcie **Nowe archiwum** wybierz **PQMEM (AI)**, dodaj pliki TXT lub MD w UTF-8 i zapisz paczkę. Paczka jest jawna. Nie wpisuj do niej haseł ani kluczy.
2. W środowisku roboczym z LocalDev AI uruchom [Pamiec-LocalDev-AI.cmd](Pamiec-LocalDev-AI.cmd). Wybierz **Otwórz pamięć…** lub **Wypróbuj przykład** i kliknij **Zapytaj**.
3. Porównaj odpowiedź z fragmentami widocznymi pod nią. Dla przykładowego pytania właściwy kod to `BURSZTYN-7249`.

Okno rozmowy jest osobnym narzędziem w repozytorium. Instalatory Archiwów zawierają samą aplikację. W [instrukcji PQMEM](memory/README.md) znajdziesz wymagania, limity, sposób weryfikacji bez modelu oraz opis współpracy z AI-FS. W [raporcie wydajności](experiments/PERFORMANCE.md) opisano automatyczny dobór CPU lub Vulkan, wyniki rozmów oraz archiwizację GGUF w nowym formacie PQMODEL. Dostępne są również [pierwsze pomiary VRAM](experiments/RESULTS.md).

## Obsługa archiwów

Zobacz [tabelę formatów, instrukcję odzyskiwania i opis PQA](FORMATY.md).

- **Zawartość archiwum** otwiera archiwum, pokazuje listę i pozwala sprawdzić dane. Zaznacz pliki lub foldery, aby rozpakować tylko je. Bez zaznaczenia program rozpakowuje całość.
- **Nowe archiwum** zapisuje ZIP, ZIP64, 7z, TAR, TAR.GZ, TAR.BZ2, TAR.XZ, TAR.ZST, TAR.LZ4, ISO i eksperymentalny PQA. Dla ZIP i ZIP64 można ustawić hasło AES-256. Do kompresji pojedynczego pliku wybierz GZ, BZ2, XZ, ZST lub LZ4.
- **Profile ZIP** zapisują folder źródłowy i docelowy, rozszerzenia plików, pomijane foldery i wzór nazwy. Przykład reguł obejmuje `pdf; jpg`, folder `Robocze` oraz wzór `{folder}_{date}`. Po kliknięciu **Pokaż pliki** program wyświetla ścieżki i proponowaną nazwę ZIP. Puste pole rozszerzeń obejmuje wszystkie pliki. Nazwy pomijanych folderów oddziela się średnikiem. Archiwum zachowuje podfoldery zawierające wybrane pliki.
- **Kolejka** rozpakowuje wiele archiwów do osobnych podfolderów i pokazuje wynik każdego pliku. Uszkodzone lub zaszyfrowane archiwum z wymaganym hasłem nie zatrzymuje pozostałych. Aby podać hasło do obsługiwanego formatu, użyj **Otwórz podgląd** i rozpakuj to archiwum osobno.
- **Eksplorator Windows** udostępnia po instalacji MSI polecenia **Rozpakuj tutaj** dla obsługiwanych rozszerzeń i **Spakuj według profilu** dla folderu. Znajdziesz je w **Pokaż więcej opcji**.
- **Ustawienia** zapisują język, kartę startową, domyślny format i poziom kompresji. Przy wybranym folderze rozpakowywania możesz pominąć każdorazowe pytanie o jego użycie i otwierać folder po zakończeniu. Przycisk **Przywróć domyślne** przygotowuje zmianę do zapisania.
- **Pomoc**, **Informacje** i **Kontakt** są dostępne po polsku i po angielsku. Pomoc działa offline. W Informacjach znajdziesz wersję programu. W Kontakcie możesz skopiować wersję i język do zgłoszenia oraz otworzyć skonfigurowany adres wsparcia.
- **Podziel** dzieli otwarty ZIP lub 7z na części w nowym folderze. Otwórz pierwszą część z końcówką `.001`.
- **Odzyskaj ZIP…** odbudowuje katalog z zachowanych nagłówków i danych w osobnym pliku. Po odzyskaniu sprawdź kompletność kopii.
- RAR, CAB i WIM są dostępne do odczytu. Obsługę WIM sprawdzono na prostym obrazie testowym bez kompresji.
- Aplikacja działa bez instalowania po uruchomieniu `Archiwa.exe`. Lokalne wydania MSI i EXE są niepodpisane cyfrowo.

## Budowanie i weryfikacja

Na Windows x64 potrzebujesz PowerShell 7, Visual Studio z narzędziami C++, CMake i Ninja, Windows SDK, `tar.exe` oraz Pythona 3.14 z `compression.zstd` i SQLite FTS5. W katalogu repozytorium uruchom poniższe polecenia. Pierwsza kompilacja pobiera źródła sześciu bibliotek, sprawdza ich SHA-256 i buduje je w `build/deps`. Kolejne kompilacje mogą używać lokalnej kopii.

```powershell
.\build.ps1 -Smoke -Package -MsvcVersion '14.44.35207' -WindowsSdkVersion '10.0.26100.0'
python -B -X utf8 .\tests\test_engine.py
python -B -X utf8 .\tests\test_formats.py
python -B -X utf8 .\tests\test_pqmodel.py
python -B -X utf8 .\tests\verify-packages.py .\dist\1.4.0
python -B -X utf8 .\tests\verify-windows.py .\dist\1.4.0
```

Numer wersji pochodzi z `version.txt`. Domyślne wyjście to `dist/<wersja>`. Parametr `-OutputDirectory` ustawia inną lokalizację. Podstawowe `.\build.ps1` buduje aplikację i instalator EXE. Parametr `-Smoke` dodaje przykład PQMEM oraz programy do testowania silnika i instalacji w katalogu tymczasowym. Parametr `-Package` buduje również MSI i demonstracyjny MSIX. Opcje `-SupportEmail` i `-SupportUrl` określają adres kontaktowy i stronę HTTPS.

Dla MSI można użyć `msiexec /i Archiwa-1.4.0-x64.msi /qn /norestart`. Przed przejściem z instalacji EXE na MSI odinstaluj wydanie EXE. Plik ustawień EXE znajduje się w `%LOCALAPPDATA%\ArchiwaPreferences.dat`.

### Pełna kontrola

Z czystego repozytorium z zapisanymi zmianami uruchom `.\ci\verify.ps1`. Ten sam skrypt jest przewidziany dla workflow `Windows build and verification`. Buduje aplikację, sprawdza wersje, architekturę x64 i zawartość EXE, MSI i MSIX, przeprowadza test cyklu instalacji w katalogu tymczasowym, testy archiwów i interfejsu. Test z zewnętrznym AI-FS wymaga osobnego uruchomienia z `--ai-fs`. Testy modeli są lokalne i opcjonalne.

Po sukcesie skrypt zapisuje `SHA256SUMS.txt` i `build-provenance.json` obok plików wynikowych oraz logi w `build/evidence`. Kompilacje mogą różnić się znacznikami czasu i identyfikatorem pakietu MSI. Procedura nie publikuje wydania.

### Weryfikacja pobranego pliku

Po testach gałęzi `main` osobne zadanie GitHub Actions podpisuje [potwierdzenie pochodzenia plików](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations). Pozwala to sprawdzić, czy pobrany plik pochodzi z kompilacji danego repozytorium i procesu. W folderze z pobranym instalatorem wykonaj polecenia w PowerShell. Do drugiego polecenia potrzebujesz GitHub CLI.

```powershell
Get-FileHash .\Archiwa-Setup-x64.exe -Algorithm SHA256
gh attestation verify .\Archiwa-Setup-x64.exe --repo polokR1/archiwa --signer-workflow polokR1/archiwa/.github/workflows/windows.yml --source-ref refs/heads/main --deny-self-hosted-runners
```

Porównaj skrót z odpowiednim wierszem `SHA256SUMS.txt`. Weryfikacja powinna potwierdzić pochodzenie pliku z tego repozytorium. Dla konkretnego wydania dodaj parametr `--source-digest` z pełnym identyfikatorem commitu z opisu wydania. Podpis potwierdzenia pochodzenia nie nadaje plikom EXE ani MSI zaufanego wydawcy Windows. [Windows SmartScreen](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) może wyświetlić ostrzeżenie.

### Podpis Windows dla kolejnych wydań

Wydawca potrzebuje zaufanego certyfikatu Code Signing z kluczem prywatnym dostępnym w magazynie osobistym użytkownika lub komputera. Skonfiguruj odcisk certyfikatu oraz adres serwera RFC 3161 podany przez dostawcę. Nie umieszczaj kluczy ani haseł w repozytorium.

```powershell
Get-ChildItem Cert:\CurrentUser\My, Cert:\LocalMachine\My -CodeSigningCert | Select-Object Subject, Thumbprint, NotAfter, HasPrivateKey
$thumbprint = Read-Host 'Odcisk certyfikatu Code Signing'
$timestamp = Read-Host 'Adres serwera znacznika czasu RFC 3161'
.\ci\verify.ps1 -CodeSigningThumbprint $thumbprint -TimestampUrl $timestamp
```

[SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool) podpisuje aplikację przed osadzeniem w instalatorach, następnie podpisuje instalator EXE i MSI. Skrypt wymaga weryfikacji podpisów, odcisku i znaczników czasu. Wyniki trafiają do `dist/authenticode/<wersja>`. MSIX Store-Preview pozostaje niepodpisany. Zwykła kompilacja bez obu parametrów nadal tworzy niepodpisane pliki w `dist/<wersja>`.

## Microsoft Store

MSIX z nazwą `Store-Preview` zawiera roboczą tożsamość techniczną. Po rezerwacji nazwy aplikacji skopiuj wartości **Package/Identity/Name**, **Package/Identity/Publisher** oraz **Package/Properties/PublisherDisplayName** ze strony tożsamości produktu w Partner Center.

```powershell
.\build.ps1 -Package -StoreIdentityName '<Identity Name>' -StorePublisher '<Identity Publisher>' -StorePublisherDisplayName '<Publisher Display Name>' -StoreDisplayName '<Zarezerwowana nazwa>'
```

Przed zgłoszeniem uruchom kontrolę Windows App Certification Kit na czystym Windows 11, sprawdź instalację i uruchomienie oraz przygotuj opis, zrzuty ekranu, adres polityki prywatności i informacje o cenie. Sprawdź też działanie wbudowanego silnika na każdej docelowej wersji Windows. Microsoft podpisuje MSIX w ramach dystrybucji sklepowej po certyfikacji. W ścieżce MSI trzeba podpisać instalator i jego plik EXE oraz dostarczyć wersjonowany adres HTTPS.

[Wymagania pakietu MSIX](https://learn.microsoft.com/windows/apps/publish/store-readiness-checklist) · [Wymagania pakietu MSI](https://learn.microsoft.com/windows/apps/publish/publish-your-app/msi/app-package-requirements)
