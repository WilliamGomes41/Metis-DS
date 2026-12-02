# Annoteren op de gekozen passage en voortgang tot publicatie

William gaf op 1 december 2026 opdracht het beoordeelde ontwerp te implementeren. De referentie is 1.1.645 op commit `38412f799fa381eb79e35090878638b77e7fa16c`. Dit werk valt onder change class B. Rewrite risk: high vanwege de vervanging van gedeelde leesroutes. [Uitvoeringsissue #1239](https://github.com/WilliamGomes41/Metis-DS/issues/1239) · [Ontwerp #1238](https://github.com/WilliamGomes41/Metis-DS/pull/1238) · [Linear MET-170](https://linear.app/metis-phoenix/issue/MET-170)

## Gebruik

Op een voorbereide bron opent **Annoteren** de inhoudsopgave en een venster rond de gekozen passage. Bij bladeren, zoeken of een rechtstreekse bloklink kan de lezer bij alle andere secties. De originele Unicode-posities en letterlijke citaten bepalen welke tekst bij de kaart hoort. **Terug naar annoteren** opent de bron vanuit de lopende documentcontrole. **Sluit kaart** herstelt de plek in het document, de lijst of de werkstap waar de kaart geopend werd. Bevestigde wijzigingen gaan via de bestaande opslagschrijver.

De browserproeven tonen de bediening op [de desktopkaart](../../evidence/annotation-opening-1239/sluit-kaart-desktop.png), [Documentcontrole op mobiel](../../evidence/annotation-opening-1239/documentcontrole-mobiel.png) en [de voortgang van drie gepubliceerde uitspraken](../../evidence/annotation-opening-1239/werkproces.png).

**Kwaliteit & werkproces** toont bijvoorbeeld 10 opgeslagen uitspraken, 7 gebouwde KO’s, waarvan 4 gepubliceerd. De bijbehorende lijsten hebben dezelfde peiltijd en documentselectie. Een voorlopige selectie telt zodra zij als uitspraak is vastgelegd. Voorwaarden, context en bewijs horen bij die uitspraak. Correctie en herbouw van dezelfde uitspraak houden de bestaande KO-identiteit. Na intrekking vervalt de actieve publicatiestatus. Oudere kwaliteitsmetingen kunnen via hun oorspronkelijke definitie worden ingezien. Een afzonderlijke bronafhandelwerklijst toont de omvang van de eigen selectie.

Bij 27 bronnen met ieder drie gepubliceerde KO’s gaf de proef 81 uitspraken, 81 gebouwde KO’s en 81 gepubliceerd. Na intrekking van één release werd dat 81, 81 en 78. De lijst met individuele publicatieleden werd alleen voor de drie KO’s van die bron opnieuw bepaald. Het aantal herlezen workflowdetails was nul. PostgreSQL controleerde ook na de intrekking de twee kanten van alle 81 releasebindingen en de actuele toegang tot de geselecteerde bronnen. Deze controle groeit mee met de bibliotheek.

De eerste dashboardimplementatie op `813b863c` doorliep na intrekking een reeks van 193 auditregels 27 keer. De aangepaste versie leest elke benodigde reeks één keer. Het opnieuw openen van de samenvatting controleert een opslagstempel van 38 bytes. Bij 27 bronnen las de eerste implementatie daarvoor het hele meetrecord van 103.361 bytes in. Beide versies stuurden dezelfde 3.952 bytes aan de browser. In negen afwisselende lokale heropeningen was de servermediaan 60,1 → 55,0 ms bij 27 bronnen en 76,1 → 64,0 ms na de intrekking. De tijd bij één bron was 64,6 → 66,2 ms. Een doorklik haalt de gevraagde leden op en de export geeft de volledige bewaarde meting. [Metingen op PostgreSQL 16.15](../../evidence/annotation-opening-1239/werkproces-kosten.csv)

## Welke gegevens de werkplek leest

```mermaid
flowchart LR
    Bron[Bronversie] --> Voorbereiding[Bron voorbereiden]
    Voorbereiding --> Index[Inhoudsopgave en geverifieerde tekstblokken]
    Index --> Editor[Annoteren op de gekozen passage]
    Editor -->|Uitspraak met kern opslaan| Uitspraak[Annotatierevisie]
    Editor --> Controle[Documentcontrole]
    Controle -->|Terug naar dezelfde passage| Editor
    Controle -->|Bevestigd| Bouw[Bouwen]
    Uitspraak --> Bouw
    Bouw --> KO[KO met vaste objectidentiteit]
    KO --> Review --> Publicatie[Actief release-item]
    Uitspraak --> Meting[Kwaliteit en werkproces]
    KO --> Meting
    Publicatie --> Meting
```

| Gegeven | Schrijver en geldigheid | Lezen en herstel |
| --- | --- | --- |
| Bronvenster | De bronvoorbereider bindt de bestaande extractie, reconstructieversie, bronidentiteit en normalisatie aan geverifieerde blokken. | Gedeelde PostgreSQL-records leveren het gekozen venster en de extra ankers van één kaart. De releasevoorbereiding indexeert al gepinde bronnen vóór de versiewissel. Ontbreekt er daarna nog een index, dan kan de lezer die voor de betreffende extractie aanleggen. Na herstart is dezelfde index beschikbaar. |
| Kaart en selectie | De bestaande annoteeropdracht bezit ID, revisie, kernbereiken, afhankelijke markeringen en ontvangstbewijs. | De werkplek controleert rechten en actuele revisies. Bij een voorstel worden rechten en basis na de modelaanroep opnieuw gecontroleerd. De server valideert aangewezen tekst aan de oorspronkelijke blokken. |
| Documentcontrole | De bestaande ronde en dekkingsbewijzen behoren tot de werkrevisie. | De zichtbare bestemming staat in de URL. Een terugweg bewaart de controle en wijzigt geen KO. |
| Voortgang | De actuele annotatiekop, de in de bouw vastgelegde binding en het canonieke publicatieregister bezitten elk hun deel van de keten. | De meting blijft herleidbaar naar haar leden en controleert toegang opnieuw bij afgifte. Ontbrekend bewijs wordt zichtbaar als onbekend. |
| Review en Publicatie | De bestaande beoordeling en publicatietransactie blijven bevoegd voor besluiten. | De inhoudelijke reviewlijst hergebruikt de generatiecontrole. Publicatietelemetrie maakt onderscheid tussen overzicht, document, controle, publicatie en intrekking. |

De twee onderzochte implementatievormen waren serverselectie uit de volledige JSONB-extractie en een bij voorbereiding vastgelegde index op de bestaande bronblokken. De eerste vorm reduceert het netwerkantwoord terwijl het lezen en normaliseren van de grote bron bij iedere opening kan terugkeren. De gekozen vorm koppelt de geverifieerde index aan de gepinde extractie en geeft de browser een eigen pagina per venster. Een aanpassing van alleen de browser had de gemeten databaselezing van 9,26 MB intact gelaten. Voor navigatie zijn gewone lokale bestemmingen met broncontext gekozen. Daardoor kunnen rechtstreeks openen, browser Terug en herladen dezelfde routes gebruiken.

## Migratie en herstel

Migratie `048_annotation_editor_lookup.sql` voegt twee partiële PostgreSQL-indexen toe. De eerste zoekt de actuele objectbinding van één annotatie op. De tweede zoekt de markeringen binnen het geopende tekstvenster. De releaseverificatie vergelijkt beide indexdefinities met de vastgelegde catalogusreferentie. Op een lokale PostgreSQL 16.15 met de schemaonderdelen 000–048 kwamen alle 49 controleregels overeen. In een afzonderlijke kopie met beide indexen afwezig meldde groep 048 twee afwijkingen. Oudere applicatiecode kan dezelfde domeingegevens lezen. De bronvoorbereider schrijft de afgeleide records atomair. De vergrendeling voor de eerste afgeleide opbouw is specifiek voor de extractie. Bewerken van gepubliceerde inhoud, bouwen, het veranderen van de actieve release en intrekken verlopen via hun bestaande domeinoperaties.

## Bewijsgrenzen

Een kopie van een al voorbereide bron uit 1.1.645 had bij de eerste functionele proef nog geen nieuwe tekstindex. Een eerste interactieve opbouw voor die bron kostte 4,49 s van klik tot selectie. Daarom controleert de releaseprocedure de bestaande gepinde bronnen vóór de wissel en maakt de ontbrekende indexen vanuit de opgeslagen extracties. De operator kan dit herhalen na een onderbreking. Als een oudere schrijver later alsnog een nieuwe, ongeïndexeerde bron achterlaat, kan de eerste lezer van die individuele bron de afleiding nog eenmaal uitvoeren. [Voorbereiding vóór de wissel](../AZURE_RELEASE_RUNBOOK.md#1-vooraf)

Op de vierkernsopstelling stond dezelfde oorspronkelijke database met 27 gevormde documenten. De doelbron met 528 blokken had bij herstel nog geen index. Zonder voorbereiding kostte de eerste klik in een verse browsersessie 2.271 ms. In een afzonderlijke proef maakte de releaseopdracht de index in 1.768 ms. Herhalen bouwde nul indexen. De eerste klik met een expliciet geleegde browsercache bereikte daarna de juiste tekstselectie in 462 ms. De editor toonde 24 blokken en las 106.278 bytes PostgreSQL-JSON. Bronreconstructie, ophalen van de originele bytes, extractie en KO-bouw werden tijdens deze opening elk nul keer aangeroepen. Dit zijn twee individuele metingen. De eerdere proef van 4,49 s gebruikte één kern. [Eerste klik na de voorbereiding](../../evidence/annotation-opening-1239/eerste-klik-na-voorbereiding.json)

Een terugzetproef op één PostgreSQL-database ging van de nieuwe code naar de productiecode van 1.1.645 en weer terug. De nieuwe editor sloeg revisie 2 op. De oude applicatie heropende dezelfde uitspraak en wijzigde haar naar revisie 3. Na herstart herkende de nieuwe editor de gewijzigde betekenis en het oorspronkelijke citaat. [Terugzetproef](../../tests/test_annotation_bounded_interactions.py)

De browserproef meet de klik op de daadwerkelijke link tot aantoonbare tekstselectie met werkende rolkeuze. In gebruik registreert de editor twee tijden bij de eerste succesvolle opslag na zo’n klik. `selectable_ms` meet wanneer de bediening gereed is. `first_selection_ms` omvat ook de tijd die de gebruiker neemt om de passage aan te wijzen. De waarneming onderscheidt een verse bron, een lopende voorbereiding en een voorbereide bron. Bij een verse bron telt de tijd voor het bevestigen van de inhoudsopgave mee. De waarneming reist met een bestaand opslagverzoek en bevat een ondoorzichtige steekproef-ID. Opnieuw ontvangen van hetzelfde verzoek kan worden ontdubbeld op die ID. Hiervoor worden geen brontekst of documentnamen geëxporteerd. Een gebruiker die alleen leest of de kaart ongewijzigd sluit, levert geen opslagwaarneming op.

Bij tien nieuwe versies van dezelfde synthetische PDF van twintig pagina’s duurde het vanaf het vastleggen van de bron tot de zichtbare inhoudsopgave mediaan 830 ms (447–909 ms). Vanaf de eerste klik duurde het mediaan 1,86 s tot de inhoudsopgave en 2,46 s tot de na bevestiging bedienbare editor. Chromium selecteerde daarna bij alle dertig heropeningen tekst. Die heropeningen veroorzaakten nul extracties of nieuwe voorbereidingsopdrachten. Deze lokale proef gebruikte de PDF-lezing met PyMuPDF en Docling uitgeschakeld. [Alle PDF-waarnemingen](../../evidence/annotation-opening-1239/verse-pdf.csv)

Op de voorbereide synthetische tekstbron met 528 blokken kreeg de browser bij de eerste opening van de editor 24 blokken. Bij één gevormd buurdocument ging de editorrespons van 775.242 naar 60.717 bytes HTML. De hoeveelheid uitgelezen PostgreSQL-JSON ging van 710.896 naar 106.278 bytes. De proef selecteert dezelfde vier letters en controleert blok-ID, begin, einde en teksthash. Een afzonderlijke toetsenbord- en aanraakproef selecteert en bewaart een samengesteld Unicode-teken op de exacte codepuntposities 2–7. [Browserproef voor bronposities](../../tests/browser_annotation_source_selection_check.cjs)

Het editorantwoord noemt de twee vereiste JavaScriptmodules in de HTTP-`Link`-header. In een gecontroleerde Chromium-proef kwamen hun verzoeken al gelijktijdig binnen terwijl de editor zelf nog werd gedownload. Bij zes afwisselende koude openingen per variant met 160 ms extra vertraging per script ging de mediaan tussen navigatiestart en bedienbare editor van 743 naar 531 ms. Met een warme cache was voor beide modules samen nul netwerkoverdracht nodig. Het documentoverzicht startte geen van beide verzoeken. [Cache- en overlapcontrole](../../tests/browser_annotation_script_cache.cjs)

De eenmalige voorbereiding van een nieuwe bron vraagt meer werk. Tijdens de eerste vergelijking bij één gevormd buurdocument kostte een andere bron met één kop en 3.200 alinea’s de worker mediaan 1,04 s op 1.1.645 en 5,60 s met de leesindex (80 echte voorbereidingen per versie). De index omvat in dit geval 3.201 fragmenten, 6.402 blokken en 6.402 koppelingen. Bij een afzonderlijke profielmeting kostten de canonieke tekstweergaven 1,56 s en het opbouwen van de records en hashes 1,31 s per bron. Deze kosten vallen bij nieuw materiaal tijdens het voorbereiden en bij al gepinde bronnen tijdens de voorbereiding van de release.

De definitieve productcode `78f8aa48cbc11ee7c60769374a70d154d6e5c6f1` haalde in alle acht lokale condities maximaal één seconde mediaan en twee seconden p95. Per conditie zijn 40 openingen op dezelfde bron gemeten. Met lege browsercache en een tweede gebruiker die een lange bron voorbereidde, gingen mediaan en p95 bij één gevormd buurdocument van 1.257 / 1.540 ms naar 925,5 / 1.155 ms. Bij 27 gevormde buurdocumenten ging dit van 1.391,5 / 2.268 ms naar 919 / 1.282 ms. Alle 160 overlappende openingen per versie vielen deels in de fysieke extractie van de andere bron. Op de definitieve code kostte die afzonderlijke voorbereiding bij 27 gevormde buurdocumenten mediaan 5,94 s, tegen 1,18 s op de referentie. [Alle condities, afzonderlijke metingen en reproduceerbare proef](../../evidence/annotation-opening-1239/README.md)

Vanuit Review opende **Aanpassen in de kaart** het al gebouwde KO verderop in de bron in 588 ms (één opening op de definitieve versie, 1.761 ms op de referentie). De editor toonde negen blokken rond het juiste citaat. De blokidentiteit, beginpositie, eindpositie en tekst bleven gelijk. Tussen de klik en de controle telde de proef nul schrijfacties, extra extracties of bouwopdrachten. Drie lezingen van de oorspronkelijke bron hoorden bij de voorafgaande Review-verzoeken. Bij een volgende bewuste wijziging werd de toegevoegde onderbouwing op ditzelfde KO duurzaam opgeslagen.

Op de definitieve code is ook de eerste opening van de historische bron herhaald. Zonder voorbereiding duurde deze 2.305 ms. De releaseopdracht kostte 1.527 ms en indexeerde bij herhaling nul bronnen. De eerste klik na die voorbereiding duurde 468 ms. [Waarnemingen van de opgeslagen kaart, de bewuste correctie en de historische bron](../../evidence/annotation-opening-1239/annoteren-functioneel.json)

Bij Review lezen de eerste en tweede inhoudelijke beoordeling op de synthetische dossierhistorie elk 232.648 bytes PostgreSQL-JSON per verzoek, tegen 901.577 op 1.1.645. De tijdsverschillen waren gevoelig voor de meetopstelling. Het bekende productieverzoek van 0,42 seconde voor Publicatie betrof het overzicht. De duur van publiceren of intrekken op productie is nog onbekend. [Review- en publicatiemetingen](../../evidence/annotation-opening-1239/review-publicatie.md)

## Verificatie van de PR-overdracht

Bij het bijwerken van PR #1240 met `main` op 2 december 2026 kreeg de branch commit `52f7c67`. De overdracht aan Linear verwees nog naar `cecd8ac`. De applicatietests slaagden en de overdrachtscontrole wees de verouderde verwijzing af. Een herstart gebruikte opnieuw de oorspronkelijke PR-beschrijving. Na het bijwerken van de beschrijving slaagden de 82 tests van de overdrachtscontrole en accepteerde de controle de juiste commit. GitHub toonde beide uitkomsten op dezelfde commit. [Oorspronkelijke controle](https://github.com/WilliamGomes41/Metis-DS/actions/runs/46820771130) · [Controle na de correctie](https://github.com/WilliamGomes41/Metis-DS/actions/runs/46825849433)

Bij een volgende push kan de auteur de nieuwe commit eerst lokaal maken en de SHA in de PR-overdracht invullen. De controle die de push start krijgt dan meteen de bijbehorende beschrijving.
