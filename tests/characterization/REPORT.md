# Karakterisering ingest en reviewruimte

## Document- en taakopslag op 1/1 (MET-265)

Op `b68830df` slaagden de 35 scenario’s met Python 3.12 en PostgreSQL.
In `operations_console_v1.py` vervielen vier terugvalkeuzes en een dubbele
documentopvraag. De meting ging van 495 naar 490 uitgevoerde regels en van
276 naar 272 niet-uitgevoerde regels. De aantallen vertakkingen gingen van
86 naar 82 uitgevoerd en van 144 naar 140 gemist. Alle ongewijzigde regels
behielden hun dekkingsstatus. De twee vereenvoudigde boomkeuzes werden
beide uitgevoerd. De overige twaalf modules en alle schermreferenties bleven gelijk.

## Bronherstel bij compacte opslag (MET-456)

Alle 35 scenario’s slaagden met Python 3.12 en PostgreSQL. Alleen de AST-hash van
`source_selection_ui_v1.py` veranderde. De 145 uitgevoerde regels en 30 uitgevoerde
vertakkingen bleven gelijk. De overige twaalf modules zijn ongewijzigd.
De herstelproef in `tests/test_source_recovery_workplace.py` controleert de
paginaverantwoording met compacte opslag, een onbevoegde gebruiker en herstart.

## Standaardweergave van Nox (MET-360)

De 35 karakteriseringsproeven slaagden op PostgreSQL na herstel van de
standaardweergave. Bij de 19 getroffen HTML-referenties veranderde alleen
de versie van `/brand/care-companion.js` van `829eec2c4726a53b` in
`29c1e0beee8643ad`. Beide waarden zijn de eerste zestien hexadecimale
tekens van de SHA-256 van het bijbehorende script. Een vergelijking na
terugvervanging van die versie gaf voor alle 19 bestanden identieke bytes.

Zonder uitgeschakelde functies ontbreekt het attribuut `data-disabled`.
De proef `tests/test_nox_safety.py::test_rollback` controleert de drie
afzonderlijke uitschakelopties in Chromium. De dekkingsreferentie voor
de dertien gemeten modules is ongewijzigd.

## Dekkingsmeting (MET-359)

De referentie meet 35 scenario’s op PostgreSQL met de productcode van
`7886ce07ea26d413bbc5a0f99d05fa639ec9f540`. De dertien modules onder `MODULES`
in `check_evidence.py` bepalen zowel de meetopdracht als de verwachte bestanden.

De hermeting met Python 3.12 voor MET-359 gaf dezelfde uitgevoerde en
ontbrekende regels en vertakkingen als de vorige referentie op `7fbe93aa`.
Alleen de AST-hash van `src/console/origin_policy.py` veranderde door toevoeging
van `/raad/transcriptie` aan de herkomstcontrole. De 35 scenario’s bewijzen de
werking van die nieuwe route niet. De gerichte test
[`test_disabled_and_denied`](../test_nox_transcription.py) controleert onder
meer de weigering van een POST zonder herkomst.

- `test_review_room.py` oefent de reviewruimte, index, eerste kaart en broncontext.
- `test_review_overview.py` oefent de index, inventaris, werkbord en proportionele
  review. De routetabel controleert de registratie in de app. Beide suites
  gebruiken de console. Registratie bewijst geen uitvoering van elke handler.
  Voor `second_review_ui_v1` zijn 26 regels en nul vertakkingen geraakt.
- `test_source_selection.py` vraagt het overzicht via `source_selection_ui_v1`
  op bij twee toestanden van de verwerking.

De controle vergelijkt per bestand de Python-AST en alle geraakte en gemiste
regels en vertakkingen (`van:naar`). Alleen opmaak wijzigen met dezelfde
regelposities en logica vereist geen nieuwe referentie. Ontbrekend bewijs en
afwijkingen blokkeren de controle. De mutatieproef behoudt haar eigen 23
verwachte rode gevallen van 24. Het historische verslag hieronder verwijst
naar de [oorspronkelijke bereiken](https://github.com/WilliamGomes41/Metis-DS/blob/131685bb774b3081c5389345a7f56075de1120be/tests/characterization/coverage_baseline.json).

### Hermeting van accountbeheer (MET-368)

Alle 35 scenario’s slagen. Alleen de meting van `operations_console_v1.py`
verandert. De verplaatsing van `create_managed_account` naar de bestaande
identiteitsmodule verwijdert één geraakte definitieregel en twee ongeraakte
regels uit het meetbereik. Alle overige regels en alle takken komen na de
verschuiving van twaalf regels exact overeen met de vorige meting. De
accountproeven in `tests/test_console_auth_composition.py` en
`tests/test_v212_kernel_v211_ingest_v210_console.py` toetsen het gedrag
van de verplaatste methode rechtstreeks.

### Hermeting van de reviewweergave (MET-370)

Alle 35 scenario’s behouden hun verwachte uitvoer. De index, inventaris en
proportionele review geven navigatiegegevens door met dezelfde aantallen
geraakte regels en takken. De eerste kaart krijgt één extra import voor de
gedeelde vraagtekst. In de reviewruimte stijgt het aantal geraakte regels
van 103 naar 106 en het aantal geraakte takken van 31 naar 32. De vijf extra
ongemeten regels bouwen de teruglink voor het werkbord. De HTTP-proeven in
`tests/test_review_direct_workspace_v1.py` controleren die bestemming.

Het werkbord verliest de import voor reguliere expressies en de nabewerking
van HTML. Het houdt 253 geraakte regels en 55 geraakte takken. De bronselectie
geeft de opslagstatus door aan de renderer. Drie ongeraakte regels en twee
ongeraakte takken voor tekstvervanging vervallen. De proef in
`tests/test_review_explicit_rendering.py` controleert zowel de opslagmelding
als de weigering. De overige modules leveren identieke meetgegevens.

### Hermeting van de Origin-controle (MET-369)

De 35 PostgreSQL-scenario’s behouden hun verwachte uitvoer. De routetabel
bouwt de console zonder vaste publieke origin. De daarbij geraakte tak
verhuist van `operations_console_app.py` naar `console/origin_policy.py`
(regels 7–8). De app houdt 102 geraakte regels en drie geraakte takken.
De meting volgt ook de nieuwe module met negen geraakte regels en één
geraakte tak. De overige elf modules geven identieke resultaten.

Het registreren van routes voert de middleware zelf niet uit. De HTTP-proeven
in `tests/test_console_origin.py`, `tests/test_metis_mcp_v1.py` en
`tests/test_view_check_postgres.py` toetsen afzonderlijk de verzoeken met
een ontbrekende, afwijkende en toegestane Origin.

### Hermeting na de verhuizing van consoleroutes (MET-281)

In [#1560](https://github.com/WilliamGomes41/Metis-DS/pull/1560) verhuisden drie
imports en drie aanroepen voor Inzicht naar `src/console/insight_routes.py`.
De meting volgt dit bestand nu ook. Alle negen uitvoerbare regels zijn geraakt,
waaronder de drie registraties. In `operations_console_app.py` vervangen één
import en één aanroep de zes verplaatste regels. Daardoor daalt het aantal
uitgevoerde regels van 106 naar 102. Na correctie voor de verschoven
regelnummers blijven alle overige regels, de 81 gemiste regels en de vier
geraakte en 40 gemiste vertakkingen gelijk. De andere tien modules leveren
identiek bewijs. De registratieproef meet geen afzonderlijke handleruitvoering.

### Hermeting voor MET-344

Dezelfde 35 scenario’s raken in `source_selection_ui_v1.py` de nieuwe
controle op onbevestigd bronbewijs en het pad zonder waarschuwing. Het aantal
geraakte regels stijgt van 144 naar 145 en het aantal geraakte takken van
29 naar 30. De melding zelf en de tak ernaartoe vallen buiten de twee
overzichtsscenario’s. Daardoor stijgen de gemiste regels van 361 naar 362
en de gemiste takken van 169 naar 170. De detailweergave is apart in
Chromium gecontroleerd met één en twee onverifieerbare kandidaten.
Na correctie voor regelverschuivingen is de overige dekking gelijk.
De elf andere modules en de mutatieverwachtingen zijn ongewijzigd.

### Hermeting voor MET-333

[PR #1604](https://github.com/WilliamGomes41/Metis-DS/pull/1604) laat de
reviewknop de persoonlijke werkvoorraad volgen. Dezelfde 35 scenario’s zijn
opnieuw gemeten met Python 3.12.14 en coverage.py 7.13.3. De tien overige
modules en de verwachte uitkomsten van de mutatieproef zijn ongewijzigd.

- In `review_workboard_v1.py` stijgt het aantal geraakte regels van 253 naar
  254 door de definitie van `personal_review_href`. De 55 geraakte takken
  blijven gelijk. De functie zelf voegt vier ongeraakte regels en twee
  ongeraakte takken toe aan deze meting.
- In `source_selection_ui_v1.py` stijgt het aantal geraakte regels van 143
  naar 144 door de import. De initialisatie van de knop vervangt de oude
  voorwaarde. De 29 geraakte takken blijven gelijk. De detailpagina toetst
  nu de persoonlijke bestemming waar de boomroute eerder een link afdwong.
  De twee overzichtsscenario’s openen deze detailpagina niet.

`tests/test_formation_review_action.py` toetst buiten de karakteriseringssuite
de bestemming voor een bevoegde en een onbevoegde gebruiker, ontbrekend
bronbewijs, gemengde resultaten en de overdracht tussen beoordelaars.

### Hermeting na MET-301

In [#1536](https://github.com/WilliamGomes41/Metis-DS/pull/1536) verhuisde
het maken van het ontvangstbewijs naar documentregistratie. Daardoor telt
`operations_console_v1.py` 498 uitgevoerde regels in plaats van 500. De
307 gemiste regels, 82 uitgevoerde en 154 gemiste vertakkingen blijven na
correctie voor de verschoven regelnummers gelijk. De andere tien modules
leverden identiek bewijs. De nieuwe locatie van de kopieerfunctie valt buiten
deze elf modules. De publieke ontvangstproef in `tests/test_initial_formation.py`
controleert de afscherming van replaygegevens en de onafhankelijkheid van de kopie.

### Opnieuw meten

Gebruik een schone commit, Python 3.12 en de vastgelegde ontwikkeldependencies.
Voer in de hoofdmap met de tijdelijke PostgreSQL uit.

```bash
set -e
mkdir -p output
checker=tests/characterization/check_evidence.py
report=output/characterization-coverage.json
python -m coverage run --branch --source="$(python "$checker" sources)" -m pytest -q tests/characterization
python -m coverage json -o "$report"
python "$checker" reference "$report" "$(git rev-parse HEAD)" > output/candidate.json
diff -u tests/characterization/coverage_baseline.json output/candidate.json
```

Een verschil geeft exitcode 1. Controleer in het rapport welke regels en takken
veranderen. Herstel ontbrekende scenario’s en verantwoord de verschillen in de
PR. Vervang de referentie alleen na deze beoordeling. Draai aansluitend
`python tests/characterization/check_evidence.py coverage output/characterization-coverage.json`.
CI publiceert het rapport in het artefact `characterization-evidence`. Koppel
de run van de geteste commit bij de overdracht.

## Historische meting

Change class: C
Promise: Het huidige gedrag van ingest en de reviewruimte vastleggen zonder productcode te wijzigen.
Proof: 111 exacte golden-cases, gemeten takdekking, tijdelijke éénpuntsmutaties en opnieuw groene tests na herstel.
Touches lifecycle invariants: no
Rewrite risk: none

Basis: `e5573878a5bed4a885c6896f88fcb515f964a9d7`, de laatste opgehaalde `main` bij de start op 17 oktober 2026. Branch: `test/characterize-ingest-and-review-room`. Alleen nieuwe bestanden onder `tests/characterization/`. Productcode, bestaande tests en configuratie zijn ongewijzigd. Geen PR; geen deployment.

> **D6b:** `test_ingest.py`, `test_ingest_boundaries.py` en hun goldens legden de JSON-bestandsboom van de verwijderde bestandsopstelling vast en zijn met die opstelling verwijderd. De reviewruimte-goldens draaien op PostgreSQL en blijven. Dit rapport blijft het historische bewijs van die oorspronkelijke run.

## Bestanden en scenario's

| Bestand/groep | Cases | Wat is vastgelegd |
| --- | ---: | --- |
| `test_ingest.py` | 30 | Invoerweigeringen, reviewkeuze/policy, bestandclassificatie, normale ingest, ontvangst en commando-identiteit. |
| `test_ingest_boundaries.py` | 54 | Lokale/immutable opslagadapter, boom/PDF-classificatie, offline URL-fetch, nieuwe versie, replay, begrensde verwerking, beide deadlines, commitfouten en concurrerende/idempotente ontvangst. |
| `test_review_room.py` | 27 | Lege lijst, documentkeuze, index/detail/history/batch, meegegeven snapshot, rollen/publicatie, context/conflict, tweede onafhankelijke review en foutuitkomsten. |
| `golden/ingest/*.json` | 30 | Exacte return/fout, envelope(s), alle opgeslagen JSON/JSONL-objecten en bronbestanden (lengte/checksum). |
| `golden/ingest_boundaries/*.json` | 54 | Ook de achtergebleven duurzame toestand na fout, onderbreking of concurrentie. |
| `golden/review_room/*.json` | 27 | Volledige HTML of exact fouttype/foutcode; geen selectie van alleen losse tekstfragmenten. |
| `support.py`, `conftest.py`, `__init__.py` | — | Synthetische identiteiten zonder wachtwoorden/tokens, echte lokale opslag, vaste klok/UUID's, netwerkguard, golden-vergelijking en optionele mutatieproef. |
| `coverage_baseline.json` | — | Uitgevoerde regels/arcs, ontbrekende regels/arcs, bronhashes, uitslagen en namen van rode mutant-cases. |
| `REPORT.md` | — | Dit verslag, beperkingen en reproduceerbare opdrachten. |

Alle 111 cases vergelijken hun geobserveerde uitkomst exact met een vooraf opgeslagen golden. De fixtures karakteriseren het bestaande gedrag, ook wanneer dat een weigering of exception is; zij bewijzen niet dat het bestaande gedrag inhoudelijk gewenst is.

De ingevoerde tekst, namen, bestanden, boomdata, opdracht-ID's en example.test-URL's zijn volledig synthetisch. Accounts bevatten alleen identiteit/rollen; er worden geen wachtwoorden, API-sleutels of sessies aangemaakt. De broncode van de geteste functies wordt niet nagemaakt: echte ingest, transform, toelatingspoort, opslag, reviewroutering en HTML-renderers blijven actief. Alleen externe afhankelijkheden en expliciete fout-/racegrenzen krijgen gecontroleerde offline invulling. Reviewkandidaten worden door de bestaande deterministische materialisatie aangemaakt.

Normalisatie beperkt zich tot het tijdelijke pad (`<TMP>`) en de Python-versiestring (`<PYTHON>`). Tijd/UUID/runtime-identiteit worden als omgevingsinput vastgezet; inhoud, toestand, object-ID's, hashes, volgorde, HTML, foutcodes en concurrentie-uitkomsten worden vergeleken. Er wordt geen HTML-witruimte verwijderd en geen ontbrekend veld genegeerd. De normale testopdracht schrijft geen goldens. `--record-characterization` is een expliciete onderhoudsoptie en wordt geweigerd samen met een mutatie.

## Resultaat en dekking per regelbereik

Lokale runtime: Python 3.12.14, pytest 9.0.2, coverage.py 7.13.3. De gemeten 111 cases zijn uitgevoerd op de ongewijzigde productcode van de genoemde main-tip. Nul failures, nul errors, nul skips. Na beide mutatieproeven zijn dezelfde 111 cases opnieuw groen.

| Doelbereik | Uitgevoerde statements | Uitgevoerde branch-arcs | Niet uitgevoerd |
| --- | ---: | ---: | --- |
| `operations_console_v1.py:1691–2087` | 241/243 (99,18%) | 117/118 (99,15%) | Regels 1778–1779; arc 1904 → 1907. Zie OPEN-C01/C02. |
| `operations_console_app.py:3448–3649` | 70/74 (94,59%) | 40/40 (100%) | Regels 3533–3534 en 3575–3576. Zie OPEN-C03/C04. |

Dit zijn alleen de gevraagde bereiken, geen percentages over de volledige bestanden. Coverage.py telt exceptionhandlers en sommige éénregelige conditionele expressies niet als afzonderlijke branch-arcs. Daarom staan ook de gemotiveerd niet uitvoerbare exception- en ternary-armen expliciet in de OPENVRAAG-lijst. De fysieke regels bevatten daarnaast signatures, commentaar en witregels; die tellen niet als executable statements. Een volledig overzicht van gemeten regels/arcs staat in `coverage_baseline.json`.

De normale run weigert DNS/socketverbindingen, UDP-verzendingen en het starten van providerprocessen. Er zijn geen live cloud-, model-, URL- of databaseverbindingen gebruikt. De URL-fetchcases lezen uitsluitend meegegeven bytes via een lokale functie. De immutable adapter houdt uitsluitend fixturebytes in geheugen. De lokale bestanden zijn echte tijdelijke bestanden; de bestaande atomische commits/CAS blijven actief. Gecontroleerde stale reads simuleren een tweede schrijver; dit is geen bewijs van echte PostgreSQL-concurrentie.

## Mutatiebewijs en herstel

Er is één lokale mutatie per doelbereik uitgevoerd, elk afzonderlijk en uitsluitend in het geheugen:

| Mutatie | Enkele gewijzigde expressie | Uitkomst |
| --- | --- | --- |
| Ingest | De waarde `CAPTURED` in de nieuw opgebouwde envelope wordt `characterization-mutated-state`. | 46/84 ingest-cases rood op de golden-vergelijking; 38 voor deze toestand ongewijzigde weigeringen/fouten blijven groen. Exitcode 1, nul setup-errors. |
| Reviewruimte | Alleen `<h1>Review</h1>` wordt `<h1>Mutated review</h1>`. | 24/27 review-cases rood op de HTML-golden; de drie foutuitkomsten die geen HTML produceren blijven groen. Exitcode 1, nul setup-errors. |

De AST-mutator controleert dat precies één expressie verandert. De oorspronkelijke decoratoren blijven toegepast. Pytest herstelt de functie na iedere case met `monkeypatch`; het proces eindigt daarna. De productbestanden worden tijdens de mutatieproef nooit op schijf gewijzigd. Na herstel: **111/111 groen**, nul errors/skips. Een Git-/bronhashvergelijking bevestigt dat beide productbestanden en alle andere productcode gelijk zijn aan main.

Dit is concreet bewijs dat de goldens deze gedragswijzigingen detecteren. Het is geen bewijs dat iedere denkbare wijziging in niet-uitgevoerde of niet-geobserveerde omstandigheden wordt gedetecteerd. Een test van een geweigerde invoer hoeft niet rood te worden door een wijziging van een succesvolle opslagroute; hij moet zijn eigen veranderde uitkomst detecteren.

## OPENVRAAG-lijst

| ID | Locatie | Waarom niet uitgevoerd / afbakening |
| --- | --- | --- |
| OPEN-C01 | Ingest 1778–1779 | `validate_configuration` kan hier onder de huidige ondersteunde contracten niet weigeren: `_resolve_named_reviewers` heeft bestaande, toegestane menselijke reviewers en minstens één ander dan de uploader afgedwongen; `legacy_default` maakt daarna de vaste geldige one_other-configuratie. Een exception afdwingen door de validator zelf te vervangen zou geen bereikbare huidige invoer bewijzen. Onverwachte contractbreuk van deze helper blijft open. |
| OPEN-C02 | Ingest arc 1904 → 1907 | De `elif review_policy is not None` kan hier niet false zijn: zonder policy is eerder een gevalideerde legacy-configuratie opgebouwd, waardoor de voorgaande `if review_configuration is not None` true is; met een policy is deze elif true. De combinatie beide None kan deze plaats niet bereiken. |
| OPEN-C03 | Reviewruimte 3533–3534 | De bovenliggende `except AttributeError` is niet bereikbaar via de huidige `_review_bindings`: die helper vangt AttributeError zelf af en retourneert None. Er is geen helper vervangen om dit kunstmatig te laten tellen als productiepad. |
| OPEN-C04 | Reviewruimte 3575–3576 | Dezelfde reeds intern opgevangen AttributeError voor de detailroute. De legacy-case legt ook de huidige latere AttributeError van de gewone reviewkaart vast; dat maakt deze buitenste catch nog niet bereikbaar. |
| OPEN-C05 | Ingest 1919/1931 en 1947/1968/2085 | Dode armen van inline conditionals: binnen `_receive_only` is de gewone `_receipt`-arm onmogelijk; na de onvoorwaardelijk terugkerende ontvangsttak is de `_durable_receipt`-arm onmogelijk. Coverage.py meet hiervoor geen afzonderlijke armdekking. De bereikbare armen zijn wel uitgevoerd. |
| OPEN-C06 | Externe topologieën | Echte PostgreSQL-transacties, cloudopslag en Docling/providerprocessen vallen buiten de uitdrukkelijk offline karakterisering. Hun I/O-semantiek wordt niet bewezen door de lokale adapter of foutinjectie. Dit is een bewijsgrens, geen gevonden onbereikbare producttak. |

Geen bereikbare gemeten if/loop-arc is ongedekt gelaten. Deze OPENVRAGEN geven geen toestemming productcode te verwijderen of te wijzigen.

## Geprobeerd en mislukt

1. De eerste tweede-reviewfixtures gebruikten een deterministisch ongevormd bronobject; dat opende terecht bronherstel in plaats van de bedoelde reviewroute. De fixture is opgebouwd via echte semantische bronselectie en de bestaande deterministische candidate creator; daarna zijn de actionable en niet-onafhankelijke tweede-reviewtakken daadwerkelijk gemeten.
2. De eerste begrensde ingest-fixture had identiteiten alleen in geheugen. De bestaande actuele autorisatie leest accounts van schijf en gaf `unknown_account`. Er is daarna uitsluitend synthetische, credentialvrije accountmetadata in de tijdelijke lokale store gezet; de uiteindelijke goldens bewijzen de bedoelde persist/deadline-/commitpaden.
3. Een eerste klokfixture probeerde een module-attribuut `time` te patchen dat lokaal in een functie geïmporteerd wordt. Dat gaf setup-errors. De definitieve fixture fixeert alleen wall-clockinput; deadlines gebruiken dezelfde echte monotone klok, met gecontroleerde overschrijding op de twee geteste checks.
4. Een te vroeg geïnstalleerde procesguard blokkeerde het lokale `uname -p` waarmee een geïmporteerde SDK platformmetadata leest. Dit was geen netwerkverbinding. De procesguard is na de imports geplaatst; socket/DNS-guards staan tijdens de imports al aan. De definitieve runs hebben nul setup-errors.
5. De twee rode mutatieruns zijn bewust mislukt (exitcode 1) door veranderde golden-uitkomsten; zij zijn geen productfouten. De snapshots zijn tijdens die runs niet bijgewerkt. De daaropvolgende normale run is weer geheel groen.

## Reproduceren

```sh
python -m pytest -q tests/characterization
python -m coverage run --branch --source=src.operations_console_v1,src.operations_console_app -m pytest -q tests/characterization
python -m coverage json -o /tmp/characterization-coverage.json

# Verwacht rood, exitcode 1; slechts één expressie per run, geen bronbestand wijzigt:
python -m pytest -q tests/characterization/test_ingest.py tests/characterization/test_ingest_boundaries.py --characterization-mutation=ingest
python -m pytest -q tests/characterization/test_review_room.py --characterization-mutation=review

# Verwacht weer 111 groen na automatisch herstel:
python -m pytest -q tests/characterization
```

Een golden-update gebeurt uitsluitend bewust met `--record-characterization`, gevolgd door inhoudelijke beoordeling van de gewijzigde golden-bestanden. Aanvullende repositorychecks: repository-preflight PASS, architecture-boundaries PASS, change-contract-validatie PASS, release-control-preflight PASS en de bestaande architectuurtests groen. De volledige bestaande repositorysuite is niet als groen geclaimd; dit bewijs betreft de nieuwe karakteriseringstests en deze afzonderlijke repositorychecks.

### MET-457 · Verwerkingsspoor

De 35 karakteriseringstests blijven groen. In `source_selection_ui_v1.py` stijgt het aantal uitgevoerde regels door de import op moduleniveau van 145 naar 146.
De download valt buiten deze scenario’s. De extra lezing en de controle op een verdwenen document
voegen per saldo vijf onuitgevoerde regels en twee onuitgevoerde takken toe. De volgende routes verschuiven.
De HTTP-tests in `tests/test_processing_trace_compact.py` controleren afzonderlijk de poging na herstart,
de begrenzing van checkpoints en de toegang bij intrekking van een toewijzing.

### MET-265 · Eén schrijfroutine voor nieuwe documenten

Na integratie van #1789 slagen 35 scenario’s met Python 3.12 en PostgreSQL.
Door het verwijderen van de oude aanroep en de opslagkeuze daalt het aantal
uitgevoerde regels in de console van 497 naar 493. Er worden 86 in plaats
van 82 vertakkingen uitgevoerd. Het reviewbord leest de opgeslagen invoer
en gaat van 253 naar 255 uitgevoerde regels en van 55 naar 56 uitgevoerde
vertakkingen. De overige modules en de verwachte schermuitvoer blijven gelijk.

### MET-265 · Alleen taakopslag voor checkpoints en fouten

De 35 scenario’s op commit `7409a008` slagen met PostgreSQL en Python 3.12.
Alleen de console verandert. Daar stijgt het aantal uitgevoerde regels van
493 naar 495 en daalt het aantal gemiste regels van 305 naar 276. De 86
uitgevoerde takken blijven gelijk in aantal. Het aantal gemiste takken
daalt van 150 naar 144. Na correctie voor verschoven regelnummers verliezen
ongewijzigde regels en takken geen dekking. De twee inline schrijvers zijn
verwijderd. De tests in `test_source_dispatch_hardening.py` controleren
afzonderlijk de weigering van een ontbrekende claim en van inline werk.
