# Annoteren op de gekozen passage en voortgang tot publicatie

William gaf op 1 december 2026 opdracht het beoordeelde ontwerp te implementeren. De referentie is 1.1.645 op commit `38412f799fa381eb79e35090878638b77e7fa16c`. Dit werk valt onder change class B. Rewrite risk: high vanwege de vervanging van gedeelde leesroutes. [Uitvoeringsissue #1239](https://github.com/WilliamGomes41/Metis-DS/issues/1239) · [Ontwerp #1238](https://github.com/WilliamGomes41/Metis-DS/pull/1238) · [Linear MET-170](https://linear.app/metis-phoenix/issue/MET-170)

## Gebruik

Op een voorbereide bron opent **Annoteren** de inhoudsopgave en een venster rond de gekozen passage. Bij bladeren, zoeken of een rechtstreekse bloklink kan de lezer bij alle andere secties. De originele Unicode-posities en letterlijke citaten bepalen welke tekst bij de kaart hoort. **Terug naar annoteren** opent de bron vanuit de lopende documentcontrole. **Sluit kaart** herstelt de plek in het document, de lijst of de werkstap waar de kaart geopend werd. Bevestigde wijzigingen gaan via de bestaande opslagschrijver.

De browserproeven tonen de bediening op [de desktopkaart](../../evidence/annotation-opening-1239/sluit-kaart-desktop.png), [Documentcontrole op mobiel](../../evidence/annotation-opening-1239/documentcontrole-mobiel.png) en [de voortgang van drie gepubliceerde uitspraken](../../evidence/annotation-opening-1239/werkproces.png).

**Kwaliteit & werkproces** toont bijvoorbeeld 10 opgeslagen uitspraken, 7 gebouwde KO’s, waarvan 4 gepubliceerd. De bijbehorende lijsten hebben dezelfde peiltijd en documentselectie. Een voorlopige selectie telt zodra zij als uitspraak is vastgelegd. Voorwaarden, context en bewijs horen bij die uitspraak. Correctie en herbouw van dezelfde uitspraak houden de bestaande KO-identiteit. Na intrekking vervalt de actieve publicatiestatus. Oudere kwaliteitsmetingen kunnen via hun oorspronkelijke definitie worden ingezien. Een afzonderlijke bronafhandelwerklijst toont de omvang van de eigen selectie.

De meting controleert de actuele toewijzingen en compacte wijzigingskenmerken van de geselecteerde bronnen. De kosten van die controle groeien met het aantal bronnen. Detailinformatie wordt uitsluitend opnieuw gelezen voor een bron waarvan de bijbehorende basis veranderde. Bij 27 bronnen met ieder drie gepubliceerde KO’s gaf de proef 81 uitspraken, 81 gebouwde KO’s en 81 gepubliceerd. Na intrekking van één release werd dat 81, 81 en 78. Hiervoor werden de drie publicatieleden van die ene bron opnieuw bekeken. Het aantal herlezen workflowdetails was nul.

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
| Bronvenster | De bronvoorbereider bindt de bestaande extractie, reconstructieversie, bronidentiteit en normalisatie aan geverifieerde blokken. | Gedeelde PostgreSQL-records leveren het gekozen venster en de extra ankers van één kaart. Bij een oudere gepinde bron vult de eerste lezer de afgeleide records vanuit die extractie aan. Herstart hergebruikt de voltooide projectie. |
| Kaart en selectie | De bestaande annoteeropdracht bezit ID, revisie, kernbereiken, afhankelijke markeringen en ontvangstbewijs. | De werkplek controleert rechten en actuele revisies. Bij een voorstel worden rechten en basis na de modelaanroep opnieuw gecontroleerd. De server valideert aangewezen tekst aan de oorspronkelijke blokken. |
| Documentcontrole | De bestaande ronde en dekkingsbewijzen behoren tot de werkrevisie. | De zichtbare bestemming staat in de URL. Een terugweg bewaart de controle en wijzigt geen KO. |
| Voortgang | De actuele annotatiekop, de in de bouw vastgelegde binding en het canonieke publicatieregister bezitten elk hun deel van de keten. | De meting blijft herleidbaar naar haar leden en controleert toegang opnieuw bij afgifte. Ontbrekend bewijs wordt zichtbaar als onbekend. |
| Review en Publicatie | De bestaande beoordeling en publicatietransactie blijven bevoegd voor besluiten. | De inhoudelijke reviewlijst hergebruikt de generatiecontrole. Publicatietelemetrie maakt onderscheid tussen overzicht, document, controle, publicatie en intrekking. |

De twee onderzochte implementatievormen waren serverselectie uit de volledige JSONB-extractie en een bij voorbereiding vastgelegde index op de bestaande bronblokken. De eerste vorm reduceert het netwerkantwoord terwijl het lezen en normaliseren van de grote bron bij iedere opening kan terugkeren. De gekozen vorm koppelt de geverifieerde index aan de gepinde extractie en geeft de browser een eigen pagina per venster. Een aanpassing van alleen de browser had de gemeten databaselezing van 9,26 MB intact gelaten. Voor navigatie zijn gewone lokale bestemmingen met broncontext gekozen. Daardoor kunnen rechtstreeks openen, browser Terug en herladen dezelfde routes gebruiken.

## Migratie en herstel

Migratie `048_annotation_editor_lookup.sql` voegt twee partiële PostgreSQL-indexen toe. De eerste zoekt de actuele objectbinding van één annotatie op. De tweede zoekt de markeringen binnen het geopende tekstvenster. De releaseverificatie vergelijkt beide indexdefinities met de vastgelegde catalogusreferentie. Op een lokale PostgreSQL 16.15 met de schemaonderdelen 000–048 kwamen alle 49 controleregels overeen. In een afzonderlijke kopie met beide indexen afwezig meldde groep 048 twee afwijkingen. Oudere applicatiecode kan dezelfde domeingegevens lezen. De bronvoorbereider schrijft de afgeleide records atomair. De vergrendeling voor de eerste afgeleide opbouw is specifiek voor de extractie. Bewerken van gepubliceerde inhoud, bouwen, het veranderen van de actieve release en intrekken verlopen via hun bestaande domeinoperaties.

## Bewijsgrenzen

Een kopie van een al voorbereide bron uit 1.1.645 had bij de eerste functionele proef nog geen nieuwe tekstindex. Een eerste interactieve opbouw voor die bron kostte 4,49 s van klik tot selectie. Daarom controleert de releaseprocedure de bestaande gepinde bronnen vóór de wissel en maakt de ontbrekende indexen vanuit de opgeslagen extracties. De operator kan dit herhalen na een onderbreking. Als een oudere schrijver later alsnog een nieuwe, ongeïndexeerde bron achterlaat, kan de eerste lezer van die individuele bron de afleiding nog eenmaal uitvoeren. [Voorbereiding vóór de wissel](../AZURE_RELEASE_RUNBOOK.md#1-vooraf)

Een terugzetproef op één PostgreSQL-database ging van de nieuwe code naar de productiecode van 1.1.645 en weer terug. De nieuwe editor sloeg revisie 2 op. De oude applicatie heropende dezelfde uitspraak en wijzigde haar naar revisie 3. Na herstart herkende de nieuwe editor de gewijzigde betekenis en het oorspronkelijke citaat. [Terugzetproef](../../tests/test_annotation_bounded_interactions.py)

De browserproef meet de klik op de daadwerkelijke link tot aantoonbare tekstselectie met werkende rolkeuze. In gebruik registreert de editor twee tijden bij de eerste succesvolle opslag na zo’n klik. `selectable_ms` meet wanneer de bediening gereed is. `first_selection_ms` omvat ook de tijd die de gebruiker neemt om de passage aan te wijzen. De waarneming onderscheidt een verse bron, een lopende voorbereiding en een voorbereide bron. Bij een verse bron telt de tijd voor het bevestigen van de inhoudsopgave mee. De waarneming reist met een bestaand opslagverzoek en bevat een ondoorzichtige steekproef-ID. Opnieuw ontvangen van hetzelfde verzoek kan worden ontdubbeld op die ID. Hiervoor worden geen brontekst of documentnamen geëxporteerd. Een gebruiker die alleen leest of de kaart ongewijzigd sluit, levert geen opslagwaarneming op.

Bij tien nieuwe versies van dezelfde synthetische PDF van twintig pagina’s duurde het vanaf het vastleggen van de bron tot de zichtbare inhoudsopgave mediaan 830 ms (447–909 ms). Vanaf de eerste klik duurde het mediaan 1,86 s tot de inhoudsopgave en 2,46 s tot de na bevestiging bedienbare editor. Chromium selecteerde daarna bij alle dertig heropeningen tekst. Die heropeningen veroorzaakten nul extracties of nieuwe voorbereidingsopdrachten. Deze lokale proef gebruikte de PDF-lezing met PyMuPDF en Docling uitgeschakeld. [Alle PDF-waarnemingen](../../evidence/annotation-opening-1239/verse-pdf.csv)

Bij Review lezen de eerste en tweede inhoudelijke beoordeling op de synthetische dossierhistorie elk 232.648 bytes PostgreSQL-JSON per verzoek, tegen 901.577 op 1.1.645. De tijdsverschillen waren gevoelig voor de meetopstelling. Het bekende productieverzoek van 0,42 seconde voor Publicatie betrof het overzicht. De duur van publiceren of intrekken op productie is nog onbekend. [Review- en publicatiemetingen](../../evidence/annotation-opening-1239/review-publicatie.md)
