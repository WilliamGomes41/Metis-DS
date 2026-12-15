# MET-299 · Besluit na vier PR’s

**Openhouden.** De eerste beoordeling en de correctie hebben elk één publieke ingang.
De workflow start met één laag minder en controleert elk schema één keer.
De resterende regels voor documentinvoer, menselijke beoordeling en versieverschillen
staan nog in OperationsConsole. De volgorde van overerving bepaalt bovendien nog
welke controles voorrang krijgen bij opslag en publicatie. Er is dus onvoldoende
bewijs om MET-299 af te sluiten.

## Metingen

Elke cel vermeldt Azure gevolgd door Durable. De eerste drie stappen gebruiken
de mergecommit op main. De vierde meting hoort bij de PR-versie van dit document.
Gebruik de exacte head uit de PR-beschrijving. De [nulmeting](met299-console-beslisvolgorde.md)
beschrijft de oorspronkelijke beslispaden.

| Versie | Diepte zonder object | Overlap functies | Met descriptors | Extra kritieke definities | Constructors | review_object | correct_object |
|---|---|---|---|---|---|---|---|
| Voor de reeks, fe9dc87e | 15/14 | 27/26 | 29/28 | 13/12 | 6/6 | 4/4 | 3/3 |
| #1521, c8099eca | 15/14 | 27/26 | 29/28 | 13/12 | 6/6 | 4/4 | 3/3 |
| #1522, 53d2c4ba | 15/14 | 26/25 | 28/27 | 10/9 | 6/6 | 1/1 | 3/3 |
| #1523, 1ef02240 | 15/14 | 25/24 | 27/26 | 8/7 | 6/6 | 1/1 | 1/1 |
| Fase 4 | 14/13 | 25/24 | 27/26 | 8/7 | 5/5 | 1/1 | 1/1 |

Gebruik per versie `python scripts/check_console_ownership.py --snapshot`.
Tel voor elke naam in `CRITICAL` alle definities na de eerste. Een overlap kan
een aanvullende controle zijn. Het aantal geeft geen oordeel over de noodzaak.

## Eigenaren en resterende lagen

De eerste eigenaar van alle 23 kritieke namen blijft gelijk. De tabel noemt
elke kritieke naam eenmaal. Het getal tussen haakjes telt de definities
per console waar er meer dan één is. Testnamen verwijzen naar bestanden in
`tests/`. Een test dekt de taak van de laag. Hij bewijst op zichzelf niet dat
overerving nodig is.

| Laag van buiten naar binnen | Kritieke namen en risico bij weglaten | Gedragsproef |
|---|---|---|
| FastBadgePostgresCompleteWorkflow… | Alleen de complete productieklassen mogen de runtime starten | test_718_workflow_topology |
| _PostgresBadgeCountsMixin | Tellingen en publicatiestatus bij de volgende leesopdracht | test_console_badge_counts_postgres |
| _PostgresWorkflowReviewMixin | `object_review_bindings` (2), `_require_review_store_configured` (2). Verkeerde database, gemiste koppelingen of audit | test_665_tier_d_refused_postgres, test_workflow_remaining_cutover_v1 |
| _PostgresWorkflowDocumentsMixin | Actuele documenten en versiecontrole. Weigert zelfstandige documentopslag zonder Review | test_workflow_documents_cutover_v1, test_665_tier_d_refused_postgres |
| _PostgresIdentityMixin | `_require_role` (2). Intrekking van rechten op een andere instantie | test_workflow_identity_postgres_v1 |
| AzureAuthoritativePublicationConsole | Alleen Azure heeft hier `_verify_publication_sources` (2). Controle van Blob-inhoud | test_console_publication_chain |
| DurablePublicationConsole | `_publish_locked` en op Durable ook `_verify_publication_sources` (1). Hergebruik van bestaande uitgave | test_vsa_publish_document_v1 |
| DocumentStatusReadinessMixin | Zichtbare status bij een blokkade | test_vsa_meaningful_document_status_v1 |
| ReviewClosureConsole | `review_object`, `correct_object`, `submit_review_resolution` (2), `_apply_review_submission`, `_submit_review_resolution`. Gewone beoordeling mag geen herstel afdwingen | test_console_decision_order, test_review_closure_v1 |
| PublicationReadinessMixin | `consider_publish` (2), `publication_readiness`, `_read_publication_readiness`. Uitgeversrol en actuele blokkades | test_t12_publication_readiness_authority |
| DeterministicRepairReviewConsole | `_review_with_repair_gate`. Herstel en herbeoordeling moeten bij elkaar blijven | test_review_closure_v1 |
| ClosedLoopReviewConsole | `batch_review_normal_risk` (2), `_correct_source_bound_object`, `_review_with_follow_up`, `_disposition_conflicts`, `technical_publication_readiness` (2). Bronbinding, opvolging, conflicten en rollback | test_console_decision_order, test_review_batch_atomic_postgres |
| ProportionateReviewConsole | Volgorde van de werkvoorraad en geldige batchselectie | test_queue_selection, test_review_batch_atomic_postgres |
| OperationsConsole | `_correct_object_revision`, `_apply_review_decision`, `_require_mutable_working_revision`, `publish`. Verbindt de domeinoperaties met runtime en opslag | test_console_publication_chain, test_console_decision_order |

## Initialisatie en weigering

De voormalige Remaining-laag bracht twee leesfuncties en een opslagcontrole mee.
De leesfuncties blijven in workflow_remaining_cutover_v1. De Review-adapter
bindt ze en vereist de auditopslag. De constructor van Remaining vervalt.
Ook de tweede kopie van de bindings bij het starten vervalt.

1. Review bindt de review- en auditopslag. Na terugkeer laadt de adapter de koppelingen en registreert hij het logboek.
2. Documents controleert de gedeelde database en laat Review de vier schema’s toetsen. Na terugkeer ververst Documents de documentweergave.
3. Identity bindt de identiteitsopslag voor rollen en sessies.
4. Durable vereist de canonieke publicatieopslag. ASGI behoudt de afzonderlijke controle van het canonieke schema.
5. OperationsConsole controleert de complete samenstelling, maakt mappen en initialiseert de sloten en tijdelijke weergaven.

`test_console_workflow_startup.py` observeert per productieconsole de vier
workflowcontroles voor identiteit, documenten, Review en audit. De nulmeting gaf
acht aanroepen. Bij een fout op elk van de vier posities mag geen runtime ontstaan.
`test_console_decision_order.py` telt bij herstart iedere constructor eenmaal.
`test_console_publication_chain.py` loopt van invoer en beoordeling via blokkade
en publicatie tot herstart en selectie. De Azure-proef gebruikt gesimuleerde Blob-opslag.

## Afsluitcriteria en vervolg

* **Gehaald voor beide ingangen.** De maxima van drie en twee definities zijn gehaald. De tests controleren volgorde, autorisatie, revisie, audit en rollback voor beide consoles.
* **Gehaald voor regressiebewaking.** De bestaande controle in CI vergelijkt de definities met de basiscommit. De negatieve proeven in test_console_ownership laten ook het terugplaatsen van een verwijderde laag, constructor en overlap falen. De importcontrole blijft onafhankelijk.
* **Gedeeltelijk gehaald voor eigenaarschap en lagen.** De resterende 8/7 extra kritieke definities zijn hierboven benoemd. De volgorde van Review en Documents bepaalt nog de opslagcontrole. De technische publicatiecontrole gebruikt de basiscontrole via super. Toets deze afhankelijkheden afzonderlijk voordat er nog een laag vervalt.
* **Open voor domeinregels.** Plan eerst een gerichte wijziging voor `_require_human_reviewer` bij Review-autorisatie, met weigering op gebruikersnaam én weergavenaam. Plan daarna `_diff_objects` bij revisievergelijking met vervangen en documentversies, en de invoerregels van `ingest` bij documentontvangst met de beslisboomproef. Behoud de publieke aanroepers. Beoordeel daarna opnieuw de overblijvende controles en hun eigenaar.

Deze evaluatie wijzigt geen rechten, opslaglayout of publicatievoorwaarden.

## Vervolg na de vierde PR · menselijke beoordeling

De eerste beoordeling en beide tweede beslissingen laten
`review_authorization_v1.require_human_reviewer` de rol en de twee namen
controleren binnen dezelfde snapshottransactie. De private afhankelijkheid
`_require_human_reviewer` vervalt. Elke aanroeper geeft de bestaande
`_require_role` expliciet mee. De identiteitslaag blijft verantwoordelijk
voor ingetrokken accounts. De correctieroute verandert niet.

De console en Review delen de lijst in `reviewer_identity_v1`.
De proef in `test_console_decision_order.py` controleert voor beide consoles
na herstart de revisie, koppelingen en audit bij een verboden gebruikersnaam
of weergavenaam. De verwijderproef toetst de zes namen via de publieke
ingang. Volgende stap is de revisievergelijking met `_diff_objects`.

## Revisievergelijking bij documentvervanging

De eerste vorming, annotatie en herverwerking lezen de vorige momentopname
via de bestaande publieke ingang. Ze geven beide objectlijsten rechtstreeks
aan `revision_workflow.diff_objects`. De private consolemethode vervalt.
Bij meerdere versies van één object bepaalt `current_revisions` welke
revisie geldt. De vergelijking negeert documentregels, lege teksten en
vervallen revisies. Bij dezelfde tekst bepaalt de canonieke hash of de inhoud
is gewijzigd. De invoer en de revisiegeschiedenis blijven intact.

`test_t11_knowledge_revision_lineage.py` toetst de vier uitkomsten en het
vervallen van een kandidaat. `test_operations_console_mvp.py` controleert
de vergelijking bij een nieuwe documentversie via de console.
De invoerregels van `ingest` blijven de volgende stap.

Bij een fout in de vergelijking toont `test_successor_object_diff.py` na
een herstart dat de vorige documentversie met dezelfde inhoud leesbaar blijft.

## Documentontvangst na de revisievergelijking

`OperationsConsole.ingest` behoudt de publieke parameters en verbindt de
opslag, klok, transactiebewaking en verwerking met `document_intake_v1`.
De invoermodule controleert eerst de rol, kiest de route en controleert
bronstatus, invoersoort, klasse, familie en titel. `source_validation_v1`
controleert de versie en zet de datum om naar ISO. De bestaande keuze van
beoordelaars blijft vóór het ophalen van de bron staan. De registratie
bewaart de opdrachtidentiteit. Alleen de PostgreSQL-adapter zoekt in SQL op
of de opdracht al bestond.

* `test_ingest_registration.py` bewijst op Azure en Durable dat een beslisboom
  in beide opslagvarianten wacht op annotatie. Herhaling geeft hetzelfde
  ontvangstbewijs. Een herhaalde gewone opdracht start na herstart geen
  tweede verwerking.
* `test_required_document_reads.py` toetst de weigering bij ontbrekende
  opslag via de publieke ingang. `test_ingest_source_validation.py` toetst
  weigering vóór opslag. `test_v215_ingest_date_version_review_lanes.py`
  controleert dat een publicatiedatum en geldige versie verplicht blijven.
* `test_initial_formation.py` toetst activering en rollback.
  `test_decision_tree_annotation_route_v1.py` volgt de expliciete
  annotatieopdracht tot en met publicatie.

De drie geplande domeinregels zijn hiermee verplaatst. De evaluatie na merge
moet nog bepalen welke resterende lagen en private afhankelijkheden nodig zijn.

## Gedeelde opslagcontrole na de evaluatie van #1528

De [nameting op 2ecc779d](https://github.com/WilliamGomes41/Metis-DS/issues/1520#issuecomment-7743355589)
liet zien dat Documents vóór Review ook een geldig opslagpaar weigerde.
Documents bindt nu alle drie de stores in één constructor. Review controleert
de combinatie en daarna de vier schema’s vóór de runtime start. Na de
documentverversing laadt Review de koppelingen en registreert het logboek.

De twee klassen bieden dezelfde functie van Review aan. Ook een onvolledige
documentconsole die de constructor overslaat moet bij schrijven de vaste
weigering geven. Een passend opslagpaar zonder Review volstaat niet.
De controle wordt bij schrijven opnieuw uitgevoerd vóór de transactie.
De schrijvers en hun transactiegrenzen blijven gelijk.

Op Azure en Durable vervalt één constructor (vijf naar vier). De diepte
blijft 14/13 en de eigendomscontrole telt de gedeelde functie nog op beide
klassen. De 8/7 extra kritieke definities blijven dus zichtbaar.
De volgordeproef in `test_665_tier_d_refused_postgres.py` toetst beide
volgordes, de weigeringen vóór initialisatie, de vier schemacontroles en
vervanging van de reviewopslag vóór een schrijfactie. De productieklassen
behouden hun volgorde. Publicatie volgt in een afzonderlijke wijziging.

## Technische gereedheid en Review-conflicten na #1529

Voor zowel het document als één kennisobject blijft
`ClosedLoopReviewConsole.technical_publication_readiness` de ingang.
De aanroepers in `publication_readiness_v1` en `object_release_v1` geven
de bestaande invoer door. De ingang roept `technical_readiness_v1.evaluate`
rechtstreeks aan met de identiteitscontrole en broncontrole. Daarna toetst
Review de beslissingen tegen dezelfde objecten en koppelingen. Bij selectie
van één object tellen alleen conflicten voor dat object mee. Een conflict
blokkeert publicatie en laat eerdere blokkades staan. Dit leespad schrijft
niets en opent geen nieuwe transactie.

De tussenliggende werkvoorraadklasse kan de technische stap niet meer
onderscheppen. De dubbele adapter in OperationsConsole vervalt. Die klasse
kan niet zelfstandig starten. De bestaande ingang `consider_publish` blijft
bereikbaar op beide volledige consoles. De proef in
`test_t12_publication_readiness_authority.py` roept ook de lagere ingangen
aan en vergelijkt de opgeslagen toestand vóór en na het lezen.

Ten opzichte van 872a54d4 daalt de functieoverlap van 25/24 naar 24/23
en het aantal extra kritieke definities van 8/7 naar 7/6 (Azure/Durable).
De diepte blijft 14/13 met vier constructors per console.
`test_closed_review_loop_v1.py` bewaakt de expliciete aanroep, samenloop
van blokkades, objectselectie en het doorgeven van een interne TypeError
zonder tweede poging. De eindbeoordeling van rollen, bindings en
Azure-broncontrole volgt na merge.

## Afsluittoets na #1530 · rollen en reviewkoppelingen

Op dbe209de kon een kunstmatig ingevoegde tussenklasse de rolcontrole
en de geldigheidstoets in de basisklasse onderscheppen. Acht van de twaalf
proeven in `test_console_role_binding_order.py` faalden. De proef simuleert
een wijziging van de klassevolgorde. Er is geen incident in productie vastgesteld.

* Identity controleert zelf de gevraagde rol en daarna de intrekking van
  het account. De keuze voor een actuele lezing en de bestaande PostgreSQL-
  vergrendeling blijven gelijk. Zie ook `test_workflow_identity_postgres_v1.py`.
* Review kiest de koppelingen uit de actieve opdracht, anders uit de leesscope
  of uit PostgreSQL. Elke route roept dezelfde functie aan die de momentopname
  controleert en `current_review_bindings` gebruikt met de actuele objecten.
  Zie `test_review_command_freshness_v1.py`. Beide controles blijven binnen
  de bestaande aanroep en openen geen extra transactie.
* De productieklassen behouden hun eigenaren. De twee basismethoden vervallen.
  De losse testconsole voor foutdoorgifte krijgt de lezer rechtstreeks
  aangeleverd. De controle op één aanroep en dezelfde fout blijft staan.

| Maatstaf Azure / Durable | Voor MET-299 | Na #1530 | Afsluitende wijziging |
|---|---|---|---|
| Diepte | 15/14 | 14/13 | 14/13 |
| Overlappende functienamen | 27/26 | 24/23 | 22/21 |
| Extra kritieke definities | 13/12 | 7/6 | 5/4 |
| Constructors | 6/6 | 4/4 | 4/4 |

### Resterende overlap

De batch en de herstelindiening kiezen expliciet hun uitvoerder na de
opslagcontrole. Beide namen voor de opslagcontrole binden dezelfde functie
om onvolledige consoles te weigeren. De twee ingangen van `consider_publish`
vereisen de uitgeversrol en gebruiken dezelfde totale beoordeling
(`test_t12_publication_readiness_authority.py`). Azure vereist bovendien
verificatie van de Blob-bron. Deze adapter erft rechtstreeks van Durable.
De proef met een beschadigde Blob in `test_d5_pg_recovery_and_source_v1.py`
controleert de weigering bij publicatie en herstart.

Het aantal definities is geen doel op zichzelf. De oorspronkelijke tabel
beschrijft de taken van de behouden lagen. De gewijzigde constructorvolgorde
en de verplaatste regels staan in de aanvullingen hierboven. Verdere afbouw
van private consoleafhankelijkheden valt onder MET-301.
