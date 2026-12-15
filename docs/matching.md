# Matching von Filmwerken: Konzept

> **Stand:** Entwurf zur Abstimmung (Paket 2a, Position 2a.1).
> Nach der Freigabe wird diese Seite zur Dokumentation der umgesetzten
> Kriterien.

Das Matching sucht Werke (`avefi:WorkVariant`), die denselben Film
beschreiben, meist aus verschiedenen Einrichtungen. Die gefundenen Paare
sind Kandidaten für den Merge (Paket 2b). Ein falscher Treffer führt dort zu
einem falschen Zusammenführen. Deshalb gilt: **lieber einen Treffer
auslassen als einen falschen melden.** Gemessen wird das am Goldstandard
(siehe [Evaluierung](#evaluierung)).

## Ausgangslage

Grundlage sind `app/helpers/matching.py` auf `main` und der
Elasticsearch-Snapshot vom 07.12.2026 mit 13.626 Werken aus vier
Einrichtungen.

### So arbeitet der Matcher heute

```mermaid
flowchart TD
    W["Werk"] --> Q{"Datum, Ort und<br/>Director/Editor<br/>im ProductionEvent?"}
    Q -- nein --> N["keine Suche"]
    Q -- ja --> S["Elasticsearch-Abfrage im Lookup-Index"]
    S --> F["Filter: Jahr ± Toleranz"]
    F --> M["muss: Titel als Phrase<br/>und Person und Ort"]
    M --> T{"Treffer ≤ 10?"}
    T -- ja --> R["Kandidaten"]
    T -- nein --> X["alle verworfen"]
```

Gesucht wird nur, wenn ein Werk **alle drei** Angaben hat: Produktionsjahr,
Produktionsort und eine Aktivität vom Typ `Director` oder `Editor`. Ein
Kandidat muss dann im Titel (als Phrase), bei einer dieser Personen und beim
Ort übereinstimmen.

### Wie viele Werke überhaupt verglichen werden

| Einrichtung | Werke | mit Datum | mit Ort | mit Director/Editor | alle drei |
|---|---|---|---|---|---|
| TIB | 5.483 | 98,0 % | 45,3 % | 19,4 % | 8,0 % |
| HDF | 3.720 | 80,4 % | 0,0 % | 5,6 % | 0,0 % |
| FMD | 2.230 | 97,0 % | 100 % | 76,9 % | 75,0 % |
| DK | 2.193 | 100 % | 98,1 % | 92,6 % | 92,1 % |
| **gesamt** | 13.626 | 93,4 % | 50,4 % | 36,8 % | **30,3 %** |

**70 % der Werke werden nie verglichen.** Die Gründe liegen weniger in
fehlenden Daten als in den Kriterien:

- **Regie** ist bei der TIB fast immer als `DirectingActivity` mit dem Typ
  `Creator` erfasst (5.428-mal, `Director` 48-mal). Der Matcher sucht nur
  `Director`.
- **`Editor`** ist im Schema die Redaktion (`WritingActivity`). Der Schnitt
  heißt `FilmEditor` (`EditingActivity`). Gemeint war vermutlich der
  Schnitt, um Dokumentarfilme ohne Regie zu erfassen.
- **Ort:** Ein Teil der Bestände hat keinen Produktionsort; Länder stehen
  dort nur in den Schlagworten. Andere nennen Städte statt Länder.
- **Alternativtitel** des gesuchten Werks werden nicht verwendet (im Code
  auskommentiert).

### Was er findet

Ein vollständiger Lauf über den Snapshot findet 333 Kandidatenpaare zu 383
Werken:

| Art | innerhalb einer Einrichtung | zwischen Einrichtungen |
|---|---|---|
| Teil und Ganzes (`is_part_of`) | 47 | 0 |
| Geschwister (gemeinsamer Elternteil) | 1 | 0 |
| Teil und Ganzes, nur am Titel erkennbar („… Teil 3“) | 20 | 0 |
| übrige | 143 | 122 |

- **Falsche Treffer durch Phrasensuche:** „Das Boot“ ist eine Phrase in „Das
  Boot – Teil 5“. Serien und ihre Folgen werden so zu Kandidaten.
- **Echte Dubletten:** Die 122 Paare zwischen Einrichtungen (alle zwischen
  zwei Beständen) sehen in der Stichprobe richtig aus, oft nur in Groß- und
  Kleinschreibung verschieden. Innerhalb einer Einrichtung gibt es echte
  Doppelerfassungen und Sprachfassungen (deutsch/englisch).
- **Gemeinsame externe Kennungen** (Filmportal, EIDR) kommen zwischen
  Einrichtungen bisher nicht vor, innerhalb einer Einrichtung schon.

## Vorschlag

Der Matcher wird zweistufig: Eine **Kandidatensuche** (Blocking) holt aus
Elasticsearch großzügig mögliche Partner, eine **Bewertung** in Python
entscheidet nach festen, nachvollziehbaren Regeln. Die Bewertung lässt sich
ohne Elasticsearch testen, auch gegen den Goldstandard.

```mermaid
flowchart LR
    W["Werk"] --> B["Kandidatensuche<br/>Titel + Jahr"]
    B --> V{"Ausschluss?<br/>Teil/Ganzes, Geschwister,<br/>andere Teilnummer,<br/>widersprüchliche Kennung,<br/>Trailer gegen Film"}
    V -- ja --> N["kein Treffer"]
    V -- nein --> E["Belege sammeln<br/>Person, Land, Kennung"]
    E --> D{"Titel + Jahr +<br/>mind. ein Beleg?"}
    D -- ja --> T["Treffer mit Begründung"]
    D -- nein --> N
```

### Kandidatensuche (Blocking)

- Nur Werke derselben Kategorie, ohne das Werk selbst.
- **Titel:** Haupt- und Alternativtitel auf beiden Seiten. Verglichen wird
  der **ganze normalisierte Titel**, nicht eine Phrase darin. So passt
  „Das Boot“ nicht mehr zu „Das Boot – Teil 5“.
- **Jahr:** wie bisher über `year_range_from_dtf` mit Toleranz (`~` ± 1,
  `?` ± 5, Einzeljahr ± 1). Hat eine Seite kein Jahr, bleibt sie Kandidat,
  braucht in der Bewertung aber mehr Belege.
- Ort und Person sind **keine** Bedingung mehr für die Suche. Sie zählen in
  der Bewertung.

### Normalisierung

| Feld | Regel |
|---|---|
| Titel | Unicode NFKC, Kleinschreibung, Satzzeichen und Gedankenstriche entfernen, Leerraum zusammenfassen |
| Personen | `Nachname, Vorname` und `Vorname Nachname` gleich behandeln; Komma und Leerraum am Rand entfernen |
| Länder | gleiche Länder über eine Liste zusammenführen (z. B. BRD und Deutschland); Normdaten (GND/TGN) haben Vorrang |
| Kennungen | `same_as` nach Normdatei (GND, Filmportal, EIDR …) und Kennung |

### Bewertung

**Ausschlüsse** (dann nie ein Treffer):

1. Ein Werk ist über `is_part_of` Teil des anderen, oder beide haben
   denselben Elternteil (Geschwister).
2. Die Titel unterscheiden sich nur in einer Teil- oder Folgennummer
   („Teil 3“ / „Teil 5“, „Folge 2“).
3. Beide haben eine Kennung derselben Normdatei (z. B. Filmportal), und die
   Kennungen sind verschieden.
4. Verschiedene Werkarten, die nicht zusammenpassen (`Serial` gegen
   `Analytic`).
5. Nur eines der Werke ist ein Trailer (`has_form` enthält `Trailer`).
   Das betrifft 49 der 265 Kandidatenpaare ohne Teil/Ganzes, etwa
   „Lola rennt“ oder „Das Boot“: Die Deutsche Kinemathek führt Trailer als
   eigene Werke mit dem Titel des Films.

**Belege:**

| Beleg | Bedeutung |
|---|---|
| gleiche externe Kennung am Werk (`same_as`) | stark: allein ausreichend zusammen mit dem Titel |
| gleiche Person in Regie (`DirectingActivity`: `Director`, `Creator`) | stark |
| gleiche Person in Schnitt (`FilmEditor`) oder Kamera | mittel; zählt, wenn keine Regie angegeben ist |
| gleiches Produktionsland | mittel |
| Personen per Normdaten (GND, Filmportal) gleich | wie gleicher Name, aber eindeutiger |

**Entscheidung:** Ein Paar ist ein Treffer, wenn

- der normalisierte Titel übereinstimmt (Haupt- oder Alternativtitel),
- die Jahre sich überschneiden oder bei einer Seite fehlen,
- kein Ausschluss greift und
- **mindestens ein starker Beleg** vorliegt oder **zwei mittlere**. Fehlt
  auf einer Seite das Jahr, sind zwei Belege nötig, darunter ein starker.

Jeder Treffer nennt die Belege, auf denen er beruht. Das erleichtert die
Prüfung im Merge und die Fehlersuche.

Die Gewichte und Schwellen sind Konstanten in `helpers.matching` und werden
gegen den Goldstandard eingestellt.

### Was sich an der Schnittstelle ändert

- `POST /rest/v1/matches` bleibt. Die Antwort enthält zusätzlich je Treffer
  die Belege.
- Die Grenze von zehn Treffern bleibt als Schutz: Ein Werk mit sehr vielen
  Kandidaten (häufige Titel wie „Interview“) wird gemeldet, nicht
  zusammengeführt.

## Evaluierung

- **Goldstandard:** etwa 250 Paare aus dem bestehenden Match-Endpunkt,
  fachlich als Treffer oder Nicht-Treffer bestätigt, dazu ähnliche
  Nicht-Treffer (Serienfolgen, Sprachfassungen, Remakes).
- **Kennzahlen:** Präzision (Ziel: keine falschen Treffer) und Trefferquote,
  getrennt nach Einrichtungspaaren, verglichen mit dem heutigen Matcher.
- **Regressionstests:** Die Paare werden mit den nötigen Werkdaten als
  Testdaten abgelegt. Die Bewertung läuft in der CI ohne Elasticsearch.
- **Bericht:** Ergebnis der Evaluierung als eigenes Dokument (Lieferung laut
  Angebot).

## Performance

Ein voller Lauf des heutigen Matchers über den Snapshot dauert etwa 30
Sekunden. Die neue Kandidatensuche liefert mehr Kandidaten, die Bewertung
läuft in Python. Ziel ist ein voller Lauf in wenigen Minuten. Der Wert wird
mit dem Snapshot gemessen und hier dokumentiert.

## Offene Fragen

1. Sollen `Creator` und `Filmmaker` in `DirectingActivity` als Regie
   zählen?
2. War mit `Editor` die Redaktion gemeint oder der Schnitt (`FilmEditor`)?
3. Reichen für Werke ohne Ort oder ohne Regie Titel, Jahr und eine weitere
   Person (z. B. Kamera)?
4. Sollen Treffer **innerhalb** einer Einrichtung (Doppelerfassungen)
   gemeldet werden oder nur zwischen Einrichtungen?
5. Sind Sprachfassungen (deutsch/englisch) desselben Films ein Treffer oder
   eine Variante (`is_variant_of`)?
6. Werke, deren Exemplare alle `Removed` sind, liegen weiter im
   Lookup-Index. Mitvergleichen oder ausnehmen?
7. Länder zusammenführen: Wie werden BRD, DDR, Deutsches Reich und
   Deutschland behandelt?

## Nächste Schritte

1. Abstimmung dieses Konzepts und der offenen Fragen.
2. Goldstandard übernehmen und als Testdaten ablegen.
3. Umsetzung (2a.2) mit Tests (2a.4), Evaluierung (2a.3), dann diese Seite
   auf den umgesetzten Stand bringen (2a.5).
