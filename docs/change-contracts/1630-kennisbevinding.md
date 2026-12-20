# MET-311 · Kennisbevinding vastleggen en teruglezen

Change class: B
Promise: De vraag ‘Wat is bekend over een verschijnsel, verband of effect? (Kennisbevinding)’ levert een zelfstandige bevinding op met de onzekerheid uit de bron.
Proof: Lees een gebouwde bevinding terug met oorspronkelijke strekking en bronbewijs. Toon apart of een zelfstandige scoreduiding past.
Touches lifecycle invariants: no
Rewrite risk: none

## Besluit van 20 december 2026

William gaf na het voorstel voor behoud van de bestaande bevestigingscategorie opdracht om de volgende PR te pushen. De menselijke keuze **Kennisbevinding** blijft herkenbaar in de kaart, bij review en bij uitlevering. De reviewer bevestigt de bestaande categorie Toelichting (`explanation`). De keuze geeft geen adviesgewicht. De controle van de reviewer en de vereiste afzonderlijke publicatie blijven gelden.

## Instructie voor de annotator

1. Kies bij een richtlijn **Wat is bekend over een verschijnsel, verband of effect? (Kennisbevinding)**. Dient de passage uitsluitend als reden voor een aanbeveling, koppel haar dan onder **Onderbouwing** aan die aanbeveling.
2. Selecteer de volledige uitspraak. Behoud de genoemde groep, vergelijking, uitkomst, richting en onzekerheid. Voeg zo nodig meerdere delen in bronvolgorde toe via **Uitspraak**. Selecteer informatie die al in de kern staat één keer.
3. Controleer aan wie en in welke situatie de uitspraak geldt. Voeg alleen relevante voorwaarden, uitzonderingen en klinische criteria toe. Houd de aanhef en de samenhang van een opsomming intact. **Aanvullende context** kies je zelf.
4. Controleer in een tabel de uitkomstmaat, rij en kolom. Kies bij de juiste passage **Bewijskracht**. Een sterktelabel van een aanbeveling hoort bij die aanbeveling. Kies onder **Onderbouwing** afzonderlijk **Wetenschappelijke onderbouwing** of **Deskundigenoordeel**.
5. Bij een score horen instrument, eventuele versie, schaal, grens, richting, eenheid en duiding voor zover vermeld. Neem een noodzakelijke instrumentnaam op in de kern of wijs de bijbehorende kop aan als context. Laat handelingsadvies buiten de scoreduiding. Bewaar een onduidelijke selectie als concept.
6. Verwijder een verkeerde koppeling met **−** en wijs de juiste passage aan. Na wisselen van vraag blijven eerdere koppelingen zichtbaar voor correctie. Sla op en heropen via de markering of de opgeslagen annotaties. Controleer vóór bouwen de exacte bronpassages.

## Werkproces

```mermaid
flowchart TD
    A[Richtlijn] --> B[Kennisbevinding kiezen]
    B --> C[Volledige uitspraak aanwijzen]
    C --> D[Toepassing en bewijs per uitkomst controleren]
    D --> E{Bron en functies kloppen?}
    E -->|Nee| F[Concept bewaren en corrigeren]
    F --> C
    E -->|Ja| G[Opslaan en documentcontrole]
    G --> H[Bouwen met bestaande vorming en toelating]
    H --> I[Reviewer ziet Kennisbevinding binnen Toelichting]
    I --> J[Bevoegde publicatie van goedgekeurde versie]
    J --> K[Beide leesroutes tonen de gebonden bevinding]
```

## Invoer, opslag en herstel

Alleen de bewerkbare richtlijnkaart kent deze keuze. De passende taken zijn K01–K06, K10, K12 en K13. De vaste regels voor aangrenzende context en aanhef blijven gelden. De aparte zoekers volgen in MET-312. Beide voorstelroutes toetsen de vraag aan de opgeslagen kaart en de actuele bron. De drie gekozen vragen vereisen geen brede modelaanroep.

De annotatieversie blijft eigenaar van de exacte kern en relaties. Een bevestigbare bevinding vereist zowel `type_evidence_spans` als `factual_claim_span` op de volledige kern. Eén positie kan meer functies op dezelfde relatie hebben. De opslag controleert elk label, de rol, de letterlijke passage, schrijfrechten, generatie en revisie. Bij een mislukte opdracht blijven de eerdere versie en de ontvangstbewijzen staan. Een herhaling met dezelfde opdracht en inhoud levert het eerdere resultaat. Er is geen datamigratie. Gebruik bij herstel een lezer die deze kaartkeuze ondersteunt.

## Review en product-API

Alleen de bestaande vorming maakt kandidaten. Schema v1.4 accepteert `factual_finding` als voorgesteld type bij de nieuwe menselijke vraag met gebonden velden. De algemene en bevestigbare typen blijven gelijk. Oudere voorgestelde bevindingen zonder de nieuwe keuze krijgen bij lezen geen nieuwe betekenis.

Voor een gepubliceerde, als Toelichting bevestigde versie geven `GET /v1/knowledge/{id}` en de resultaten van `POST /v1/retrieve` optioneel `factual_finding` terug. De letterlijke kern staat in `claim`. Per element van `evidence` staan de functies in `functions`, de passage in `text` en de vindplaatsen in `source_locators`. De functies zijn `scientific_evidence`, `evidence_certainty` en `expert_opinion`. De interne taakcodes blijven binnen Metis. Zoekvraagclassificatie, rangschikking en publicatiebevoegdheid blijven gelijk. Een zoekvraag die als definitievraag wordt gelezen kan dus nog steeds zonder treffer blijven.

## Toetsgrenzen

De browser- en opslagproeven gebruiken synthetische bronnen. Tabelproeven toetsen de handmatige koppeling bij zichtbare passages in afzonderlijke cellen. Ze bewijzen geen algemene herkenning van willekeurige tabellen. De aanvullende lokale bronproef gebruikt de letterlijke passages uit twee richtlijnen in een beperkte HTML-weergave en houdt de bronbestanden buiten GitHub. Een genummerde kop als gewone alinea kan bij de bestaande bronverwerking een fout in de bronverwijzing geven. Dezelfde tekst als echte kop is afzonderlijk getoetst. De PR vermeldt het resultaat per criterium en commit.
