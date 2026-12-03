# dinstall

Interaktywny instalator pakietów i zestawów sieciowych dla Linuxa. Działa z
systemowymi menedżerami APT, DNF, YUM, Pacman i Zypper. Kod używa biblioteki
standardowej Pythona; Rich jest opcjonalny i poprawia wygląd raportów.

## Podgląd TUI

```text
dinstall — Ubuntu 24.04 (apt)
↑/↓ nawiguj   spacja zaznacz   Enter instaluj   s wyszukaj   q wyjdź

[ ] DHCP stack — DHCP server, client tools, and network diagnostics
[ ] DNS server — BIND name server and DNS query utilities
[x] Network diagnostics — Packet capture, routing, interface, and network tools
[ ] Web server — Nginx, curl, and automatic TLS certificate client
[ ] System monitoring — Interactive system, disk, and network activity monitors

Wybrane zestawy: 1
```

Sterowanie: strzałki lub `j`/`k` poruszają listą, spacja zaznacza zestaw lub
pakiet, Enter rozpoczyna instalację, `s` otwiera wyszukiwarkę, `q` wychodzi.

## Instalacja przez .deb

Pobierz pakiet z sekcji Releases:

```bash
curl -fLO https://github.com/DevLabStudy/dinstall/releases/latest/download/dinstall_latest_all.deb
sudo apt install ./dinstall_latest_all.deb
```

Pakiet jest niezależny od architektury. Wymaga Pythona 3.9 lub nowszego, APT
i `python3-rich`.

## Instalacja przez curl / wget

Na Debianie i Ubuntu skrypt pobiera najnowszy pakiet `.deb` z GitHub Releases.
Na pozostałych dystrybucjach instaluje pliki aplikacji do `~/.local`:

```bash
curl -fsSL https://raw.githubusercontent.com/DevLabStudy/dinstall/main/install.sh | bash
```

albo:

```bash
wget -qO- https://raw.githubusercontent.com/DevLabStudy/dinstall/main/install.sh | bash
```

Przed uruchomieniem potoku pobierz i przejrzyj skrypt instalacyjny, jeśli
chcesz zweryfikować jego działanie.

## Uruchomienie ze źródeł

Python 3.9+ jest jedynym wymaganiem; Rich jest opcjonalny.

```bash
git clone https://github.com/DevLabStudy/dinstall.git
cd dinstall
python3 dinstall.py
```

## CLI

```bash
dinstall                         # menu TUI
dinstall detect                  # dystrybucja i menedżer
dinstall search dhcp             # wyszukiwanie w natywnych repozytoriach
dinstall install curl git        # instalacja pakietów
dinstall info nginx              # szczegóły pakietu
```

Wyszukiwanie zwraca nazwę, krótki opis i informację, czy pakiet jest już
zainstalowany. Menedżery są wywoływane jako listy argumentów, bez shella;
każde polecenie ma limit czasu.

## Zestawy

Definicje znajdują się w `bundles.json`. Każdy zestaw zawiera identyfikator,
opis i listy pakietów dla Debian/Ubuntu, Fedora/RHEL, Arch oraz openSUSE.
Nieznane dystrybucje korzystają z listy `default`.

Instalacja jest wykonywana osobno dla każdego pakietu. Jeśli jeden pakiet
zakończy się błędem, pozostałe są nadal przetwarzane, a na końcu pojawia się
raport zainstalowanych, pominiętych i nieudanych pakietów.

## Budowanie pakietu .deb

Wymagany jest `dpkg-deb`:

```bash
./packaging/build-deb.sh
```

Artefakty pojawią się w `dist/`:

- `dinstall_0.3.0_all.deb` — wersjonowany pakiet,
- `dinstall_latest_all.deb` — stała nazwa dla instalatora.

## Testy

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest -v
```

## Bezpieczeństwo

- Detekcja nie wykonuje zawartości `/etc/os-release`.
- Polecenia systemowe nie używają `shell=True` ani `eval`.
- Hasła nie są przekazywane w argumentach procesu; uprawnienia uzyskuje `sudo`
  lub `pkexec`.
- Instalator nie uruchamia automatycznie pobranych skryptów pakietów poza
  natywnym menedżerem systemowym.
