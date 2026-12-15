# Merge von Filmwerken: Datenlage und Vorschlag zur Semantik

> **Stand:** Entwurf zur Abstimmung (Paket 2b). Er baut auf dem
> Zwischenstand in `app/helpers/merge.py` (Commit `ed8402e`) auf und soll
> die Merge-Semantik festhalten, bevor die Umsetzung weitergeht.

Der Merge führt zwei Werke (`avefi:WorkVariant`) zusammen, die das Matching
(Paket 2a, Konzept im Entwurf in #4) als dasselbe Werk erkannt hat. Diese
Seite zeigt, welche Felder sich in echten Kandidatenpaaren unterscheiden,
schlägt je Feld eine Regel vor und sammelt die offenen Fragen.

## Datengrundlage

Ausgewertet sind die 265 Kandidatenpaare aus einem vollen Lauf des heutigen
Matchers auf dem Snapshot vom 07.12.2026. Paare aus Teil und Ganzem sowie
Geschwister sind schon herausgenommen. Es bleiben:

- 143 Paare innerhalb einer Einrichtung: 84 bei der Deutschen
  Kinemathek, 55 bei der TIB (meist deutsche und englische Fassung
  desselben Lehrfilms), 4 beim Filmmuseum Düsseldorf,
- 122 Paare über Einrichtungen hinweg, alle zwischen dem Filmmuseum
  Düsseldorf und der Deutschen Kinemathek.

Die Paare sind noch nicht gegen den Goldstandard geprüft. Die Zahlen zeigen,
welche Regeln in den Daten greifen, nicht wie viele Paare wirklich
zusammengehören.

## Was sich in den Paaren unterscheidet

| Feld | über Einrichtungen hinweg (122) | innerhalb einer Einrichtung (143) |
|---|---|---|
| Haupttitel | 108 nur Groß-/Kleinschreibung, 5 nur Satzzeichen, 7 verschieden, 2 gleich | 93 verschieden (meist Übersetzung), 48 gleich |
| Produktionsjahr | 56 gleich, 57 überlappend (z. B. `1973/1974` und `1974`), 9 um ein Jahr verschieden | 122 gleich, 17 überlappend, 4 um ein Jahr verschieden |
| Regie | 119 gleich, 3 überlappend | 89 gleich, 51 beide leer, 3 überlappend |
| Produktionsland | 36 gleich, 82 nur verschieden benannt, 4 überlappend | 135 gleich, 5 überlappend, 3 verschieden |
| Form (`has_form`) | 120 nur bei einem vorhanden | 32 gleich, 30 überlappend, 9 widersprüchlich |
| Genre | 43 nur bei einem, 79 beide leer | 56 gleich, 28 nur bei einem, 2 widersprüchlich |
| Kennungen (`same_as`) | nie dieselbe Kategorie | 58 gemeinsame Kennung, 24 widersprüchlich |
| `type` | 1 verschieden | 3 verschieden |

Die 82 „verschieden benannten“ Länder sind fast alle dasselbe Land:
`Bundesrepublik Deutschland (BRD)` gegen `Deutschland` (67 Paare),
`Deutschland` gegen `Deutschland (Deutsches Reich)` (9), `BRD` gegen
`Bundesrepublik Deutschland (BRD)` (3). Die 24 widersprüchlichen Kennungen
sind bis auf eine EIDR-Kennungen der TIB: deutsche und englische Fassung
haben jeweils eine eigene EIDR-Kennung.

## Vorschlag je Feld

| Feld | Regel |
|---|---|
| `type`, `variant_type` | Müssen gleich sein, sonst kein Merge (so auch im Zwischenstand). |
| Haupttitel | Unterscheiden sich die Titel nur in der Groß-/Kleinschreibung, gewinnt die gemischte Schreibweise. Sonst bleibt der Haupttitel des Zielwerks, der andere wird Alternativtitel; ein `PreferredTitle` geht dabei vor. Das entspricht dem Zwischenstand. |
| Alternativtitel | Vereinigung, Dubletten nach Groß-/Kleinschreibung und Satzzeichen erkennen. |
| Produktionsjahr | Vereinigung der Zeiträume: aus `1973/1974` und `1974` wird `1973/1974`. Liegen die Zeiträume mehr als ein Jahr auseinander, kein automatischer Merge. Unsicherheitszeichen (`~`, `?`) bleiben erhalten, wenn eine Seite sie trägt. |
| Personen je Tätigkeit | Vereinigung je Tätigkeit (Regie, Kamera …). Gleiche Person erkennen zuerst über Normdaten (`same_as`), sonst über den normalisierten Namen. |
| Produktionsland | Gleichheit über Normdaten (GND, TGN) feststellen, nicht über den Namen. Bei verschiedenen Namen für dasselbe Land bleibt der genauere (z. B. `Deutschland (Deutsches Reich)`); welcher das ist, muss eine Vokabularregel festlegen. |
| Form, Genre, Schlagworte | Vereinigung. |
| Kennungen (`same_as`) | Vereinigung. Zwei verschiedene Kennungen derselben Kategorie (z. B. zwei EIDR) sprechen gegen dasselbe Werk: kein Merge, das Paar geht zurück ans Matching. |
| `described_by` | offen, siehe Frage 1 |

Zwei Befunde gehören eher ins Matching als in den Merge: verschiedene
Kennungen derselben Kategorie und `Trailer` auf nur einer Seite
(`has_form`, 49 der 265 Paare). Beides kennzeichnet verschiedene Werke.
Das Matching-Konzept schließt widersprüchliche Kennungen schon aus; der
Trailer kommt dort als Ausschluss dazu.

## Anmerkungen zum Zwischenstand

Beim Lesen von `merge.py` sind mir drei Stellen aufgefallen. Vielleicht
sind sie schon bekannt, weil der Stand ausdrücklich unvollständig ist:

1. In `process_titles` prüft `if pick > 1`. `compare_and_pick` gibt aber
   nur −1, 0 oder 1 zurück, deshalb wird ein Haupttitel in Großbuchstaben
   nie durch die gemischte Schreibweise ersetzt. Gemeint ist vermutlich
   `pick > 0`.
2. `events_merge` gibt nach dem Zusammenführen der Daten eines
   `ProductionEvent` nichts zurück. `incorporate_event` hängt das Ereignis
   deshalb zusätzlich an, und das Werk hat danach zwei
   Produktionsereignisse.
3. Personen und Orte innerhalb eines Ereignisses werden noch nicht
   zusammengeführt. Laut Tabelle betrifft das vor allem die Länder.

## Offene Fragen

1. **Zusammenführen oder verknüpfen:** Werden Werke verschiedener
   Einrichtungen inhaltlich zu einem Datensatz zusammengeführt, oder nur
   über `same_as` verknüpft, während jede Einrichtung ihren Datensatz
   behält? Davon hängt ab, wer in `described_by` steht und wer den
   Datensatz später ändern darf.
2. **Was wird aus dem zweiten Werk?** Bleibt seine PID als Verweis auf das
   Zielwerk bestehen? Die Manifestationen müssen dann umgehängt werden
   (`is_manifestation_of`).
3. **Welches Werk ist das Ziel?** Vorschlag: das ältere, also das mit der
   früher vergebenen PID.
4. **Wer stößt den Merge an?** Automatisch nach dem Matching, oder erst
   nach Bestätigung durch eine der beteiligten Einrichtungen?
5. **Rückgängig machen:** Muss ein Merge umkehrbar sein? Dann muss der
   Ausgangszustand beider Werke gespeichert werden.
6. **Länder:** Welche Bezeichnung gilt, wenn zwei Einrichtungen dasselbe
   Land verschieden benennen?
7. **Sprachfassungen:** Sind die deutsche und die englische Fassung eines
   TIB-Lehrfilms ein Werk (Merge) oder zwei Fassungen (eigene Werke mit
   Verweis)?

## Nächste Schritte

- Fragen klären, danach die Regeln in `merge.py` umsetzen. Für jede Zeile
  der Tabelle oben gibt es einen Test.
- Die Paare des Goldstandards durch den Merge laufen lassen und das
  Ergebnis stichprobenartig mit den Einrichtungen prüfen.
