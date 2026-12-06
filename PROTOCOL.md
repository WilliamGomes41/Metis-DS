# V&VN Data Services — Protocol v4.5.0

**Status:** Vigerend — enige actuele protocolnorm

**Versie:** 4.5.0

**Datum:** 2026-11-28 (v4.4.0: 2026-11-28; v4.3.0: 2026-10-22; v4.2.0: 2026-10-18; v4.1.0: 2026-10-18; v4.0.0: 2026-09-27)

**Wijziging 4.5.0.** De uploader beslist of vier ogen geldt, ook bij risicovolle inhoud. Metis signaleert hoog risico, risicovelden en bevestigde uitzonderingen en geeft dan een advies dat niet bindend is (§6.3, besluit William 2026-11-28). Zie [#1197](https://github.com/WilliamGomes41/Metis-DS/issues/1197).

**Wijziging 4.4.0.** De menselijke annotator wijst voor beslisbomen bronmateriaal aan en labelt het. Bij de omschakeling worden openstaande modelpogingen afgesloten met de zichtbare reden `decision_tree_model_route_retired`. De gebruiker kan via een nieuwe werkrevisie verder. Zie [besluit #1191](docs/change-contracts/1191-decision-tree-annotation-route.md#10-besluiten-over-review-en-omschakeling).

**Wijziging 4.3.1:** afstemming met bestaande code en het vier-ogenbesluit van 2026-10-23 (§6.3), idempotente herhaling van publicatie (§7.3), de huidige consolebenaming (§11.1), verplichte PostgreSQL-workflowautoriteit (§13) en expliciete bewijsgrenzen (§§1, 5.4, 14, 15). Codeverwijzingen, bewijsgrenzen en resterende afwijkingen staan in [de afstemmingsnotitie](docs/audit/protocol-code-alignment-2026-11-01.md).

**Wijziging 4.3.0:** semantische vorming is de enige vormingsroute voor alle nieuwe bronverwerking; `deterministic-v1` en de deterministische exportvoorstellen zijn vervallen (§5.2, §5.4)  
**Wijziging 4.2.0:** één brongebonden vormingsroute voor beslisbomen (§5.2, §5.4 strategie C)  
**Wijziging 4.1.0:** vormingskader en bronsoortstrategieën (§5.4)
**Functie:** één actuele norm voor Metis. Historische besluiten, implementatiegolven en supersessies zijn auditbewijs en geen aanvullende stuurlaag.

## 1. Normatieve hiërarchie

Metis wordt gestuurd in deze volgorde:

`PROTOCOL.md → acceptatietests → code`

`PROTOCOL.md` bevat blijvende product-, veiligheids- en governance-invarianten. Tests leveren bewijs voor de getoetste delen van de norm; code, configuratie en infrastructuur implementeren haar.

Bij strijdigheid wint de hogere laag. Een tijdelijke workaround, deploymentvolgorde, incidentroute, experiment of implementatiegolf wordt niet automatisch protocol.

Historische protocollen, delta's, roadmaps, approvals en auditrapporten zijn niet sturend voor nieuwe implementatie.

Een geldende norm is geen verklaring dat alle implementatie- en acceptatiebewijzen al geleverd zijn. Een vastgestelde afwijking blijft expliciet open in [GitHub Issues](https://github.com/WilliamGomes41/Metis-DS/issues), met verwijzing naar code en ontbrekend bewijs; bestaand gedrag verlaagt de norm niet. Aanwezigheid van code of geslaagde lokale tests bewijst geen activatie of inhoudelijke acceptatie in productie.

## 2. Productgrens

Metis zet gezaghebbende brondocumenten gecontroleerd om in brongebonden kennisobjecten die kunnen worden gereviewd, gepubliceerd en teruggevonden.

Drie eigenschappen zijn altijd vereist:

- **brontrouw:** gepubliceerde inhoud is aantoonbaar herleidbaar tot een vastgelegde bron;
- **menselijke controle:** inhoudelijke publicatie vereist passende menselijke beoordeling;
- **fail-closed gedrag:** ontbrekend of tegenstrijdig bewijs geeft geen toestemming tot publicatie of ondersteunde distributie.

Metis is geen autonoom auteursysteem. Een model, retrievalcomponent of andere automatische stap mag geen niet-brongebonden feiten als canonieke kennis toevoegen of publiceren.

## 3. Bron en provenance

### 3.1 Bevroren bron

Iedere ingest gebruikt een vastgelegde bronversie. De originele bronbytes of een equivalent immutabel bronartefact moeten identificeerbaar blijven met ten minste bronidentiteit en SHA-256.

Voor HTML geldt een vastgelegde HTML-freeze. Live URL-HTML is geen canonieke ingestbron. PDF-upload en een gecontroleerde PDF-URL mogen binnen de ondersteunde ingestgrens blijven.

### 3.2 Locator

Ieder kennisobject dat kan worden gepubliceerd of extern ondersteund moet een geldige bronlocator hebben waarmee de relevante bronpassage kan worden teruggevonden.

Ontbreekt de locator, de bron of de controleerbare binding daartussen, dan faalt toelating/publicatie gesloten.

### 3.3 Versies

Een nieuwe bronversie is een nieuwe versie van het bronartefact. Re-extractie, review of herclassificatie mag bronidentiteit, bronhash of auditgeschiedenis niet overschrijven alsof de bron niet is veranderd.

## 4. Passage-register en kennisobjectcontract

### 4.1 Passage-disposition

Iedere inhoudelijke bronpassage krijgt een expliciete disposition uit de gesloten set:

- `selected_as_candidate`;
- `used_as_context`;
- `linked_as_support`;
- `excluded_with_reason`;
- `not_yet_assessed` uitsluitend als niet-terminale status zolang beoordeling nog niet gereed is.

Een passage die de toelatingspoort niet haalt is niet automatisch `excluded_with_reason`. Een geblokkeerde kandidaat en een inhoudelijk uitgesloten passage zijn verschillende beslissingen.

**Aanvulling voor de menselijke annotatieroute met Documentcontrole (25 november 2026).** Geselecteerde kennis, gekoppelde context, onderbouwing en expliciete bronbesluiten volgen de toepasselijke passage-disposition. Overige, ongeannoteerde tekst blijft in de vastgelegde bron zonder individuele afhandelplicht. Een expliciet afgeronde annotatieronde vereist actuele documentcontrole vóór de bestaande bouw. Volledige dekking vereist daarnaast per sectie bevestigd onderzoek naar gemiste uitspraken. De bouw bewaart deze basis bij dezelfde werkrevisie. Bronbinding, inhoudelijke review en publicatievereisten voor gevormde kennis blijven volledig gelden.

### 4.2 Kennisobject

Een kennisobject is een identificeerbare, versiegebonden representatie van één afgebakende betekeniseenheid die volledig uit de vastgelegde bron kan worden verantwoord.

Een kennisobject is **zelfstandig begrijpelijk** wanneer de volledige brongebonden betekenis kan worden gereconstrueerd. Noodzakelijke context, waaronder doelgroep, voorwaarden, uitzonderingen en modaliteit, staat in de exacte objectversie zelf of is via expliciete, bevestigde, geldige en versiegebonden relaties verbonden. De aanwezigheid van alleen een relatieverwijzing zonder controleerbaar contextbewijs volstaat niet. Kan de noodzakelijke betekeniscontext niet worden gereconstrueerd of veilig worden meegeleverd, dan mag het object niet als zelfstandig toepasbare kennis worden uitgeleverd.

**Zelfstandige identiteit en beoordeling** betekenen dat de exacte objectversie afzonderlijk herkenbaar en reviewbaar is. Dit is niet hetzelfde als onafhankelijke betekenis, zelfstandig beheer na publicatie of het zelfstandig beantwoorden van een praktijkvraag. De geldende publicatie-, vervangings- en intrekkingshandelingen volgen uitsluitend uit §7 en het lifecyclecontract; de definitie zelf verleent geen publicatie- of intrekkingsrecht. Bij retrieval kan een object onderdeel zijn van een samenhangende verzameling; de afnemende toepassing formuleert eventuele antwoorden binnen de grenzen van de beschikbare, gepubliceerde kennis en de geldende retrieve-and-abstain-grens (§11.2).

Een object mag niet uitsluitend bestaan uit een nummer, label, kopwoord, navigatiechrome, losse stempel, grammaticaal of inhoudelijk onaf fragment, of een duplicaat dat alleen door herhaalde bronmarkup ontstaat.

Voorwaarden, uitzonderingen, doelgroep, modaliteit en andere context die de betekenis wezenlijk begrenzen mogen niet door passagevorming verloren gaan.

Verplichte velden voor het voorgestelde objecttype moeten met letterlijke, lokaliseerbare broninformatie zijn gevuld. Ontbreekt een verplicht veld, dan blijft de kandidaat geblokkeerd; een zachte kwaliteitsscore mag deze harde poort niet openen.

Objecttype en relaties komen uit de geldende gesloten taxonomie. Onzekerheid wordt expliciet behandeld; het systeem mag geen sterker type, sterkere modaliteit of sterkere relatie afleiden dan de bron ondersteunt.

## 5. Semantische interpretatie en harde invarianten

### 5.1 Wie doet wat?

| Rol | Verantwoordelijkheid | Grens |
| --- | --- | --- |
| Semantische verwerking | Brongebonden betekeniseenheden, objecttypen, veldinhoud en noodzakelijke context voorstellen. | Het voorstel blijft onzeker en vereist validatie en menselijke review. Het model krijgt geen review- of publicatierechten. |
| Deterministische controles | Bronspans reconstrueren en bronbinding, schema, verplichte velden, versie, status en bevoegdheden controleren; toelatings- en publicatievoorwaarden bewaken. | Een geslaagde controle bewijst geen semantische of klinische volledigheid. Een deterministisch typelabel vormt op zichzelf geen toegelaten kenniskandidaat. |
| Menselijke review | De inhoud, het type en de toepasselijke context van de exacte objectversie beoordelen. | Goedkeuring vervangt geen ontbrekend bronbewijs en publiceert niets. De bestaande review- en publicatievoorwaarden blijven gelden. |

Deterministisch betekent dat een controle volgens vaste regels verloopt; het maakt een inhoudelijk oordeel niet automatisch juist. Semantisch betekent dat betekenis en samenhang worden geïnterpreteerd; het verleent geen bevoegdheid om broninhoud aan te vullen.

Een nieuw taalgeval leidt niet automatisch tot een nieuwe lexicale uitzonderingsregel. Eerst wordt bepaald of het probleem natuurlijke taal interpreteert of een algemeen geldende invariant afdwingt. Deterministische controles blijven de autoriteit voor harde veiligheids- en publicatievoorwaarden.

### 5.2 Verwerkingsroutes

De semantische vormingsroute geldt voor proza. Voor beslisbomen vormt menselijke annotatie de invoer voor de deterministische constructie. Voor nieuwe prozaverwerking is `semantic-source-bound-v2` (source-bound-fields v2) de standaardroute; `semantic-source-bound-v1` en `semantic-source-bound-v3` blijven expliciet te kiezen contractversies van dezelfde semantische route, volgens het vormingskader in §5.4. V3 is geen automatische opvolger van de standaardroute en geen nieuwe protocolversie. `deterministic-v1` is vervallen: die configuratiewaarde is een configuratiefout en wordt nooit naar een andere route vertaald. Operationele rollback is uitsluitend een gecontroleerde softwareterugzetting. Beslisbomen hebben één eigen route, `decision-tree-annotation-v1` (§5.4, strategie C). Een gestructureerde export buiten de klasse beslisboom wordt als brontekst semantisch gevormd. Een klassewijziging van of naar een beslisboom vormt de bron opnieuw en verloopt daarom altijd via een expliciete opvolger met een nieuwe werkrevisie; een bestaande werkrevisie wordt nooit in-place hervormd. Koppen zijn bronstructuur uit de extractie: zij worden zonder inhoudelijke vormingsbeslissing als structuurrij geprojecteerd en zijn geen inhoudelijke kenniskandidaat.

De brongebonden semantische route mag vóór Review kandidaatobjecten voorstellen. Bij ontbrekende providerconfiguratie, fout, weigering, timeout, ongeldig schema of ongeldige bronspan faalt die route gesloten; er is geen stille terugval naar een andere verwerkingsroute. Metis reconstrueert kandidaattekst uit exacte bronspans. Een model schrijft niet rechtstreeks canonieke kennis. Activering via Audit of experimentbesluiten is uitgesloten volgens §10.

### 5.3 Context en herstel

Noodzakelijke context telt pas als verwerkt wanneer zij aantoonbaar in de objectrevisie staat of geldig en versiegebonden eraan is gekoppeld. Een detectie- of mergevlag is geen bewijs. Betekenisonzekerheid blijft zichtbaar.

De expliciet geconfigureerde V3-route gebruikt versiegebonden isolatie van producentfouten (`recoverable-formation-v1`). Onafhankelijk gevalideerde voorstellen mogen als onvolledig werk worden vastgelegd. Ongeldige voorstellen en hun afhankelijkheden worden niet toegelaten; onopgeloste broninhoud en vormingsfouten blijven zichtbaar en blokkeren publicatie. Bron-, integriteits-, opslag- en versieconflicten verhinderen toepassing. Herstel verleent geen review- of publicatierechten en overschrijft geen beoordeeld werk. Dit is geen versoepeling van letterlijke bronbinding of stille terugval naar een andere vormingsroute.

### 5.4 Vormingskader en bronsoortstrategieën

Metis vormt kennis via één vast vormingskader, aangevuld met een inhoudelijke strategie per bronsoort. Het kader is voor iedere bronsoort gelijk. Een strategie bepaalt alleen de inhoudelijke vorming en mag het kader niet wijzigen of versoepelen.

Het onderstaande kader is de norm voor routevastlegging. Het [routeontwerp](https://github.com/WilliamGomes41/Metis-DS/issues/879) en het [projectissue voor kennisvorming en bewijs](https://github.com/WilliamGomes41/Metis-DS/issues/877) leggen het ontwerp en de vervolgstappen vast. Opgeslagen pogingconfiguratie en afwijzing van incompatibel hervatten zijn op zichzelf geen bewijs dat routekeuze al volledig per bron wordt beheerd.

**Het vormingskader (geldt altijd):**

1. Bronsoort en vormingsroute worden bij de start van de verwerking vastgelegd op de bronversie en de verwerkingspoging, met ten minste de policyversie, actor en reden. De vastlegging is documenttoestand en auditbewijs, geen runtime-instelling.
2. Retry, hervatting en herstel gebruiken altijd de vastgelegde route. Een andere route vereist een expliciete opvolger met een nieuwe werkrevisie; beoordeeld of gepubliceerd werk wordt nooit stilzwijgend opnieuw gevormd.
3. Deploymentconfiguratie mag uitsluitend een standaardroute voor nieuwe verwerking aanwijzen en routes uitsluiten. Zij wijzigt nooit een vastgelegde of lopende route.
4. Alleen routes die voor de bronsoort zijn toegelaten, zijn selecteerbaar. Een route die niet kan worden uitgevoerd, faalt gesloten en blijft zichtbaar; er is geen stille terugval.
5. De rolverdeling van §5.1 geldt onverkort. Semantische verwerking levert alleen brongebonden voorstellen; vóór menselijke review is deterministische constructie de enige maker van kandidaten. Een strategie introduceert geen parallelle kandidaatmaker.
6. Passage-disposition (§4.1), het kennisobjectcontract (§4.2), exacte reviewbinding (§6) en de publicatievoorwaarden (§7) gelden voor iedere strategie zonder afzwakking.
7. Bronversies zonder vastgelegde route behouden de regels waaronder zij zijn verwerkt. Er is geen backfill.

**Een bronsoortstrategie legt vast:**

- wat voor die bronsoort een inhoudelijke eenheid is;
- welke voorstellen semantische verwerking mag doen;
- welke aanvullende structuur deterministisch wordt geconstrueerd;
- welke aanvullende validaties gelden;
- wat het reviewobject is;
- hoe gepubliceerde kennis wordt ontsloten;
- welke routes zijn toegelaten en welke de standaardroute is.

Een strategie mag eisen toevoegen, maar geen voorwaarde uit het kader of uit §§4, 6, 7 en 12 verlagen.

| Strategie | Inhoudelijke eenheid | Aanvullend | Reviewobject | Ontsluiting | Standaardroute |
| --- | --- | --- | --- | --- | --- |
| B. Richtlijn | Zelfstandig begrijpelijk kennisobject met de context die de betekenis begrenst | Objecttype, modaliteit en aanbevelingssterkte alleen op expliciete bronformulering; kopstructuur als bronstructuur uit de extractie, zonder inhoudelijke vormingsbeslissing | Ieder exact kennisobject | Afzonderlijk via retrieval | `semantic-source-bound-v2` |
| C. Beslisboom | Besliseenheid met een functie in een pad: startpunt, vraag, actie, uitkomst of context | Voorstel met exacte bronselecties, rollen, verbindingen, letterlijke antwoordlabels, contextbindingen en onzekerheden (bij PDF wijst de annotator bronmateriaal aan en labelt het. Bij JSON-export wordt de structuur vooraf ingevuld uit de bron en kiest de annotator de keuzesoort en het startpunt. Bij een export blijven de expliciete exportitems, verbindingen, antwoordlabels en resultaatbundels gezaghebbend bronbewijs: een voorstel dat er één weglaat, wijzigt of een verbinding toevoegt, faalt gesloten); deterministische constructie van eenheden en beslisgraaf; per verbinding bewijs dat aan déze relatie gekoppeld is; antwoordlabels zijn routebewijs, geen knooppunten; onopgeloste routes, onbekende doelen en onverklaarde cycli blokkeren publicatie | Exacte eenheden én de graaf | Uitsluitend met het volledige pad en de benodigde voorwaarden; niet als losse prozaobjecten | `decision-tree-annotation-v1` (enige toegelaten route) |

Voor strategie C geldt: bronselectie en relatiebewijs maken een voorgestelde verbinding controleerbaar; alleen menselijke graafreview bevestigt de interpretatie. Een niet-uitvoerbaar voorstel faalt gesloten. Bronversies die vóór deze route zijn gevormd, blijven leesbaar en verifieerbaar volgens hun vastgelegde contract; hun eenheden worden niet opnieuw gevormd of met vervallen vormingslogica gecorrigeerd. Nieuw vormingswerk daarvoor vereist een expliciete opvolger.

Een nieuwe bronsoortstrategie (D, E, …) of een nieuwe route binnen een bestaande strategie wordt eerst als experiment beoordeeld (§10). Zij wordt pas toegelaten na een protocolwijziging volgens §15 die de strategie aan deze tabel toevoegt of wijzigt.

## 6. Review

### 6.1 Exacte objectbinding

Ieder bruikbaar kennisobject dat richting publicatie kan gaan krijgt menselijke review die gebonden is aan de exacte objectidentiteit, objectversie/canonieke hash, bevestigd type, reviewer en beslissing.

De gebruikersinteractie mag voor coherent normaal-risico-inhoud batchgewijs verlopen, maar de opslag moet per exact object een individuele reviewuitkomst vastleggen. Het protocol vereist geen duizenden afzonderlijke klikken wanneer dezelfde assurance aantoonbaar anders kan worden geleverd.

### 6.2 Proportionaliteit en disposition

Review is proportioneel aan risico en disposition. Structurele/contextuele passages, uitgesloten passages en publiceerbare kennisobjecten hoeven niet als één identieke handmatige reviewplicht te worden behandeld. Iedere route moet wel aantoonbaar vastleggen waarom de passage of het object die route kreeg.

### 6.3 Four-eyes

De uploader bepaalt bij het inleveren wie beoordeelt en of vier ogen geldt. Kiest de uploader vier ogen, dan zijn twee onafhankelijke menselijke goedkeuringen op de exacte actuele objectversie nodig. Ook een optionele deelnemer kan de tweede goedkeuring leveren wanneer die persoon daartoe bevoegd is. Dezelfde persoon telt niet tweemaal, en een AI of lezer telt niet mee.

Metis signaleert inhoud met hoog risico, een aanwezig risicoveld (zoals een dosering) of een bevestigd exception-type. Bij zulke inhoud adviseert Metis vier ogen. Het advies is zichtbaar in Review en bij Publicatie, maar niet bindend: het verhoogt het vereiste aantal goedkeuringen niet. Publicatie toont een niet-blokkerende melding wanneer het advies niet is gevolgd.

`explicit-review-v1` en `managed-review-v2` leggen de primaire reviewer en optional/required assignments vast. Iedere vereiste deelnemer moet onafhankelijk de exacte actuele objectversies en, bij beslisbomen, de graaf beoordelen; een optionele deelnemer vervangt geen ontbrekende required deelnemer. Bij een expliciet gekozen `review-configuration-v1` of `review-configuration-v2` bepaalt de versiegebonden configuratie wie mag beoordelen en hoeveel goedkeuringen nodig zijn. Onvoldoende bevoegde onafhankelijke reviewers blokkeert publicatie.

Voor open documenten geldt de gekozen goedkeuringsregel bij het lezen, ook voor passages die eerder uitsluitend vanwege de inhoud op een tweede beoordeling wachtten.

Historische releases worden uitsluitend hergeverifieerd volgens hun vastgelegde reviewcontract en de vier-ogenregel waaronder ze zijn gepubliceerd. Een extra reviewer vervangt nooit ontbrekend bronbewijs. Vaststellingsstatus is een bronverklaring met herkomst, geen universele aanname en geen vervanging van transformatie-review.

### 6.4 Correcties

Een reviewcorrectie mag de bronbinding niet verbreken. Inhoud die na wijziging niet uit de bron kan worden verantwoord, mag niet als brongetrouw kennisobject worden gepubliceerd.

## 7. Publicatie en G2

### 7.1 Publicatie is expliciet en per snapshot

Publicatie is een expliciete statusovergang en nooit een neveneffect van ingest, review, deployment, retrieval of configuratie.

G2-publicatie is conditioneel beschikbaar **per snapshot**. Er bestaat geen algemene open publicatiestand.

Een snapshot mag uitsluitend worden gepubliceerd wanneer alle volgende voorwaarden aantoonbaar waar zijn:

1. de actor heeft de `publisher`-rol en geeft expliciete bevestiging;
2. ten minste één niet-documentair kennisobject heeft een actuele `approve`-reviewbinding aan exact object-ID, versie/canonieke hash, bevestigd type, reviewer en beslissing;
3. alle volgens de versiegebonden policy vereiste onafhankelijke review, inclusief graafreview waar van toepassing, is geslaagd;
4. ieder voor publicatie geselecteerd object is goedgekeurd en schema-valide;
5. ieder geselecteerd object heeft een geldige immutable G2 Azure Blob-bronlocator;
6. de geconfigureerde immutable source store kan de betreffende blob op het publicatiemoment daadwerkelijk lezen;
7. SHA-256 van de gezaghebbende bronbytes is gelijk aan de source hash in de vastgelegde envelope;
8. de afgeleide retrievalprojectie kan worden opgebouwd zonder geblokkeerde records.

Een app-setting, locator-achtige string, UI-status, reviewflag in een envelope of opslagrecht op zichzelf creëert nooit G2 `PASS`.

Binnen de afgeschermde Metis-proef mag een publisher één actuele, definitief
goedgekeurde kennisobjectversie met volledig, versiegebonden bewijs vrijgeven.
De G2-voorwaarden blijven gelden voor haar bronsnapshot. De werkrevisie blijft
open voor onafhankelijk werk. De publicatieautoriteit staat per logisch document
uitsluitend documentvrijgaven of kennisobjectvrijgaven tegelijk toe.
Zie [het proefcontract](docs/change-contracts/1293-publiceren-per-kennisobject.md).

### 7.2 Succesvolle cutover

Een succesvolle publicatie:

- legt een immutabele release-identiteit, protocolversie, bronidentiteit en exacte gepubliceerde object-ID's/hashes vast;
- commit de release en de actieve serving-set atomair in de PostgreSQL-publicatieautoriteit;
- legt de bijbehorende publicatiegebeurtenis duurzaam vast;
- werkt daarna afgeleide manifests, lokale auditkopieën en retrievalprojecties bij of herbouwt ze vanuit de autoriteit.

### 7.3 Mislukte cutover

Bij een fout vóór de gezaghebbende commit blijft de vorige actieve serving-set behouden. Een fout bij een afgeleide lokale kopie na de commit mag de gezaghebbende release niet terugdraaien of een andere serving-authority creëren; herstel reconcilieert die kopie vanuit PostgreSQL. Een incompleet release-manifest of onterechte lokale `release_published`-gebeurtenis mag niet als gezaghebbend bewijs dienen.

Een bevoegde herhaling voor dezelfde nog actieve gepubliceerde snapshot mag idempotent de bestaande release teruggeven en afgeleide toestand reconciliëren; zij maakt geen nieuwe release en herschrijft geen canonieke objecten of bronbytes. Een ingetrokken of opgevolgde release mag hierdoor niet opnieuw actief worden; die poging faalt gesloten.

Reviewgoedkeuring alleen publiceert niets. Het Publiceren-oppervlak mag onderscheid maken tussen blocked, ready en published.

G2-publicatie activeert niet automatisch de externe Product API en is geen besluit tot brede uitrol.

## 8. Ongepubliceerde documenten verwijderen

Een geautoriseerde console-operator mag een ongepubliceerde snapshot verwijderen via de daarvoor aangewezen plek onder **Documenten**, met expliciete type-to-confirm bevestiging en een auditeerbare gebeurtenis.

De verwijderroute mag geen gepubliceerde projectie verwijderen en mag geen delen van een nog bestaande review-freeze stilzwijgend verbergen. Een SSH-wipe of generieke verwijdering van runtime-opslag is geen productroute.

## 9. Audit en statusovergangen

Betekenisvolle statusovergangen in ingest, disposition, review, tweede review, herclassificatie, verwijdering en publicatie moeten reproduceerbaar en auditbaar zijn.

Auditbewijs moet voldoende zijn om achteraf vast te stellen welk bronartefact en welke versie zijn gebruikt, welke relevante pipeline-/policyversie gold, welke actor of gecontroleerde systeemstap de overgang uitvoerde, welke voorwaarden golden en wat de uitkomst was.

Auditlogica mag geen alternatieve publicatieroute creëren.

## 10. Experimenten

Experimenten horen in het Audit-domein en zijn strikt gescheiden van canonieke productie.

Een experiment vergelijkt baseline en kandidaatroute op dezelfde vastgezette brondata. Voor semantische passagevorming geldt minimaal:

- dezelfde bevroren bron als uitgangspunt;
- brongebonden voorstellen;
- deterministische verificatie van harde invarianten;
- blinde of anderszins vergelijkbare menselijke beoordeling waar relevant;
- vooraf vastgelegde metrics en besluitcriteria;
- geen directe schrijfrechten naar canonieke publicatie.

Een kandidaatroute vervangt productielogica niet via `PROCEED` of een APPLY-executor. De terminale Metis-status voor een voldoende onderbouwde verbeterbundel is `READY FOR IMPLEMENTATION`. Die status autoriseert geen codewijziging, GitHub-write, merge, deploy of publicatie; softwareontwikkeling gebeurt buiten Metis. `KEEP` en `ITERATE` blijven experimentbesluiten binnen Audit en zijn geen implementatie-autorisatie.

Voor onverifieerbare toevoegingen die als brongebonden kennis zouden kunnen doorstromen geldt nul tolerantie.

## 11. Console, Product API en runtimegrenzen

### 11.1 Console

De operations console is het menselijke werkoppervlak voor ingest, bronselectie, review, documentbeheer, audit en gecontroleerde publicatiehandelingen. De primaire werkvolgorde is **Inleveren → Vorming → Review → Publicatie → Documenten**. Inleveren legt de bron vast; Vorming (de bronselectie- en verwerkingsruimte op `/source-selection`) is de plek om verwerking te starten of te hervatten en bronstructuur, bronafhandeling en brongebonden correcties voor te bereiden. Deze stappen verlenen geen review- of publicatierechten.

Bij `METIS_CONSOLE_AUTH=entra` bepaalt Microsoft Entra de identiteit en app-rollen; PostgreSQL bewaart de stabiele Metis-accountbinding, sessies en lokale blokkering. Een e-mailadres of weergavenaam is geen bewijs voor koppeling aan een bestaand account. Bestaande revieweridentiteit mag bij een gecontroleerde omschakeling niet verloren gaan. De lokale authenticatieroute is alleen toegestaan wanneer zij expliciet als configuratiemodus is gekozen. De code voor Entra is geen bewijs dat de omgeving al is geconfigureerd of uitgerold.

De console blijft server-rendered en gebruikt browser-native formulieren waar dat volstaat. Een SPA, frontendframework of vergelijkbare complexiteitslaag wordt alleen toegevoegd na een aantoonbare productbehoefte.

### 11.2 Product API

De Product API is object-level retrieve-and-abstain. Zij mag geen unsupported object als `supported` presenteren, geen ongepubliceerde reviewdata distribueren en geen vrije prozaconclusie als canonieke bronkennis construeren.

### 11.3 Runtime- en datagrens

Console/review en retrieval/distributie mogen verschillende runtimepakketten hebben, maar delen één kennis- en publicatiewet.

Ongepubliceerde reviewdata en console-accounts mogen niet via Product API-credentials of subscriber-routes toegankelijk zijn. Product API-credentials mogen geen toegang geven tot de unpublished review-store.

De console-runtime haalt geen zware retrieval-/embeddingdependencies binnen wanneer die voor de reviewtaak niet nodig zijn.

## 12. Retrieval en externe distributie

De `publication_registry` in de gezaghebbende PostgreSQL-publicatiestore bepaalt de actieve serving-set. Een lokale projectie, manifest, auditrecord of consolestatus is afgeleid bewijs en mag deze autoriteit niet vervangen. Opvolging en intrekking moeten de actieve set atomair wijzigen; oude, ingetrokken of tegenstrijdige releases blijven buiten distributie, ook na herstart en herstel.

Retrieval mag uitsluitend uitgeven wat volgens de geldige gepubliceerde projectie beschikbaar is.

Een ondersteund resultaat blijft herleidbaar tot het gepubliceerde kennisobject en de bronprovenance. Bij onvoldoende ondersteuning, ontbrekende locator, ongeldige publicatiestatus of ontbrekende entitlement wordt geabstaind in plaats van een sterker antwoord te construeren.

Ranking of retrieval mag publicatiestatus, menselijke review of bronbinding niet omzeilen.

Een toepassing met het expliciete tenant- én toepassingsrecht `publication-references:check` mag de status van een aangeleverde, exact releasegebonden objectreferentie controleren. Metis toetst ook het actuele leesrecht voor de opgegeven herkomst en de betrokken bron- en contextdocumenten. Alleen de status van een aantoonbaar geactiveerde historische binding mag als `superseded` of `withdrawn` worden verstrekt. Bij onvoldoende bewijs of objectrecht is het antwoord `unconfirmed`. De controle levert uitsluitend status per invoerpositie en een gemeenschappelijk peilmoment. Historische inhoud, opvolger en reden blijven buiten de respons. Productafhankelijkheden blijven bij de afnemer.

### 12.1 Compiled knowledge

Post-publication compiled knowledge is een afgeleide, rebuildable projectie en nooit canonieke kennis of serving authority. Een compiled-knowledge/wiki-route mag uitsluitend actieve gepubliceerde kennis verwerken en moet iedere materiële afgeleide claim herleidbaar houden tot de onderliggende gepubliceerde kennisobjecten en bronprovenance.

Compiled knowledge mag synthese en samenhang vooraf berekenen voor efficiëntere distributie, maar krijgt geen schrijfpad naar canonieke kennis, reviewbesluiten, publicatiestatus of publication registry. Ontbrekende of conflicterende onderbouwing wordt niet door algemene modelkennis aangevuld.

Alle Metis-LLM-capabilities delen één deployment-owned providercredential en modelkeuze. Capability-specifieke prompts, schemas, inputs/outputs en autorisatiegrenzen blijven afzonderlijk; het bezit of configureren van de providercredential creëert geen review-, publicatie- of canonical-writebevoegdheid.

## 13. Security, topology en deployment

Productie- en testomgevingen, credentials en opslagrechten zijn zodanig gescheiden dat een fout in een niet-productieroute geen impliciete productierechten oplevert.

PostgreSQL is voor iedere ondersteunde console de enige workflowautoriteit, ook bij één worker; een console zonder de complete PostgreSQL-workflowautoriteit wordt geweigerd. De standaardtopologie is één Gunicorn-worker op één instance met sequentiële writes. Twee workers op diezelfde instance zijn uitsluitend ondersteund wanneer daarnaast de immutable source store in Azure is geconfigureerd; een process-shared commit lock en PostgreSQL-concurrency bewaken de writes. Meer dan twee workers, meer dan één instance of een andere write mode vallen buiten de ondersteunde grens en falen gesloten. Een schaalwijziging mag niet stilzwijgend de consistentie- of reviewgaranties veranderen.

Deployment gebeurt vanaf een identificeerbare gecontroleerde commit en met een reproduceerbaar pakket. Deployment mag runtime-data niet wissen en mag geen publicatierechten openen doordat applicatiecode of configuratie aanwezig is.

De normale deploymentroute en noodprocedure staan buiten het protocol in de actuele [operationele documentatie](docs/agents/deployment-protocol.md). Volg de open uitrolvoorwaarden in [#695](https://github.com/WilliamGomes41/Metis-DS/issues/695). Een tijdelijke incidentworkaround wordt geen blijvende architectuurregel.

## 14. Test- en bewijsdiscipline

Een technisch afdwingbare protocolinvariant wordt waar mogelijk met een gedrags-, integratie- of invarianttest bewezen.

Tests bewijzen primair gedrag en veiligheidsgrenzen. Documentcontroles mogen actuele versie-identiteit, verwijzingen en de integriteit van historische artefacten bewaken; zij vervangen geen gedragsbewijs voor bronbinding, bevoegdheden, review, publicatie of herstel. Een afstemmingsnotitie benoemt per getoetste regel de code, relevante tests, werkelijk uitgevoerde verificatie en resterende bewijsgrens. Tests die uitsluitend historische formuleringen, deltatekst of supersessiezinnen in actuele stuurdocumenten afdwingen zijn geen geldige blijvende governancevorm.

Historische protocoltests mogen historische artefacten en approval-manifests blijven verifiëren, maar mogen niet vereisen dat V2-tekst in `PROTOCOL.md` blijft staan.

## 15. Wijzigingsgovernance vanaf V4

Voor normale productontwikkeling wordt geen nieuwe keten van protocoldelta's opgebouwd.

Een blijvende wijziging in product- of veiligheidsinvarianten volgt deze route:

1. wijzigingsbesluit met reden en bewijs;
2. directe wijziging van de actuele `PROTOCOL.md`;
3. passende tests aanpassen of toevoegen;
4. de vorige protocolstand als onveranderde historische snapshot bewaren;
5. actieve vervolgstappen in het bijbehorende GitHub-issue bijwerken.

Een implementatie die afwijkt van deze wijzigingsroute wordt als afwijking verantwoord met het oorspronkelijke besluit, beschikbaar bewijs en open acceptatie. Achteraf documenteren levert geen ontbrekend experimentbewijs en verleent geen publicatie- of uitroltoestemming.

Implementatiegeschiedenis, incidentdetails, tijdelijke volgordes en uitgevoerde golven horen in changelog, auditrapport of `docs/history/`, niet in het actuele protocol.

## 16. Eerdere protocolversies zijn historie

Protocol V4 bouwt voort op V3, waarin de blijvende product-, veiligheids- en governancegrenzen uit de V2-reeks zijn samengebracht. De V2-documenten en approval-manifests blijven onveranderbaar auditbewijs, maar vormen geen aanvullende actuele stuurlaag.

De volledige pre-V3 rootstanden en de afzonderlijke V2-protocollen zijn bewaard onder `docs/history/protocol-v2/`. Op de oorspronkelijke `docs/PROTOCOL_V2_*`-paden staan uitsluitend relatieve compatibiliteitslinks naar dit archief, zodat bestaande approval-manifests en historische verwijzingen hun exacte bytes en paden behouden. Die links vormen geen actuele protocolnorm.

Om te bepalen wat Metis nu moet doen, hoeft de V2-deltaketen niet meer te worden gelezen.

De ongewijzigde V3-stand vóór deze wijziging is bewaard onder `docs/history/protocol-v3/`. De stand van Protocol v4.0.0 vóór de wijziging naar 4.1.0 is bewaard onder `docs/history/protocol-v4.0/`. De stand van Protocol v4.1.0 vóór de wijziging naar 4.2.0 is bewaard onder `docs/history/protocol-v4.1/`. De stand van Protocol v4.2.0 vóór de wijziging naar 4.3.0 is bewaard onder `docs/history/protocol-v4.2/`. Versienummers in bestaande releases en historische fixtures worden nooit achteraf herschreven; nieuwe releases registreren de geldende publicatieprotocolversie.

De tekst van Protocol v4.3.0 vóór de afstemming naar v4.3.1 op 2026-11-01 is bytegelijk bewaard in [de v4.3-snapshot](docs/history/protocol-v4.3/PROTOCOL_BEFORE_ALIGNMENT_2026-11-01.md). De tekst van Protocol v4.3.1 vóór de wijziging naar v4.4.0 op 2026-11-28 is bytegelijk bewaard in [de v4.3.1-snapshot](docs/history/protocol-v4.3/PROTOCOL_v4.3.1.md). De tekst van Protocol v4.4.0 vóór de wijziging naar v4.5.0 op 2026-11-28 is bytegelijk bewaard in [de v4.4.0-snapshot](docs/history/protocol-v4.4/PROTOCOL_v4.4.0.md).
