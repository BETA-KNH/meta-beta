# SDK aplikacyjne robotów Beta: projekt

Status: szkic do akceptacji. 2026-12-02.

## Cel i powód

Jeden spójny sposób sterowania robotami Beta, wzorowany na tym, co dobre w
`engineai_robotics_native_sdk`: te same stany ruchu i narzędzia dla każdego
robota, zgodność z ROS 2, praca bez fizycznego robota w symulacji możliwie
wiernie oddającej jego zachowanie, całość w kontenerze budowanym z gita i
prosty deploy.

Wzorem jest idea sterowania EngineAI, nie kopia: u nas ich podejście
działało bez dużych problemów. Największa luka, jaką widzieliśmy: robot miał
dwie maszyny, a SDK obejmowało tylko maszynę sterującą. Elementy takie jak
wizja działały na drugiej i trzeba je było dodawać tam ręcznie. Beta jest
projektowana jako **jeden system na jednej maszynie**.

## Cele

* SDK obejmuje całą aplikację robota: sterowanie, wizję, dźwięk, interfejs.
  Nic nie jest doinstalowywane na robocie ręcznie; wszystko idzie z repo przez
  deploy.

* Jedno repo obsługujące wiele robotów (na start Beta 2, potem Beta).
* Kontener na maszynie deweloperskiej; na robocie zwykłe programy.
* Ten sam kod w symulacji (x86) i na robocie (ARM); różni się backend sprzętu.
* Jedna komenda na: środowisko, build, symulację, deploy, powrót do poprzedniej wersji.
* Dodanie robota to głównie nowy katalog z konfiguracją i modelem.

## Poza zakresem (na teraz)

* Kontenery na robocie.
* Chodzenie, trening RL.
* Opieranie się na `servo-sensei`.
* Kopiowanie rdzenia EngineAI: jego `core/` to nagłówki i gotowe biblioteki
  `.so`, więc piszemy własny. Przejmujemy pomysły.

## Jedna maszyna: moduły i zasoby (propozycja)

Aplikacja robota to zestaw modułów (np. sterowanie, wizja, dźwięk, interfejs),
każdy jako osobny proces z własną usługą systemd, komunikujący się przez ROS 2.
`robot.yaml` wymienia moduły robota, a jedno wydanie zawiera je wszystkie.

Skoro wszystko dzieli jeden procesor, sterowanie musi być chronione przed
resztą:

* pętla sterowania dostaje zarezerwowany rdzeń i priorytet czasu
  rzeczywistego; pozostałe moduły działają na innych rdzeniach z limitami
  pamięci (ustawienia systemd w `robot.yaml`),
* awaria lub przeciążenie modułu (np. wizji) nie zatrzymuje sterowania, a
  nadzorca restartuje sam moduł,
* czas pętli jest mierzony i raportowany.

Do sprawdzenia na CM5: czy zwykły kernel wystarcza, czy potrzebny PREEMPT_RT, i
ile wizji mieści się obok sterowania (ewentualnie akcelerator).

## Rozważane warianty uruchamiania

| Wariant | Plusy | Minusy |
|---|---|---|
| **A. Kontener tylko na maszynie dev, na robocie pliki** (wybrany) | prosty, bez narzutu na robocie | wersjonowanie i rollback trzeba zrobić samemu |
| B. Kontener także na robocie | to samo środowisko, wersje obrazów | runtime w OS, miejsce, dostęp do sprzętu i czas rzeczywisty |
| C. Aplikacja w obrazie OS | atomowo przez RAUC | każda zmiana to build i restart |

Wybór A: Twój.

## Podział odpowiedzialności

| Repo | Zawiera | Zmienia się |
|---|---|---|
| `meta-beta` (jest) | OS, platformy, roboty od strony systemu, SDK z kompilatorem i bibliotekami, usługa uruchamiająca aplikację | rzadko |
| nowe repo aplikacji (robocza nazwa `beta-robot-sdk`) | sterowanie, symulacja, konfiguracje robotów, kontener, deploy | często |
| `st-servo-driver` | sterownik serw magistralowych | rzadko |

Osobne repo aplikacji: Twoja decyzja. Nazwa: moja propozycja.

## Układ repo aplikacji (propozycja)

```
core/        maszyna stanów, interfejs runnera, dane robota, bezpieczeństwo
runners/     idle, passive, stand, odtwarzanie ruchu
backends/    sim (MuJoCo), st_servo (st-servo-driver)
bridge/      ROS 2
modules/     wizja, dźwięk, interfejs: osobne procesy
robots/
  beta2/     robot.yaml, tasks.yaml, params/, model/
  beta/      to samo dla Bety
docker/      Dockerfile środowiska dev
tools/       env, build, sim, deploy, rollback, wirtualny gamepad
tests/
```

Zasada wielu robotów: `core`, `runners` i `bridge` nie znają nazw robotów.
Liczba stawów, ich mapowanie na serwa, limity, stany i parametry pochodzą z
`robots/<nazwa>/`. Kod specyficzny dla robota jest runnerem lub backendem
wskazanym w jego konfiguracji.

## Interfejsy (propozycje)

* **Stan stawu:** pozycja, prędkość, obciążenie, temperatura, napięcie oraz
  znacznik, czy odczyt jest świeży.
* **Komenda stawu:** pozycja docelowa, limit prędkości, limit momentu,
  włączenie napędu. Backend deklaruje możliwości, więc robot z napędami
  momentowymi może później dodać sztywność, tłumienie i moment.
* **Runner:** przygotowanie, krok o stałym okresie, zakończenie.
* **Stany:** `tasks.yaml` z dozwolonymi przejściami; z każdego stanu można
  przejść do stanu bezpiecznego. Co on robi (zwalnia czy trzyma pozycję),
  określa robot, bo wyłączenie momentu w humanoidzie oznacza upadek.
* **Bezpieczeństwo:** brak świeżych odczytów, przekroczona temperatura lub
  napięcie albo martwy proces sterujący prowadzą do stanu bezpiecznego.

## Symulacja

MuJoCo za tym samym interfejsem backendu. Backend symulacji modeluje serwo:
opóźnienie magistrali, maksymalną prędkość i moment, luz, rozdzielczość
enkodera. Wartości są na początku przyjęte; wierność wymaga pomiarów na
prawdziwych serwach i modelu mechanicznego robota. Do tego czasu symulacja
sprawdza logikę, nie zachowanie fizyczne.

## Deploy

`tools/deploy <robot> <adres>` buduje w kontenerze dla ARM i kopiuje do
`/home/beta-app/releases/<data>-<commit>/`, po czym przełącza dowiązanie
`current`. `tools/rollback` przełącza je z powrotem. Usługa systemd z obrazu
uruchamia `current`. Każde wydanie zapisuje wymaganą wersję OS i robota;
niezgodne jest odrzucane. Działa przez hotspot bez internetu.

## Kontener

Obraz budowany z `docker/` w repo: instalator SDK z `meta-beta` dla danego
robota, MuJoCo i ROS 2 na x86. Skąd pobierać instalator SDK (2,8 GB), jest do
ustalenia; na start z lokalnego katalogu buildu.

## Etapy

1. Działające SDK z `meta-beta` (C++, ROS 2, YARP, Qt; `tools/sdk-check`).
2. Repo, kontener, build x86 i ARM, przykładowy program, deploy i rollback.
3. Rdzeń: stany, runnery, bezpieczeństwo, moduły i nadzorca, backend zastępczy; testy bez sprzętu.
4. Naprawa `st-servo-driver` i symulowana magistrala.
5. MuJoCo z modelem zastępczym, wirtualny gamepad, most ROS 2.
6. Model Beta 2, pomiary serw, test na robocie.

Etapy 1-5 nie wymagają robota. Pierwszy sprawdzian: ze świeżego klonu
zbudować kontener, w symulacji przejść `idle -> passive -> stand`, ten sam kod
zbudować dla ARM.

## Otwarte (potrzebne od Ciebie)

* Model Beta 2 i Bety: CAD z masami, URDF/MJCF, liczba i układ stawów.
* Rodzaj napędów w każdym robocie (zakładam ST3215/ST3025).
* Zgoda na pracę w `st-servo-driver`.

## Zostawione wykonawcy

C++17 dla rdzenia i backendów, Python dla narzędzi; format konfiguracji YAML;
wybór wirtualnego gamepada; szczegóły mostu ROS 2.
