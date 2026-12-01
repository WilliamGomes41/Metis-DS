# Herstelontwerp voor Annoteren, Documentcontrole en Kwaliteit & werkproces

Ontwerp voor beoordeling op 1 december 2026. Getest op Metis 1.1.645, commit `38412f799fa381eb79e35090878638b77e7fa16c`. De lokale vergelijking met 1.1.623 gebruikt `7473ddb072921fa368a1caec6b983596d8395bae`. Een annotator moet de gekozen passage meteen kunnen selecteren en vrij door het document kunnen navigeren. In Kwaliteit & werkproces moet te volgen zijn welke uitspraken zijn vastgelegd, welke kennisobjecten (KO’s) daaruit zijn gebouwd en welke daarvan gepubliceerd zijn. [GitHub #1237](https://github.com/WilliamGomes41/Metis-DS/issues/1237) · [Linear MET-169](https://linear.app/metis-phoenix/issue/MET-169)

## Welke uitspraken zijn gebouwd en gepubliceerd?

Voor handmatig geannoteerde prozabronnen toont Werkproces drie aantallen op dezelfde peiltijd en voor dezelfde toegankelijke documentversies. In het voorbeeld ziet de gebruiker **10 uitspraken, 7 gebouwde KO’s, waarvan 4 gepubliceerd**. Elk aantal opent de bijbehorende lijst. De vier gepubliceerde KO’s staan ook tussen de zeven gebouwde KO’s. De bronpassage is terug te vinden bij de uitspraak en het KO. Ze heeft geen eigen dashboardmetric. [Protocol voor bronbewijs en annotaties](../../PROTOCOL.md#41-passage-disposition)

| Wat de gebruiker ziet | Eenheid en herkomst |
| --- | --- |
| **Uitspraken** | Tel de unieke opgeslagen uitspraakannotaties per bron- en werkrevisie, op `annotation_id`. De actuele, niet-ingetrokken versie moet een vastgelegd kernbereik (`core`) hebben. Een opgeslagen concept met een kern telt al. Meerdere kernbereiken kunnen één uitspraak vormen. Voorwaarde, uitzondering, context, onderbouwing en sterktelabel horen bij dezelfde uitspraak. Een leeg concept, een los voorstel of een expliciet bronbesluit voegt geen uitspraak toe. |
| **Gebouwde KO’s** | Tel binnen deze verzameling de unieke KO-identiteiten waarvoor de bouw een objectversie heeft geactiveerd. De bouw bewaart de ID, revisie en inhoudshash van de gebruikte annotatie. Zo leidt de doorklik naar dezelfde uitspraak, ook na een correctie. Bij een opgeslagen wijziging blijft het bestaande KO zichtbaar met de aanduiding dat de wijziging nog gebouwd moet worden. Een gereserveerde of mislukte eerste bouw levert nul KO’s. |
| **Waarvan gepubliceerd** | Toon bij een gebouwd KO de status *Gepubliceerd* wanneer de exacte objectversie deel uitmaakt van de actieve publicatie. Controleer bronversie, KO-ID, objectversie en de inhoudshash van het releaselid tegen het actieve register. Een KO dat door Review is goedgekeurd, wacht nog op publicatie. Een herhaald publicatieverzoek voor dezelfde release telt één keer. Na intrekking vervalt de actuele publicatiestatus. |

De telling begint bij de uitspraak. Groepeer op de opgeslagen identiteit en volg de vastgelegde bouwbinding. Een gelijkluidende zin in een andere bron kan een eigen uitspraak zijn. Koppen, sectiecontroles en beslisboomonderdelen zonder uitspraakbinding leveren geen extra eenheid in deze meting. Pas dezelfde filters en rechten toe op kaart, tabel, doorklik en export. Een ontbrekende bouw- of registerwaarneming krijgt de aanduiding *onbekend*. Nul betekent dat de betreffende verzameling aantoonbaar leeg is. [Annotatie en bouwbinding](../../src/vorming/human_annotation_v1.py) · [Vorming uit de kern en gekoppelde bereiken](../../src/vorming/human_annotation_materialisation_v1.py) · [Publicatiebewijs](../../src/publication/publication_evidence_v1.py)

Twee grenzen zijn van belang bij het lezen van de cijfers. Een opgeslagen, voorlopige tekstselectie (`pending_range`) krijgt pas betekenis voor de telling zodra de annotator haar als uitspraak vastlegt (`core` in `ranges`). In PostgreSQL liep de proef voor selecteren, vastleggen als concept en weer intrekken van **0 naar 1 naar 0 uitspraken**. Bij een opvolgende documentversie blijft de vorige publicatie actief tijdens de review van de opvolger. De nieuwe versie krijgt in haar eigen telling pas de status *Gepubliceerd* bij publicatie van die versie. [Opgeslagen selectie hervatten](../../tests/test_human_annotation_postgres.py) · [Opvolgende bronversie en actieve publicatie](../../docs/agents/lifecycle-vsa.md#7-successor-source-version) · [Proeven voor versieopvolging](../../tests/test_successor_release_cutover_v1.py)

In een lokale PostgreSQL-proef op de uitgebrachte code had één opgeslagen uitspraak een voorwaarde, context en onderbouwing. De aantallen waren **1 / 0 / 0** na opslaan, **1 / 1 / 0** na actief bouwen, na correctie en herbouw en na goedkeuring, **1 / 1 / 1** na publicatie en herhaald publiceren en **1 / 1 / 0** na intrekking van de publicatie. De proef las de actuele annotaties, objectversies en releaseleden rechtstreeks. De dashboardweergave krijgt een eigen acceptatieproef bij implementatie. [Bouw van één uitspraak uit meerdere tekstbereiken](../../tests/test_human_annotation_build_postgres.py) · [Correctie, review en publicatie](../../tests/test_human_annotation_review_postgres.py) · [Herhalen en intrekken van publicatie](../../tests/test_publication_evidence_v1.py)

## Historische diagnose van de 25

Kwaliteit selecteert de actuele objectversies binnen de zichtbare bronnen. Het rapport slaat document-, kop- en padobjecten over. Voor de overige objecten telt het een onvoltooide bron- of reviewstatus mee, inclusief een kandidaat die nog een vereiste beoordeling moet krijgen. Het bewaart per bron het aantal. Het scherm zet dit als open passages bovenaan en stuurt een klik op een bron naar de algemene diagnose. De operationele werklijst heeft een nauwkeuriger definitie. De bestaande functie `review_followup_queues` haalt alleen de objecten met `human_action == "source_disposition"` uit de bronverantwoording. Het systeem kent afzonderlijk een inhoudelijke reviewtaak, technisch herstel, wachten op een gekoppeld object en afgehandelde broninformatie. Voor de huidige menselijke bouwroute bepaalt het besluit van 24 november dat gewone ongeannoteerde tekst leesbaar blijft en geen afzonderlijke afhandeltaak krijgt. Oudere bouwroutes kunnen wel echte open bronafhandeltaken hebben. [Huidige teller](../../src/settings/quality_metrics_v1.py) · [Operationele werklijst](../../src/publication/publication_readiness_v1.py) · [Bronverantwoording](../../src/vorming/source_containers_v1.py) · [Domeinbesluit #1149](https://github.com/WilliamGomes41/Metis-DS/issues/1149) · [Uitvoeringscontract #1156](1156-annotation-document-check.md)

Ik vergeleek het bestaande rapport en de werklijst op dezelfde invoer. De bronnen, objecten, reviewbindingen en fragmenten bleven gelijk binnen elke vergelijking. In de eerste drie proeven varieerde de inhoud van 25 afzonderlijke bronrecords met geldige herkomst. Versieregels zijn automatisch verantwoord. Een inhoudelijke restpassage vergde in deze proef een beslissing. De laatste rij gebruikt 25 gevormde definities met geldig bronbewijs die hun eerste review moeten krijgen.

| Vaste invoer per proef | Kwaliteit 1.1.645 | Werkelijke bronafhandeltaken | Inhoudelijke reviews |
| --- | ---: | ---: | ---: |
| 25 regels met uitsluitend versie-informatie | 25 | 0 | 0 |
| 24 versieregels, 1 passage die afhandeling vraagt | 25 | 1 | 0 |
| 25 passages die afhandeling vragen | 25 | 25 | 0 |
| 25 gevormde definities in afwachting van review | 25 | 0 | 25 |

Een bestaande gemengde fixture gaf ook **3** in Kwaliteit, **1** bronafhandeltaak en **1** review. De gekoppelde context wachtte op het oordeel over het KO en had geen eigen menselijke taak. Dit bewijst een meetfout voor de vraag die het scherm stelt. De productie-export bevat verzoekmetingen, geen kwaliteitsrapport met peiltijd, selectie en leden. Het publicatiebewijs betreft één momentopname van een andere functie. Het juiste productieaantal blijft open. [Fixtures voor bronverantwoording](../../tests/test_t10_source_accountability_authority.py) · [Reconstructie van geselecteerde en resterende fragmenten](../../tests/test_recommendation_context_v3.py) · [Huidige kwaliteitstests](../../tests/test_quality_metrics_v1.py)

Het historische cijfer blijft terug te vinden bij de oorspronkelijke rapportdefinitie. De invoer en leden van de drie nieuwe aantallen worden zelfstandig vastgesteld. Een omrekening van 25 naar een aantal uitspraken of KO’s heeft geen geldige grondslag.

**De productiemelding afhandelen.** Zoek de bestaande `calculation_id`, eigenaar, definitieversie, filters en peiltijd van de gemelde 25 op binnen de huidige inzagerechten. Neem de bevroren invoer en pas dezelfde cohortselectie toe. Herleid de oude ledenlijst met de rekenregel van dát rapport. Vergelijk per bron met de operationele lijst op exact dezelfde werkrevisie, reviewbindingen en bronbewijzen. De controle moet optellen tot `nieuw = 25 − alleen in oud + alleen in nieuw`. Leg aantallen vast voor werkelijke bronafhandeling, KO-review, gekoppelde context, afgehandelde informatie, herstel en ontbrekend bewijs, met één verklarende hoofdreden per afwijkend lid. Houd latere wijzigingen apart. Gebruik uitsluitend geaggregeerde uitkomsten voor de tracker. Een ontbrekend rapport of ontbrekende onderbouwing krijgt een expliciete uitkomst ‘onbekend’. Een waarde nul vereist een volledige controle.

Een bevoegde operator kan het meet-ID uitlezen uit de kwaliteits-API of de historische tabelweergave. Gebruik het bestaande leespad voor dat specifieke rapport en controleer de actuele toegang ook vlak voor afgifte van het resultaat. Voer de oude berekening uit met de programmatuur die bij dat meetmoment hoorde. Onderstaand voorbeeld is getoetst voor 1.1.645. Haal de makerscommit uit het releasebewijs van de oorspronkelijke meting en de evaluatorcommit uit de geverifieerde build of checkout. Als de makersversie onbekend is, blijft de herleiding onbekend. Een rapport van een andere release vraagt de bijbehorende historische evaluator. [Verificatie van de eerdere verklaring](https://github.com/WilliamGomes41/Metis-DS/issues/1237#issuecomment-7325746759)

```python
from collections import Counter
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.review_disposition_v1 import definitive_review_disposition
from src.review.review_duty_v1 import authoritative_review_type, review_stage
from src.settings.quality_metrics_v1 import select_cohort
from src.vorming.source_containers_v1 import source_accountability

def summarize(old, work, facts):
    def explain(members):
        counts = Counter(facts[key] for key in members)
        return [{"rol": role, "status": closure, "actie": action, "reden": reason, "aantal": number}
                for (role, closure, action, reason), number in sorted(counts.items())]

    only_old, only_work = old - work, work - old
    return {"oud": len(old), "overlap": len(old & work), "alleen_oud": len(only_old),
            "alleen_werklijst": len(only_work), "werklijst": len(work),
            "redenen": {"alleen_oud": explain(only_old), "alleen_werklijst": explain(only_work)}}

def compare_frozen(record, *, report_commit, evaluator_commit):
    report = record["report"]
    tested_commit = "38412f799fa381eb79e35090878638b77e7fa16c"
    if report["definition_version"] != "quality-workprocess-v1.1.0" or not (
        report_commit == evaluator_commit == tested_commit
    ):
        raise ValueError("historische meetdefinitie of makersversie onbevestigd")
    reported = {row["snapshot_id"]: row["open_passages"] for row in report["documents"]}
    if len(reported) != len(report["documents"]) or sorted(reported) != sorted(report["scope"]):
        raise ValueError("onduidelijke bronselectie in het bewaarde rapport")
    all_old, all_work, reason_by_member, by_source = set(), set(), {}, {}
    for doc in select_cohort(record["inputs"]["documents"], report["filters"]):
        env, rows = doc["envelope"], doc["objects"]
        sid = env["snapshot_id"]
        if sid not in reported or sid in by_source:
            raise ValueError(f"onverwachte of dubbele bron in de bevroren invoer: {sid}")
        if doc.get("fragments") is None or doc.get("bindings") is None:
            raise ValueError("onvolledige bevroren invoer")
        scope = dict(review_path=review_path_for_klasse(env.get("class", "richtlijn")),
                     bindings=doc["bindings"], fragments=doc["fragments"])
        projection = source_accountability(rows, **scope)
        old, work = set(), set()
        for obj in rows:
            oid = obj["object_id"]
            key = (sid, oid)
            if not oid or key in reason_by_member:
                raise ValueError(f"ontbrekende of dubbele objectidentiteit in bron {sid}")
            fact = projection[oid]
            action = fact["human_action"]
            reason_by_member[key] = (fact["role"], fact["closure"], action, fact["reason"])
            if action == "source_disposition":
                work.add(key)
            if obj.get("object_type") == "document" or authoritative_review_type(obj) in {"heading", "path"}:
                continue
            disposition = definitive_review_disposition(obj)
            pending = (disposition["register_status"] == "selected_as_candidate"
                       and disposition["review_status"] == "approved"
                       and review_stage(obj, **scope) is not None)
            if not disposition["final"] or pending:
                old.add(key)
        if len(old) != reported[sid]:
            raise ValueError(f"bron {sid}: rapport {reported[sid]}, herleid {len(old)}")
        by_source[sid] = summarize(old, work, reason_by_member)
        all_old.update(old)
        all_work.update(work)
    if missing := sorted(reported.keys() - by_source.keys()):
        raise ValueError(f"bronnen ontbreken in de bevroren invoer: {missing}")
    if len(all_old) != report["open_passages"]:
        raise ValueError("som van de bronregels wijkt af van het rapporttotaal")
    return {"per_bron": by_source, "totaal": summarize(all_old, all_work, reason_by_member)}
```

Haal het record op via `quality_view(state, quality_store(state), account, {}, requested_id=calculation_id)["record"]`. Controleer met `current_quality_scope` of alle brondocumenten bij afgifte nog zijn toegestaan. De vergelijking controleert elke bewaarde bronregel, ook een bron met nul leden. Een afwijking vermeldt de bron en beide aantallen. De operator krijgt voor elke geverifieerde bron en voor het totaal de overlap, beide verschillen, het destijds af te handelen aantal en de redenverdeling. Bij 25 oude leden en één overlappende taak verklaart de uitsplitsing precies 24 verschillen. Alleen het totaal en de geaggregeerde redenen gaan naar het werkpakket.

**Opslag en historie.** Geef de gewijzigde maat een nieuwe definitieversie. Bewaar bestaande rapporten met hun tijdstip en oorspronkelijke betekenis. Begin een nieuwe trendreeks. Vergelijk twee metingen uitsluitend binnen een vergelijkbare zichtbare verzameling, of noem de gewijzigde samenstelling afzonderlijk. Trek actuele autorisatie ook door naar totalen, historie en doorklik. Bij ingetrokken toegang vervalt inzage in de betreffende bron en in totalen waaruit die bron is af te leiden. Leid bij verouderde detailgegevens naar de meting zoals vastgelegd of meld de nieuwere revisie uitdrukkelijk.

## Kwaliteit bij een groeiende bibliotheek

De huidige rapportaanvraag verzamelt objecthistorie en reviewbindingen voor de toegewezen bronnen. Daarna vraagt zij bronfragmenten per bron op, leest gebeurtenissen en berekent de rapportidentiteit. Filters op het rapport volgen later. Ook hergebruik van een gereed rapport betaalt op de actuele route eerst deze verzameling. Het historieoverzicht laadt daarbij de opgeslagen rapportpayloads. De productie-export bevat twee verzoeken naar de algemene Inzicht-pagina en geen voltooid verzoek naar de kwaliteits-API. Voor de vergelijking gebruikte ik daarom de echte kwaliteits-API met een ingelogde gebruiker en lokale PostgreSQL op beide releases.

| Test met dezelfde kleine gevormde HTML-bronnen | 1.1.623 | 1.1.645 | Door 1.1.645 geraadpleegde bronnen |
| --- | ---: | ---: | ---: |
| 1 document | 88 ms | 84 ms | 1 |
| 27 documenten | 1.220 ms | 778 ms | 27 |
| 27 documenten, bronformaatfilter met 0 resultaten | 1.277 ms | 857 ms | 27 |

Per toestand één eerste aanvraag en de mediaan van vier volgende, in hetzelfde proces. Iedere bron had 24 alinea’s en drie opgeslagen en gebouwde annotaties. Bij 27 bronnen daalde het aantal SQL-opdrachten van 289 naar 73 en de tijd in deze proef met 36%. Binnen 1.1.645 was de aanvraag bij 27 bronnen 9,3 keer zo traag als bij één. Met de lege selectie las de nieuwe release nog circa 12,96 MB JSON uit de database per warme aanvraag. Dit is bewijs voor werk dat met de bibliotheek groeit. De lokale tijden geven geen productielatentie en zeggen niets over de responstijd in de browser van de melder. De formule voor de teller bleef tussen beide releases gelijk. PR #1229 gaf die maat een prominente plaats. [Gegevensverzameling](../../src/settings/quality_metrics_app_v1.py) · [Rapportopslag](../../src/settings/quality_metrics_store_v1.py) · [Weergavewijziging #1229](https://github.com/WilliamGomes41/Metis-DS/pull/1229) · [MET-165](https://linear.app/metis-phoenix/issue/MET-165)

**Ontwerp.** Bepaal eerst de toegestane bronversies en pas de filters toe. Lees voor deze drie aantallen per document de actuele uitspraak-ID’s, hun geactiveerde objectbindingen en de actieve releaseleden. Gebruik de compacte gegevens van de bestaande gezaghebbende lezers. De uitgebreide editor- en publicatiebewijsroutes dienen als referentie voor de verificatie. Toegang tot een getal en de onderliggende lijst volgt dezelfde actuele documentrechten. Geef de feiten van één document een nieuwe basis bij gewijzigde annotatiegeneratie, objectrevisie, publicatie of intrekking. Controleer die basis over de grens tussen workflow en publicatieregister. Bij een gelijktijdige wijziging wordt opnieuw gelezen of blijft de getoonde stand uitdrukkelijk gedateerd. De historische analyse opent een volledig bewaard rapport uitsluitend op verzoek. Een lege selectie doet nul bronfragmentlezingen. Een ongewijzigde selectie leest nul volledige bron- of historiepayloads voor de samenvatting. [Actuele objectbindingen](../../src/vorming/human_annotation_v1.py) · [Actieve releaseleden](../../src/publication/canonical_publication_postgres_v1.py)

## Terug uit Documentcontrole en uit een opgeslagen kaart

Gereproduceerd in Chromium met PostgreSQL op 1.1.645 op 1.440 en 390 pixels. **Ik ben klaar met dit document** schrijft een duurzame controleronde. De stapindicator leidt de actieve stap af uit die ronde. Het woord Annoteren in de indicator is een lijstitem zonder link. Na verversen bleef Documentcontrole actief. De editor was technisch ingeschakeld. Een gebruiker kan tekst aanwijzen maar heeft geen terugactie die het annoteren hervat, de kaart loslaat en de focus op de bedoelde plek terugzet. De bestaande browsertest schrijft zelfs voor dat ‘Verder annoteren’ afwezig is. [Werkplek](../../src/vorming/human_annotation_ui_v1.py) · [Stapindicator](../../src/review/knowledge_route_v1.py) · [Bestaande browsertest](../../tests/browser_annotation_document_check.cjs)

De tweede melding is ook gereproduceerd met een echt gebouwd object en een daarna opgeslagen correctie. De kaart had precies de status **Aanpassing opgeslagen**, de actierij was leeg en **Open Documentcontrole** was zichtbaar. Op mobiel versprong **Terug naar bron** naar een tekstanker terwijl dezelfde annotatie actief bleef. Openen van de ongewijzigde kaart deed nul schrijfacties. Een nog ongebouwde opgeslagen annotatie toonde in dezelfde proef wel **Opslaan en naar volgend kennisobject**. De browserknop Terug werkte bij openen vanuit de lijst. Een rechtstreekse link heeft die herkomst niet. Opgeslagen kaarten uit de lijst, uit een gemarkeerde passage en uit Review gebruiken nu verschillende navigatiepaden. Na het bevestigen van een correctie behield de lijstlink in één proef 30 seconden `aria-disabled=true`, ook nadat de opslag was bevestigd. Test de feitelijke bediening én de toegankelijkheidsstatus bij elke terugkeer. [Editor](../../src/vorming/human_annotation_editor.js) · [Correctiecontract](1169-document-check-build.md)

**Ontwerp.** Eén documentwerkplek kent drie zichtbare bestemmingen. De URL benoemt bronversie en bestemming. Binnen dezelfde bron bewaart de navigatie de sectie, het blok, het selectiegebied, de focus en het aanknopingspunt voor de terugweg. De bestaande controleronde en bouwopdracht blijven de eigenaren van de duurzame werktoestand.

| Van | Actie | Bestemming en effect |
| --- | --- | --- |
| Annoteren | Open een opgeslagen kaart | De exacte annotatie en revisie openen. Bewaar de plek in het document of in de lijst. |
| Opgeslagen kaart | Sluit kaart | Vanuit Annoteren terug naar de vorige plek met de geopende kaart losgelaten. Vanuit een bevinding terug naar die bevinding. Vanuit Review terug naar het betreffende KO met de eerdere selectie of filters. Zonder bekende herkomst terug naar Annoteren in hetzelfde document. |
| Opgeslagen kaart | Nieuwe annotatie | Open een leeg invoerveld op de gekozen bronplek. Een identificatie voor een nieuw concept blijft lokaal tot de eerste bedoelde opslag. |
| Documentcontrole | Terug naar annoteren | Open de bron op de laatst gekozen sectie of de passage van de bevinding. Bij een directe link zonder aanknopingspunt opent de eerste beschikbare sectie. De controleronde en bevestigde dekking blijven behouden. |
| Annoteren tijdens een bestaande controle | Naar Documentcontrole | Hervat de bestaande ronde en lees de actuele bevindingen. Een inhoudelijke wijziging maakt alleen de geraakte sectiebevestiging opnieuw nodig volgens het bestaande contract. |
| Documentcontrole | Afronden en bouwen | De bestaande writer controleert de huidige generatie, dekking, rechten en revisie en reserveert één poging. Toon de ontvangstbevestiging voor dezelfde poging bij een herhaling. |

Geef een terugactie zichtbaar op de kaart en in de controlekop, voor desktop, mobiel en toetsenbord. Laat de actieve stap de zichtbare bestemming volgen. Toon een bestaande controle of bouw als werkstatus wanneer die relevant is. Werk de toegankelijke status van de links ook bij zodra opslaan of controleren eindigt. Een nieuwe bestemming krijgt een eigen browserhistorie-ingang. Verversen en rechtstreeks openen herstellen dezelfde bestemming. Gebruik een herkenbare terugbestemming binnen Metis. Behoud bestaande links met `annotation` en `overview=true`. Een ontbrekende annotatie krijgt een gerichte melding. Bij ingetrokken toegang volgt een nieuwe rechtencontrole voordat beschermde inhoud wordt getoond. Tijdens een lopende bouw of op een gepubliceerde revisie blijft de toegestane lees- of correctieroute bereikbaar. Iedere wijziging en herbouw gebruikt de bestaande bevoegde writer.

**Opslag bij sluiten.** Een schone kaart sluit zonder POST, nieuwe annotatierevisie, statuswijziging, voorstel of bouw. De huidige editor verstuurt wijzigingen ook automatisch na circa 600 ms. Een reeds bevestigd concept blijft bij sluiten als concept bewaard. Een alleen lokale selectie kan de gebruiker meenemen of expliciet verwerpen. Bij een lopende schrijfactie blijft het werk beschikbaar totdat de ontvangstbevestiging binnen is. Bij een verloren antwoord vergelijkt Metis dezelfde opdracht-ID en de versie met de server. Bij onbereikbaarheid blijft het lokale werk zichtbaar en kan de gebruiker opnieuw proberen. Een oudere browserreactie mag een inmiddels gesloten of andere kaart niet openen, verplaatsen of overschrijven. Bij een schrijfconflict zijn beide versies beschikbaar voor vergelijking. Wisselen van scherm markeert een concept nooit als gereed. De bestaande browsertest voor opgeslagen annotaties slaagde op deze release, inclusief verbindingsverlies tijdens opslaan en herstel via dezelfde werkplek. De terugactie moet die bescherming ook krijgen. [Bestaande opslag- en herstelproef](../../tests/browser_saved_annotations_check.cjs)

## Wachttijd bij Annoteren

Productietelemetrie van 1.1.645. Tijden zijn serverduur. MB is decimaal en betreft JSON die de applicatie uit de database leest. Het bestand bevat geen browsermeetpunt voor het eerste werkelijk selecteerbare teken.

| Verzoek | Aantal | Duur | DB-JSON per aanvraag | SQL / verbindingen |
| --- | ---: | --- | ---: | ---: |
| Editor openen | 4 | mediaan 3,19 s, bereik 2,99–3,68 s | 9,26 MB | 25 / 11 |
| Automatisch passagevoorstel | 4 | mediaan 10,10 s, bereik 8,19–14,24 s | 18,51 MB | 25 / 9 |
| Editorstatus lezen (`GET /annotations/api`) | 1 | 8,97 s | 9,51 MB | 34 / 8 |

Een opening en het daaropvolgende voorstel waren samen goed voor 50 SQL-opdrachten en 27,77 MB DB-JSON, exclusief statische bestanden. De werkplek haalt de voorbereide extractie, alle actuele annotaties en alle historische objectpayloads van het gekozen document op om de huidige bindingen en versie af te leiden. De HTML en de editorstate dragen beide tekstgegevens. De suggestieroute bouwt dit overzicht eenmaal vóór en eenmaal na de modelaanroep op om de geldigheid te toetsen. In een lokale browserproef hield ik het voorstelverzoek open. De gebruiker kon met het toetsenbord vijf tekens selecteren en de rol Uitspraak kiezen. De voorstelduur kan dus niet volledig bij de wachttijd tot handmatig annoteren worden opgeteld. De productie-export meet de duur van het model zelf niet afzonderlijk. [Editoroverzicht](../../src/vorming/human_annotation_v1.py) · [Passagevoorstel](../../src/vorming/human_annotation_passage_offer.py)

Bij deze lezing van de editorstatus duurde de bronvoorbereiding 5,86 s. Daarbinnen zaten vier opbouwen van bronblokken, samen 3,27 s. De export bevat nul opslagverzoeken (`POST /annotations/api`). De duur van opslaan op productie is onbekend. In dezelfde export duurden twee Review-overzichten minder dan 0,80 s, één documentdetail 5,69 s en één bezoek aan Publicatie 0,42 s. Deze kleine aantallen laten geen voor-na-uitspraak over die pagina’s toe. [Correctie op basis van de productie-export](https://github.com/WilliamGomes41/Metis-DS/issues/1237#issuecomment-7325746759)

**Ontwerp voor de kritieke klik.** Vraag actuele rechten en de versie van precies het gekozen document op. Lever eerst de bevestigde structuur, een begrensd venster rond de gevraagde passage en de benodigde kaartgegevens. Gebruik stabiele blok-ID’s, Unicode-codepuntposities en quotehashes. Een directe link naar een late passage haalt juist dát venster op. Laad volgende secties en gepagineerde samenvattingen van andere kaarten bij navigatie of na de eerste selectie. De volledige bron blijft bereikbaar, inclusief zoeken en selecteren over sectiegrenzen. Hergebruik gecontroleerde, onveranderlijke bronblokken op extractiehash en normalisatieversie. De huidige opslag van afgeleide bronweergaven is één JSONB-payload. Controleer met bytes en queryplannen of selectief ophalen echt begrensd is. Als aanvulling nodig is, maak alleen een afgeleide, herbouwbare index op bronblokken. Oude voorbereide bronnen krijgen een eenmalige, herhaalbare opbouw per bronversie vanuit hun bestaande extractie. Wacht daar bij een historische bron expliciet op zolang de gevraagde passage nog geen exact bewijs heeft. Meet die eerste opening apart.

Lees de actuele bron- en objectbinding van de geselecteerde annotatie zonder de volledige revisiehistorie te transporteren. Laat een gewenste suggestie pas starten zodra tekstselectie werkt. Gebruik voor de suggestie uitsluitend het relevante venster en de al gedekte bereiken. Controleer na het modelantwoord toegang en dezelfde basis van bronversie, extractiehash, normalisatie, annotatiegeneratie en objectrevisie met een lichte herlezing. Laat een verouderd antwoord vervallen en voorkom dubbele aanvragen voor dezelfde kaart en basis. Bij opslaan valideert de bestaande schrijver de exacte geraakte bereiken, hun hash, rechten en de verwachte revisies tegen dezelfde bron. Hergebruik de geverifieerde bronweergave en verplaats uitsluitend onafhankelijk werk van de schrijfactie af. Wacht met ‘opgeslagen’ op de duurzame ontvangstbevestiging. Bewaak ook werk dat na het scherm doorgaat, met bijzondere aandacht voor CPU, databaseverbindingen en de tweede gebruiker tijdens een lange bronvoorbereiding.

## Bewijs en vrijgave

1. **Telling.** Toets kaart, tabel, doorklik en export op dezelfde documentselectie en peiltijd. Eén opgeslagen uitspraak met meerdere kernbereiken en bijbehorende context of onderbouwing geeft **1 / 0 / 0**. Een mislukte eerste bouw en een nieuwe poging tellen pas mee na activatie. Dan volgt **1 / 1 / 0**. Correctie, herbouw en review behouden één uitspraak en één KO. De exacte actieve publicatie geeft **1 / 1 / 1**. Test ook een ingetrokken publicatie, een vervangende bronversie, een nog ongepubliceerd KO naast een gepubliceerd KO, dubbele ontvangst, ontbrekend bewijs en ingetrokken inzage. Controleer dat een opgeslagen uitspraakconcept met kern meetelt, en dat een ingetrokken concept, een voorstel en een expliciet bronbesluit elk nul bijdragen. De actuele productmetric heeft geen passageteller. Herleid de historische 25 afzonderlijk met het oorspronkelijke rapport.
2. **Navigatie.** Controleer de ingangen vanuit Vorming, de lijst met opgeslagen annotaties, een tekstmarkering, een reviewcorrectie, een directe link en een bevinding. Oefen sluiten bij schone kaart, bevestigde autoconceptopslag, alleen lokale selectie, verbroken verbinding vóór verzenden en ná servercommit, twee tabbladen, lopende bouw, gepubliceerde versie en ingetrokken toegang. Controleer browser Terug/Vooruit, herladen, toetsenbord en 390/1.440 px. Navigeren op een schone kaart geeft nul schrijfopdrachten, nul nieuwe annotatierevisies en nul bouwpogingen. De volgende echte selectie hoort bij de bedoelde kaart. Exacte passage, focus en onafhankelijke sectiedekking blijven aantoonbaar juist.
3. **Productiesnelheid.** Leg klik, eerste geselecteerde teken met werkende rolkeuze, eventuele voorstelstart/-einde en duurzame opslag afzonderlijk vast, onder één interactie-ID zonder brontekst. Vergelijk vóór en na met dezelfde representatieve lange bron en rollen. Neem 1 en 27 gevormde documenten, weinig en veel KO’s in het geopende document, koude en warme browser, en een tweede gebruiker die gelijktijdig een lange bron voorbereidt. Tien verse bronversies toetsen het bestaande criterium van mediaan maximaal 1 s van vastgelegde bron tot zichtbare inhoudsopgave. Voor een voorbereide bron stel ik bij minstens 40 herhalingen per beoordeelde conditie mediaan maximaal 1 s en p95 maximaal 2 s voor van klik tot correcte tekstselectie. Laat de test zodra het kan een echte selectie en rolkeuze uitvoeren, zodat menselijke leestijd de meting niet bepaalt. De bestaande serverroute alleen moet hiervoor al minimaal 2,19 s of 68,7% korter worden. Toets apart dezelfde voorgestelde tijden van expliciete opslag tot ontvangstbevestiging. Verifieer nul nieuwe extracties en bouwopdrachten op heropening. Bewijs blijft afhankelijk van meting onder representatieve productiecondities.
4. **Kwaliteitssnelheid.** Herhaal de 1/27-proef, het lege cohort en de wijziging van één document op beide leesroutes. Voorgesteld gebruikscriterium bij een actuele meting is een doorklik naar een gevuld en bedienbaar overzicht binnen 1 s mediaan en 2 s p95 onder dezelfde representatieve omstandigheden. Het openen van een actueel overzicht en het openen van een oude rapportkop vragen geen volledige bronlezing. Verifieer naast tijd ook bron-ID’s, queryaantallen, DB-JSON en rapportomvang. Eis dat na één wijziging de juiste cijfers voor die bron zichtbaar worden en dat gewijzigde rechten onmiddellijk gelden.
5. **Volgorde.** Vervang de actuele passageteller door de keten van uitspraken, gebouwde KO’s en hun publicatiestatus. Toets de drie aantallen aan de onderliggende identiteiten. De herleiding van het eerdere cijfer kan zelfstandig plaatsvinden zodra het bewaarde rapport beschikbaar is. Herstel de twee terugwegen als één werkplek. Splits de editor-, voorstel- en opslaglezingen en meet het effect per stap. Een eventuele nieuwe bronindex is afgeleid en herbouwbaar. Schakel terug naar de bestaande lezer bij onjuiste ankers of bindingsverschillen. Sluit een werkpakket pas met het bewijs voor de eigen gebruikershandeling.

Het ontwerp en de projectkoppeling in deze PR vallen onder change class C en rewrite risk none. Het navigatie- en leeswerk binnen de bestaande schrijvers is voorzien als B. Een uitvoeringsslice die een duurzame identiteit, schrijver of publicatievoorwaarde verandert, vereist een eigen Class A-ontwerp. De productietelling, de browserduur op de gemelde klik en de voorgestelde bovengrenzen zijn nog niet in productie geaccepteerd. [Prestatieplan #1219](https://github.com/WilliamGomes41/Metis-DS/issues/1219) · [Bestaande eerste-openingproef](https://github.com/WilliamGomes41/Metis-DS/pull/1234) · [Bestaande overlapproef](https://github.com/WilliamGomes41/Metis-DS/pull/1236)

### Reproduceer de oude passageteller

Onderstaande proef draait met de testafhankelijkheden van commit `38412f7` en `PYTHONPATH=.:tests`. De repositoryfixture levert een lokaal modelantwoord en volledig herleidbare testfragmenten. Per bron wordt uitsluitend de gevormde restpassage met haar oorspronkelijke bronbewijs aan beide lezers aangeboden.

```python
from src.publication.publication_readiness_v1 import review_followup_queues
from src.settings.quality_metrics_v1 import build_report
from src.vorming.passage_register_v1 import apply_passage_register
from tests.test_recommendation_context_v3 import prepare, source

as_of = "2026-12-01T12:00:00+00:00"
for required in (0, 1, 25):
    documents = []
    actual = 0
    for index in range(25):
        core = "Gebruik geen zalf"
        rest = (f"Er is een extra gebruiksregel bij omstandigheid {index}."
                if index < required else f"Versie: {index + 1}.2")
        fragments = source(core) + [
            {**source(rest)[0], "fragment_id": "rest", "fragment_hash": "rest-hash"}
        ]
        _, rows, _, fragments = prepare(core, fragments=fragments, include_context=False)
        records = [row for row in apply_passage_register(rows)
                   if row.get("content", {}).get("clean_text") == rest]
        assert len(records) == 1
        queues = review_followup_queues(records, review_path="richtlijn",
                                        bindings=[], fragments=fragments)
        actual += len(queues["disposition"])
        documents.append({
            "envelope": {"snapshot_id": f"bron-{index}", "class": "richtlijn", "acquired_at": as_of},
            "objects": records, "events": [], "bindings": [], "fragments": fragments,
        })
    shown = build_report(documents, as_of=as_of)["open_passages"]
    assert (shown, actual) == (25, required)
    print(shown, actual)
```
