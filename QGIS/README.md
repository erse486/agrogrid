# AgroGrid do QGIS 0.1.0

AgroGrid dzieli zaznaczone pole za pomocą kwadratowej siatki. Panel boczny pozwala ustawić powierzchnię komórki w hektarach, obrót od 0 do 180° oraz przesunięcie wzdłuż obu osi siatki. Siatkę można również przeciągać myszą na mapie. Komórki są przycinane do granicy pola, więc strefy przy krawędzi mogą mieć mniejszą powierzchnię.

## Instalacja

1. Pobierz [agrogrid-qgis-0.1.0.zip](dist/agrogrid-qgis-0.1.0.zip).
2. W QGIS otwórz **Wtyczki → Zarządzanie wtyczkami → Zainstaluj z ZIP**.
3. Wskaż pobrany ZIP i kliknij **Zainstaluj wtyczkę**. Włącz **AgroGrid QGIS**, jeśli jest wyłączona.
4. Kliknij zieloną ikonę AgroGrid na górnym pasku. Panel można też otworzyć przez menu **Wektor → AgroGrid**.

## Pierwszy podział

1. Wybierz warstwę pól i zaznacz dokładnie jeden poligon narzędziem zaznaczania QGIS.
2. W panelu AgroGrid wybierz tę warstwę i kliknij **Wczytaj zaznaczone pole**.
3. Włącz tryb edycji ołówkiem QGIS albo przyciskiem **Włącz tryb edycji** w panelu.
4. Ustaw **Powierzchnię komórki**, np. 1 ha, i **Kąt**. Suwaki X i Y przesuwają siatkę względem jej osi. Przesunięcie 100% odpowiada szerokości jednej komórki.
5. Aby przeciągać siatkę, włącz **Przesuwaj siatkę na mapie** i przeciągnij lewym przyciskiem myszy. Wyłącz ten przycisk, aby wrócić do wcześniejszego narzędzia mapy.
6. Kliknij **Podgląd podziału**, aby sprawdzić liczbę stref i ich powierzchnie.
7. Wybierz sposób zapisu opisany poniżej.

## Zapis w tej samej warstwie

**Zapisz w tej warstwie** dodaje podział do bieżącej sesji edycji. Największy fragment zachowuje identyfikator oryginalnego pola. Pozostałe fragmenty otrzymują nowe identyfikatory i atrybuty przygotowane według ustawień warstwy, w tym wartości domyślnych i ograniczeń unikalności.

Następnie kliknij standardową **dyskietkę zapisu edycji warstwy w QGIS**, aby utrwalić zmiany na dysku. W trakcie sesji edycji **Edycja → Cofnij** cofa cały podział jednym krokiem. Zapis edycji QGIS obejmuje wszystkie oczekujące zmiany tej warstwy.

## Zapis jako nowa warstwa

**Zapisz jako nową warstwę…** otwiera okno wyboru pliku GeoPackage `.gpkg`. Wybierz nową nazwę pliku. AgroGrid zapisuje podział, sprawdza jego geometrię i dodaje gotową warstwę do projektu. Nowa warstwa zawiera strefy wybranego pola i jego atrybuty.

## Zgodność i sprawdzenie

Wersja 0.1.0 ma polski interfejs. Obsługuje pojedynczo zaznaczone pola z warstw Polygon i MultiPolygon 2D. Przed podziałem geometria musi być poprawna. Limit obliczeń wynosi 4096 komórek w prostokącie obejmującym pole. Wybrany obrys i układ współrzędnych warstwy są używane podczas zapisu. Powierzchnia docelowa siatki jest liczona w lokalnym układzie metrycznym UTM lub UPS.

Podczas obracania i przesuwania rysowany jest szybki podgląd siatki. Dokładne przecięcia i sprawdzenie pokrycia pola są wykonywane przy podglądzie oraz zapisie. Na bardzo złożonych obrysach ten etap może potrwać.

Testy wykonano na **Windows i QGIS 4.2.2** z użyciem rzeczywistych warstw i panelu Qt. Sprawdzono 48 wariantów geometrii i cofania, układy EPSG:4326, EPSG:2180 i EPSG:3857, wycofanie nieudanego podziału, wartości domyślne i unikalne, zapis i odczyt GeoPackage oraz otwarcie i zamknięcie wtyczki. Interakcję panelu i mapy sprawdzono automatycznie w trybie offscreen. Ręczna próba w sesji użytkownika jest kolejnym krokiem.

Metadane dopuszczają QGIS 3.34–4.x. Zgodność z QGIS 3.x wymaga próby na tej wersji.

## Kod i budowanie

Kod wtyczki jest w katalogu `agrogrid_qgis`. Uruchom `python pack.py`, aby zbudować ZIP. Test `tests/test_plugin.py` wymaga interpretera Python z instalacji QGIS. Paczka do QGIS jest rozwijana osobno od wydań AgroGrid dla QField.
