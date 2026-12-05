# `plain.html`: jednostki, do których można przypisać referencję

`plain.html` z eksportu aktu to tekst ustawy jako zagnieżdżona lista `ul > li`: rozdział
jest elementem listy, jego artykuły elementami listy w nim, ustępy artykułu elementami
kolejnej listy i tak dalej. Ten sam plik jest formatem wejściowym procesów, które budują
z niego ustawę (także podstawowego procesu tworzenia ustawy przez skill), więc sam mówi,
do których jednostek inne dokumenty mogą przypisywać referencje.

## Reguła

* Element `li` z **niepustym** atrybutem `data-name` to jednostka, dla której powstaje
  fragment ustawy, i węzeł drzewa wyboru referencji. Wartość atrybutu jest nazwą
  fragmentu i etykietą w drzewie.
* Brak `data-name` i `data-name=""` (także same spacje) znaczą to samo: jednostka nie
  jest celem referencji i nie ma jej w drzewie, ale **jej treść zostaje w ustawie** i we
  fragmencie najbliższej nazwanej jednostki nad nią.
* Nazwana jednostka wewnątrz nienazwanej wisi w drzewie pod najbliższym nazwanym
  przodkiem, a jeśli go nie ma — na głównym poziomie drzewa.
* Zakres jednostek do referowania wynika wyłącznie z pliku, więc każda jurysdykcja może
  go ustawić inaczej.

```html
<ul>
  <li>Rozdział I
    <ul>
      <li data-name="Art. 1.">Art. 1. Lorem</li>
      <li data-name="Art. 2.">Art. 2. Lorem
        <ul><li>– Lorem ipsum</li></ul>
      </li>
    </ul>
  </li>
</ul>
```

daje drzewo:

```
[ ] Art. 1.
[ ] Art. 2.
```

a „Rozdział I” i tiret zostają w treści ustawy (tiret także we fragmencie „Art. 2.”).

## Co nazywa eksport

`render_plain_html` (`polish_law_toolkit/web/export/single.py`) nazywa domyślnie każdą
jednostkę, którą da się zacytować. Nazwa służy też jako filtr wyszukiwarki, którą zewnętrzny
skrypt buduje z drzewa `ul > li`, więc mówi, jaki to rodzaj jednostki: jest to krok cytatu,
tak jak pisze się go w aktach — `art. 5`, `§ 3`, `ust. 1`, `pkt 2`, `lit. a` — a nie sam
znacznik („1.”, „2)”), po którym ustępu od punktu nie odróżnić. Resztę mówi drzewo: `pkt 2`
wisi pod `ust. 1`, a ten pod `art. 5`. Ustęp wydrukowany bez numeru nazwy nie ma.
Jednostka ponad artykułem (część, księga, tytuł, dział, rozdział, oddział) nazywa się samą
etykietą, tak jak ją wydrukowano: `Dział I`, `Rozdział 3`. Przepisów, które obejmuje, w
nazwie nie ma, bo wymienia je drzewo pod nią.
Tytułu jednostki w nazwie nie ma. Tiret i podwójny tiret nie dostają nazwy: nie mają numeru, więc odwołuje
się do nich przez punkt albo ustęp, w którym stoją, i są treścią tamtej jednostki. Wrzutka
(`<li data-no-marker>`) też nie, bo to słowa między jednostkami. Artykuł zmieniający,
zapisany jako jeden akapit z `<br>`, jest nazwany jako całość; jednostki w nim to linie
akapitu, nie elementy listy, więc nazw nie mają.

Parametr `named` (zbiór `unit_type`, np. `{"article"}`) zawęża nazywanie do wybranych
poziomów; pozostałe jednostki zostają w pliku bez atrybutu.

## Odczyt

`read_references(html)` (`polish_law_toolkit/web/export/references.py`) czyta plik w tym
formacie z powrotem: zwraca drzewo nazwanych jednostek (każda z nazwą, pełną treścią swojego
`li` i nazwanymi dziećmi) i całą treść ustawy. To odniesienie dla procesów po drugiej
stronie pliku; testy obu stron są w `tests/test_export_reference_names.py`.

Atrybut `data-name` nie zmienia treści, którą widzi edytor: edytor, który nie zna atrybutu,
po prostu go pomija, tak jak `data-no-marker`.
