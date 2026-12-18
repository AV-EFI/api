# Matching von Filmwerken: Konzept

> **Stand:** Entwurf zur Abstimmung (Paket 2a, Position 2a.1), mit den
> Antworten der Metadatengruppe vom 17.12.2026 (Fragen 1 bis 3 und 5 bis 7,
> siehe [Offene Fragen](#offene-fragen)). Nach der Freigabe wird diese Seite
> zur Dokumentation der umgesetzten Kriterien.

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

Zählt man `Creator` und `Filmmaker` als Regie, wie die Metadatengruppe am
17.12.2026 beschlossen hat, und lässt `Editor` weg, steigt der Anteil mit
allen drei Angaben von 30,3 % auf **44,6 %** (TIB von 8,0 % auf 43,5 %; DK
und FMD unverändert). Die HDF bleibt bei 0 %, weil ihr der Produktionsort
fehlt (gezählt mit `abdeckung.py` auf demselben Snapshot).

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
    V -- nein --> E["Kriterien prüfen<br/>Regie, Ort"]
    E --> D{"Titel + Jahr +<br/>Regie + Ort?"}
    D -- ja --> T["Treffer mit Begründung"]
    D -- nein --> N
```

Die Kriterien bleiben dieselben wie heute: Titel, Jahr, Regie und Ort.
Alternative Kombinationen (etwa Titel, Jahr und Kamera) gibt es vorerst
nicht (Metadatengruppe, 17.12.2026). Was sich ändert, ist, **wie** die
Kriterien verglichen werden: ganzer Titel statt Phrase, Regie einschließlich
`Creator` und `Filmmaker`, Orte über Äquivalenzlisten, dazu feste
Ausschlüsse.

### Kandidatensuche (Blocking)

- Nur Werke derselben Kategorie, ohne das Werk selbst.
- **Titel:** Haupt- und Alternativtitel auf beiden Seiten. Verglichen wird
  der **ganze normalisierte Titel**, nicht eine Phrase darin. So passt
  „Das Boot“ nicht mehr zu „Das Boot – Teil 5“.
- **Jahr:** wie bisher über `year_range_from_dtf` mit Toleranz (`~` ± 1,
  `?` ± 5, Einzeljahr ± 1). Beide Seiten brauchen ein Jahr.
- Ort und Person sind **keine** Bedingung mehr für die Suche, sondern
  werden in der Bewertung geprüft. So kann jeder Treffer sagen, woran er
  hängt, und jede Ablehnung, was gefehlt hat.
- **Entfernte Exemplare:** Werke, deren Exemplare alle `Removed` sind,
  werden mitverglichen, weil ihnen später neue Exemplare zugeordnet werden
  können (Metadatengruppe, 17.12.2026).

### Normalisierung

| Feld | Regel |
|---|---|
| Titel | Unicode NFKC, Kleinschreibung, Satzzeichen und Gedankenstriche entfernen, Leerraum zusammenfassen; dazu die Regeln unten |
| Personen | `Nachname, Vorname` und `Vorname Nachname` gleich behandeln; Komma und Leerraum am Rand entfernen |
| Orte | gleicher Name nach Normalisierung, gleiche Normdatenkennung (GND, TGN, Wikidata) oder gleich nach einer Äquivalenzliste aus einer vertrauenswürdigen Quelle; siehe unten |
| Kennungen | `same_as` nach Normdatei (GND, Filmportal, EIDR …) und Kennung |

Für den Titel kommen vier Regeln dazu. Sie stammen aus einem Versuch mit
Titel-Embeddings (siehe [Warum keine Vektorsuche](#warum-keine-vektorsuche)):
Die echten Dubletten, die nur dort auftauchten, waren fast alle
Schreibvarianten.

1. **Umlaute und Akzente vereinheitlichen:** `ß` → `ss`, `ä`/`ae` → `a`,
   `ö`/`oe` → `o`, `ü`/`ue` → `u`, Akzente weglassen (wie
   `german_normalization` und `asciifolding` in Elasticsearch). Beispiel:
   „Schloß Vogelöd“ und „Schloss Vogelöd“.
2. **Artikel am Anfang weglassen:** der, die, das, ein, eine, the, a, an,
   le, la, les, il, el. Beispiel: „Stunde Null“ und „DIE STUNDE NULL“.
3. **Haupttitel ohne Untertitel:** Steht der ganze Titel der einen Seite
   vor `: `, ` - ` oder `. ` im Titel der anderen, ist das Paar ebenfalls
   Kandidat. Beispiel: „Schloß Vogelöd“ und „Schloss Vogelöd - Die
   Enthüllung eines Geheimnisses“. Das gilt nicht, wenn der Rest eine Teil-
   oder Folgennummer enthält (Ausschluss 2), sonst passte „Das Boot“ wieder
   zu „Das Boot – Teil 5“. Vorsicht ist geboten, weil so auch Serie und
   Folge zusammenkommen („Charité“ und „Charité: Wundermittel“); dort
   greift Ausschluss 4.
4. **Kleine Schreibfehler:** Weichen die normalisierten Titel nur um einen
   Buchstaben je langem Wort ab (ab sechs Buchstaben), ist das Paar
   Kandidat, wenn die Jahre passen. Beispiel: „Badakshan“ und
   „Badakhshan“.

**Orte.** Die Metadatengruppe hat am 17.12.2026 keine abschließende Regel
festgelegt. Als erster Ansatz werden **Äquivalenzlisten aus
vertrauenswürdigen Quellen** erprobt. Dabei gilt:

- Historische Bezeichnungen (Deutsches Reich, BRD, DDR, Deutschland) werden
  nicht pauschal gleichgesetzt. Die Liste sagt, was gleich ist, nicht eine
  Annahme im Code.
- Unterschiedlich genaue Angaben (Stadt gegen Land) gelten vorerst **nicht**
  als Übereinstimmung. Gerade Amateurfilme mit lokalem Bezug würden sonst zu
  leicht zusammengeführt.
- Ob GND, TGN und Wikidata Ortstypen und Zugehörigkeit (Stadt liegt in Land)
  zuverlässig liefern, wird mit dem Snapshot geprüft und hier
  nachgetragen.

### Bewertung

**Ausschlüsse** (dann nie ein Treffer):

1. Ein Werk ist über `is_part_of` Teil des anderen, oder beide haben
   denselben Elternteil (Geschwister).

   Die besondere Behandlung von Serien, Teil/Ganzes und Sprachfassungen
   liegt laut Metadatengruppe (17.12.2026) vorerst außerhalb der
   Weiterentwicklung. Wir lesen das so: Das Matching verknüpft solche Werke
   nicht als Teil oder Fassung, meldet sie aber auch nicht als Dubletten.
   Deshalb bleiben die Ausschlüsse 1 und 2. Diese Lesart ist zur
   Bestätigung offen (Frage 8).
2. Die Titel unterscheiden sich in einer Teil- oder Folgennummer
   („Teil 3“ / „Teil 5“, „Folge 2“), oder nur einer hat eine.
3. Beide haben eine Kennung derselben Normdatei (z. B. Filmportal), und die
   Kennungen sind verschieden.
4. Verschiedene Werkarten, die nicht zusammenpassen (`Serial` gegen
   `Analytic`).
5. Nur eines der Werke ist ein Trailer (`has_form` enthält `Trailer`).
   Das betrifft 49 der 265 Kandidatenpaare ohne Teil/Ganzes, etwa
   „Lola rennt“ oder „Das Boot“: Die Deutsche Kinemathek führt Trailer als
   eigene Werke mit dem Titel des Films.

**Kriterien:**

| Kriterium | Regel |
|---|---|
| Regie | gleiche Person in `DirectingActivity` mit dem Typ `Director`, `Creator` oder `Filmmaker`; alle drei gelten als Regie (Metadatengruppe, 17.12.2026) |
| Ort | gleicher Ort im `ProductionEvent` nach den Regeln unter [Normalisierung](#normalisierung) |
| Personen per Normdaten (GND, Filmportal) gleich | wie gleicher Name, aber eindeutiger |

`Editor` (Redaktion) zählt nicht mehr; er stammt aus einer älteren
Matching-Logik und wird durch `Creator` ersetzt. Schnitt (`FilmEditor`) und
Kamera sind kein Kriterium.

Eine **gleiche externe Kennung** am Werk (`same_as`, etwa Filmportal) wird
im Treffer als Begründung genannt, ersetzt aber weder Regie noch Ort. Ob sie
das tun soll, ist offen (Frage 9). Zwischen Einrichtungen kommt sie im
Snapshot bisher nicht vor.

**Entscheidung:** Ein Paar ist ein Treffer, wenn

- der normalisierte Titel übereinstimmt (Haupt- oder Alternativtitel)
  oder nach Regel 3 oder 4 passt,
- beide ein Jahr haben und die Jahre sich überschneiden,
- eine Person der Regie auf beiden Seiten vorkommt,
- der Ort übereinstimmt und
- kein Ausschluss greift.

Jeder Treffer nennt, worauf er beruht, jede Ablehnung, was gefehlt hat
oder welcher Ausschluss gegriffen hat. Das erleichtert die Prüfung im Merge
und die Fehlersuche.

**Folge:** Werke ohne Ort oder ohne Regie werden weiterhin nicht gefunden.
Das betrifft vor allem die HDF, der der Produktionsort durchgehend fehlt.
Das ist so gewollt („lieber auslassen“) und lässt sich später über
Datenanreicherung oder eine manuelle Prüfung ähnlicher Werke im
Redaktionssystem angehen, wie es die Metadatengruppe als Perspektive
genannt hat.

### Was sich an der Schnittstelle ändert

- `POST /rest/v1/matches` bleibt. Die Antwort enthält zusätzlich je Treffer
  die Begründung (Titelregel, Regie, Ort, gegebenenfalls Kennung).
- Die Grenze von zehn Treffern bleibt als Schutz: Ein Werk mit sehr vielen
  Kandidaten (häufige Titel wie „Interview“) wird gemeldet, nicht
  zusammengeführt.

### Warum keine Vektorsuche

Am 15.12. habe ich lokal getestet, ob ein Vektorvergleich der Titel
zusätzliche Kandidaten bringt. Ein mehrsprachiges Modell
(`paraphrase-multilingual-MiniLM-L12-v2`) hat die 20.391 Haupt- und
Alternativtitel der 13.626 Werke eingebettet, gesucht wurden ähnliche
Titel. Der Aufwand ist gering (gut 30 s für die Embeddings, 3 s für die
Suche), der Nutzen auch:

- Ab einer Ähnlichkeit von 0,85 entstehen 24.681 Paare, 24.413 davon
  findet der heutige Matcher nicht. Von diesen scheitern 17.580 an den
  Ausschlüssen oben, meist am Jahr.
- Unter den Paaren mit deutlich anderem Wortlaut, die nach Jahr und Regie
  plausibel aussehen (88 ab 0,80), sind nach Durchsicht nur etwa fünf echte
  Dubletten. Der Rest sind Folgen und Teile einer Reihe, also genau die
  Fälle, die das Matching vermeiden soll.
- Die echten Zusatzfunde sind Schreibvarianten. Sie decken die Regeln 1 bis
  4 oben ab.
- Übersetzungen (deutsche und englische Titel der TIB) erreichen im Median
  nur 0,81 und gehen im Rauschen unter. Nach den getrennten EIDR-Kennungen
  sind es ohnehin eigene Werke.

Vektoren kommen deshalb nicht ins Matching. Für eine thematische Suche
(Paket 2c) kann das anders aussehen.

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

Beantwortet von der Metadatengruppe am 17.12.2026 (übermittelt von Jasper
Stratil, eingearbeitet oben):

1. ~~Sollen `Creator` und `Filmmaker` als Regie zählen?~~ Ja, sie sind der
   Regie gleichgestellt.
2. ~~War mit `Editor` die Redaktion oder der Schnitt gemeint?~~ Weder noch:
   `Editor` wird durch `Creator` ersetzt, `FilmEditor` ist kein Kriterium.
3. ~~Reichen Titel, Jahr und eine weitere Person (z. B. Kamera)?~~ Nein,
   vorerst keine alternativen Kombinationen.
5. ~~Sprachfassungen: Treffer oder Variante?~~ Vorerst außerhalb des
   Aufgabenbereichs, ebenso Serien und Teil/Ganzes (siehe Frage 8).
6. ~~Werke mit ausschließlich entfernten Exemplaren?~~ Werden mitverglichen.
7. ~~Länder zusammenführen?~~ Äquivalenzlisten aus vertrauenswürdigen
   Quellen erproben; keine abschließende Regel.

Noch offen:

4. Sollen Treffer **innerhalb** einer Einrichtung (Doppelerfassungen)
   gemeldet werden oder nur zwischen Einrichtungen?
8. Stimmt unsere Lesart zu Frage 5: Serien, Teile und Sprachfassungen
   werden nicht verknüpft, aber weiterhin als Dubletten **ausgeschlossen**
   (Ausschlüsse 1 und 2)? Ohne die Ausschlüsse würde „Das Boot“ wieder zu
   „Das Boot – Teil 5“ passen.
9. Darf eine gleiche externe Kennung (Filmportal, EIDR) Regie oder Ort
   ersetzen, oder ist auch das eine alternative Kombination, die vorerst
   entfällt?
10. Welche Quelle gilt für die Äquivalenzliste der Orte als vertrauenswürdig
    (etwa Wikidata, GND, TGN), und wer pflegt sie?

## Nächste Schritte

1. Abstimmung dieses Konzepts und der offenen Fragen.
2. Goldstandard übernehmen und als Testdaten ablegen.
3. Umsetzung (2a.2) mit Tests (2a.4), Evaluierung (2a.3), dann diese Seite
   auf den umgesetzten Stand bringen (2a.5).
