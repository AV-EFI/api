# Frontend-Suche: Bestandsaufnahme und Vorschlag

> **Stand:** Entwurf (Paket 2c, Suche mit begrenztem Aufwand). Er dient als
> Grundlage für das Gespräch mit der Metadatengruppe im Januar. Die
> Änderungen in diesem Branch betreffen nur, wie die Suchanfrage gebaut
> wird, und einen neuen Analyzer für den Suchindex.

Die Suche hinter `POST /rest/v1/frontend/search` übersetzt Anfragen von
instantsearch.js in Elasticsearch-Abfragen auf den Index
`21.11155-denormalised-work` (`app/helpers/frontend_search.py`). Diese
Seite beschreibt, wie sie heute arbeitet, was dabei auffällt und was der
Branch ändert.

Grundlage ist der Elasticsearch-Snapshot vom 07.12.2026 mit 12.742 Werken
im Suchindex, lokal ausgewertet.

## So arbeitet die Suche heute

```mermaid
flowchart TD
    Q["Suchtext"] --> A{"in Anführungszeichen?"}
    A -- ja --> P["Phrase in allen Suchfeldern"]
    A -- nein --> O["ODER"]
    O --> C["combined_fields:<br/>alle Wörter, exakt, Gewicht 2"]
    O --> F["multi_match unscharf:<br/>90 % der Wörter, Tippfehler erlaubt"]
    C --> R["Treffer nach Relevanz"]
    F --> R
    P --> R
```

Durchsucht werden Haupt- und Alternativtitel, Titel der übergeordneten
Werke, Personen (`creators`), Schlagworte, Jahre und Produktion.

## Befunde

1. **Jahreszahlen werden unscharf verglichen.** „1960“ passt mit einem
   Tippfehler auf „1965“ oder „1966“. Bei „Hamburg 1960“ kommen 4.048
   Treffer, oben stehen Filme von 1965 und 1966. Einen Hamburg-Film von
   1960 gibt es im Snapshot nicht.
2. **Bei zwei Wörtern reicht eines.** 90 % von zwei Wörtern sind
   abgerundet ein Wort. „Das Boot“ ergibt 1.332 Treffer, „Metropolis 1927“
   1.715; auf Platz 1 steht dort „Privataufnahmen 1926 - 1927“, Metropolis
   (im Snapshot 1925/1926 datiert) auf Platz 2.
3. **Titel übergeordneter Werke werden nie gefunden.** Das Feld
   `parents.has_record.has_primary_title.has_name` liegt in einem
   `nested`-Dokument. Eine normale `multi_match`-Abfrage erreicht es nicht:
   „Emden geht nach USA“ findet darüber 0 Werke, mit einer
   `nested`-Abfrage 4. Betroffen sind die 164 Werke mit Elternteil.
4. **Umlaute in Umschrift.** Der Index nutzt den Standard-Analyzer.
   „München“ steht in 23 Titeln, „Muenchen“ und „Munchen“ in keinem. Die
   unscharfe Suche fängt einen Teil davon ab (siehe Messung).
5. **Sortierung.** `SearchAdapter.sorting` ist definiert, wird aber
   nirgends benutzt. Bei gleicher Relevanz ist die Reihenfolge nicht
   festgelegt.
6. **Suche nach PID.** Eine PID oder ihr Suffix findet nichts, weil
   `handle` kein Suchfeld ist.
7. **Antwortzeit.** Die vielen Treffer der unscharfen Suche kosten Zeit:
   im Median rund 370 ms je Anfrage, lokal gemessen (siehe Messung).

## Was der Branch ändert

```mermaid
flowchart TD
    Q["Suchtext"] --> A{"in Anführungszeichen?"}
    A -- ja --> P["Phrase in allen Suchfeldern"]
    A -- nein --> Y["Jahreszahlen<br/>(1800–2099) herauslösen"]
    Y --> M["muss eines davon erfüllen"]
    M --> C["combined_fields:<br/>ganzer Text, alle Wörter, exakt"]
    M --> F["multi_match unscharf:<br/>Text ohne Jahre,<br/>bis 3 Wörter alle, sonst 80 %"]
    M --> N["nested: Titel der<br/>übergeordneten Werke"]
    Y --> B["hebt an, muss nicht"]
    B --> T["Haupttitel genau gleich"]
    B --> PH["Haupttitel als Phrase"]
    B --> J["Jahr im Produktionszeitraum"]
```

- **Jahre:** Vierstellige Jahreszahlen fließen nicht in die unscharfe Suche
  ein. Sie heben Werke an, deren Produktionszeitraum
  (`production_in_year`, mit Unsicherheit) das Jahr enthält. Besteht der
  Suchtext nur aus einem Jahr, findet die Suche Werke mit diesem Jahr im
  Produktionszeitraum oder im Text. Zeiträume wie „1961-1966“ bleiben
  Text.
- **Wörter:** Bis zu drei Wörter müssen alle passen (Tippfehler erlaubt),
  bei mehr Wörtern 80 %.
- **Übergeordnete Werke:** eigene `nested`-Abfrage mit dem bisherigen
  Gewicht 1,5.
- **Titel:** Stimmt der Suchtext mit dem Haupttitel überein (ohne Beachtung
  der Groß-/Kleinschreibung) oder kommt er darin als Phrase vor, steigt das
  Werk nach oben.
- **Anführungszeichen:** werden vor der Phrasensuche entfernt (bisher
  wurden sie mitgeschickt, was der Analyzer zufällig ausglich).
- **Analyzer:** Der Suchindex bekommt einen Standard-Analyzer mit
  `german_normalization` und `asciifolding`. „Muenchen“, „Munchen“ und
  „München“ finden dann dieselben Werke. Das wirkt erst, wenn der Suchindex
  neu aufgebaut wird (`rebuild_denormalised_index`). Der Index fürs
  Matching bleibt unverändert.

## Messung

`scripts/evaluate_search.py` zieht eine feste Zufallsstichprobe von 400
Werken (Seed 20261215) und sucht jedes Werk mit Anfragen, die aus seinen
Daten gebildet sind. Gezählt wird, auf welchem Platz das Werk landet.

| Variante | Beispiel |
|---|---|
| `title` | Haupttitel |
| `quoted_title` | Haupttitel in Anführungszeichen |
| `title_year` | Titel und erstes Jahr |
| `title_creator` | Titel und Nachname der ersten Person |
| `transcribed_umlauts` | ä → ae usw. (nur Titel mit Umlaut) |
| `plain` | klein, ohne Akzente und Satzzeichen |
| `typo` | zwei Buchstaben in einem langen Wort vertauscht |
| `first_two_words` | nur die ersten zwei Wörter (Titel ab vier Wörtern) |

Jede Zelle nennt drei Werte: heute / Vorschlag / Vorschlag mit neuem
Analyzer (gemessen auf einer lokalen Kopie des Index mit diesem
Analyzer).

| Variante | Anfragen | Platz 1 in % | unter den ersten 10 in % | Treffer im Median |
|---|---|---|---|---|
| `title` | 400 | 97,5 / 98,0 / 98,0 | 100,0 / 100,0 / 100,0 | 2 / 2 / 2 |
| `quoted_title` | 400 | 100,0 / 100,0 / 100,0 | 100,0 / 100,0 / 100,0 | 1 / 1 / 1 |
| `title_year` | 400 | 98,8 / 99,2 / 99,2 | 100,0 / 100,0 / 100,0 | 1 / 2 / 2 |
| `title_creator` | 385 | 99,5 / 99,2 / 99,2 | 100,0 / 100,0 / 100,0 | 1 / 1 / 1 |
| `transcribed_umlauts` | 139 | 95,7 / 95,7 / 97,8 | 99,3 / 98,6 / 100,0 | 1 / 1 / 1 |
| `plain` | 302 | 98,0 / 98,7 / 98,7 | 99,7 / 100,0 / 100,0 | 1 / 1 / 1 |
| `typo` | 389 | 97,7 / 97,7 / 97,7 | 100,0 / 100,0 / 100,0 | 1 / 1 / 1 |
| `first_two_words` | 327 | 56,0 / 59,9 / 59,6 | 90,2 / 92,0 / 92,0 | 273 / 4 / 4 |

Über alle 2.742 Anfragen:

| | heute | Vorschlag | mit Analyzer |
|---|---|---|---|
| Anfragen mit mehr als 100 Treffern | 265 (9,7 %) | 31 (1,1 %) | 33 (1,2 %) |
| Treffer im Mittel | 153 | 6 | 7 |
| Antwortzeit im Median | 366 ms | 100 ms | 99 ms |
| Antwortzeit, 90 % der Anfragen unter | 710 ms | 169 ms | 174 ms |

Die Zeiten sind lokal gemessen, ohne Anfragen in Anführungszeichen, je
Durchlauf allein auf dem Rechner. Sie taugen zum Vergleich, nicht als
Angabe für den Betrieb.

Die Stichprobe besteht aus Titeln, die im Index stehen. Deshalb findet
schon die heutige Suche fast jedes Werk auf Platz 1. Der Unterschied liegt
in der Zahl der Treffer, der Antwortzeit und bei Jahren, Umschrift und
übergeordneten Werken. Ohne den neuen Analyzer verliert der Vorschlag bei
`title_creator` und `transcribed_umlauts` je eine Anfrage, weil jetzt alle
Wörter passen müssen; mit Analyzer ist die Umschrift vollständig
abgedeckt. Die meisten verbleibenden Fehlplatzierungen sind Werke mit
gleichlautendem Titel, etwa „Ödenwaldstetten“ oder „Stadtmodelle“, die
doppelt im Index stehen. Das ist eine Frage für den Merge (Paket 2b),
nicht für die Suche.

Einzelne Anfragen:

| Anfrage | heute | Vorschlag |
|---|---|---|
| Metropolis 1927 | 1.715 Treffer, Metropolis auf Platz 2 | 5 Treffer, Metropolis auf Platz 1 |
| Das Boot | 1.332 | 9 |
| Hamburg 1960 | 4.048, oben 1965 und 1966 | 58 |
| Fritz Lang | 251 | 19 |
| Muenchen (Titel) | 0 | 23 (mit neuem Analyzer) |

Nachrechnen lässt sich das mit einer lokalen Kopie des Index:

```sh
ES_HOST=localhost python -m scripts.evaluate_search --sample 400
```

## Fragen an die Metadatengruppe

1. **Suchfälle:** Wie oft suchen Nutzerinnen ein bekanntes Werk, wie oft
   thematisch („Hamburg 1960“, „Werbefilm“)? Davon hängt ab, wie streng die
   Wortregel sein soll.
2. **Felder und Gewichte:** Sollen Darsteller (`castmembers`), Orte oder
   Angaben aus Manifestationen und Exemplaren (z. B. Signaturen)
   durchsuchbar sein?
3. **Sortierung:** Welche Sortierungen braucht das Frontend? Dann kann
   `sorting` angebunden werden.
4. **PID-Suche:** Soll eine eingegebene PID direkt zum Werk führen?
5. **Dubletten:** Sollen gleichlautende Werke in der Trefferliste
   zusammengefasst werden, solange sie nicht zusammengeführt sind?
