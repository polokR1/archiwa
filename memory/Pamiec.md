Pamięć PoloqP

Dokumenty są dzielone na bloki o długości do 64 KiB. Każdy identyczny blok jest zapisywany raz. Bloki, które warto kompresować, są zapisywane z użyciem Zstandard.

Przy otwarciu paczki czytnik sprawdza poprawność danych i buduje lokalny indeks. W trakcie wyszukiwania agent otrzymuje fragmenty dokumentów wraz z nazwą i położeniem.
