# B6 — Groepsafhandeling van bronpassages (ontwerp ter goedkeuring)

Status: **GOEDGEKEURD (projectlead, 30 oktober 2026), inclusief keuze (a) in §3.7.** Bouwen volgt in de volgorde van §9.
GitHub: #933. Linear: MET-33 (onder MET-6).
Besluit: B6, opties 3 en 2 (projectlead, 30 oktober 2026). Besluit B is aangepast: onderbouwing loopt via groepsbevestiging per sectie.

Change class: A (het besluit over een bronpassage is lifecyclestatus van het object)
Rewrite risk: none voor §3.1–3.6 (hergebruik van de bestaande opdracht per passage; geen vervanging van een gedeelde grens). **High** voor §3.7: die stap verandert wanneer `bounded_formation_v1` een vormingstaak als afgesloten telt.

## 1. Probleem

Een document mag pas gepubliceerd worden als vier voorwaarden op nul staan (`publication_readiness_v1`):

1. open review;
2. onverantwoorde bronpassages (`SOURCE_PASSAGE_REVIEW_INCOMPLETE`);
3. open herstelwerk (`REVIEW_REPAIR_INCOMPLETE`);
4. onvolledige vorming.

Stand van Richtlijn Smetten na de meetrun (1.1.498, export van 30 oktober):

| Stapel | Aantal | Belangrijkste inhoud |
| --- | --- | --- |
| Bronpassages met `human_action = source_disposition` | 376 | Het model gaf als reden: metadata, structuur, navigatie of paginaopmaak (~275), en `unformed_meaning` / `uncertain_source_role` (~100). |
| Herstelwerk (geblokkeerde objecten) | 216 | Waarvan ~100 onderbouwing (Overwegingen, Literatuurconclusies, Rationale enz.). |
| Open vormingstaken | 9 | Waarvan 7 in onderbouwingssecties. |

Elk item vraagt nu een losse handeling. In totaal zijn dat honderden handelingen zonder inhoudelijke winst, waardoor publicatie praktisch onhaalbaar is.

## 2. Bestaand mechanisme (wordt hergebruikt, niet vervangen)

- **Losse bronrol-opdracht.** `source_context_review_v1` heeft de rollen `excluded`, `context` en `reset`. De opdracht:
  - controleert dat de actor een aangewezen reviewer is en dat het document niet gepubliceerd is;
  - is idempotent via `command_id` en `payload_hash` in de ledger;
  - controleert `expected_revision`;
  - schrijft per passage `metadata.source_role` (reviewer, tijd, reden, literal-hash, bron-SHA) en `passage_register = excluded_with_reason / used_as_context`;
  - kan worden teruggedraaid met `reset`.
- **Afsluiting.** `source_containers_v1.source_accountability` telt een passage met een definitieve dispositie (`definitive_review_disposition`, register `excluded_with_reason` / `used_as_context` en review afgerond) als `accounted`.
- **Voorbeeld van bundeling.** `proportionate_review_v1.batch_review_normal_risk` controleert eerst de hele selectie en voert daarna per object de bestaande `review_object` uit. Het gebruikt één vastgepinde revisie, één sectie en één type, met maximaal 20 objecten.
- **Vaste niet-kennisregels.** `source_containers_v1.metadata_reason` bevat gesloten regels over de hele passage. De code zegt: "never exclude by chapter location alone".

## 3. Ontwerp

### 3.1 Wat een groep is

Een groep is een **voorstel van het systeem**, geen opgeslagen toestand. Een groep wordt bij elke weergave opnieuw afgeleid uit de actuele stand:

- **sleutel:** document, sectiepad (`section_path`) en voorgestelde reden. De reden is:
  - voor een bronpassage de `reason` uit `source_accountability`;
  - voor onderbouwing: `onderbouwing`, voorgesteld op grond van een vaste lijst sectiekoppen (zie 3.4);
- **leden:**
  - bronpassages met `human_action = source_disposition`;
  - geblokkeerde objecten met `supported_object_missing` + `no_independent_claim` in een onderbouwingssectie;
- **maximale grootte:** 50 leden. Grotere groepen worden opgesplitst in volgorde van de bron.

Er komt geen nieuwe tabel of status voor groepen.

### 3.2 Wat de beoordelaar ziet

- Een overzicht per sectie met de voorgestelde groepen. Per groep: reden, aantal en de **volledige tekst van elk lid**.
- Per lid een vinkje "dit is wél kennis". Aangevinkte leden vallen buiten de groep en blijven gewoon in review of herstel.
- Eén knop per groep:
  - **"Bevestig: geen kennis"** (rol `excluded`, met de reden van de groep);
  - of, bij onderbouwing, **"Bevestig: onderbouwing"** (rol `excluded`, reden `onderbouwing`, en het passageregister `excluded_with_reason`). Onderbouwing wordt dus geen los kennisobject (besluit B).

### 3.3 Opdracht: `confirm_source_group`

Invoer:
- `actor_id`, `snapshot_id`, `expected_revision`, `command_id`;
- `role` (`excluded`), `reason` (groepsreden);
- `member_ids`: de lijst die de beoordelaar zag, minus de uitgevinkte leden;
- `members_hash`: een hash over (object_id, object_version, literal-hash) van elk getoond lid.

Volgorde, alles onder de bestaande `_store_write_lock`:
1. **Autorisatie.** De actor heeft de rol reviewer, is aangewezen op het document, en het document is niet gepubliceerd. Gelijk aan de losse opdracht.
2. **Idempotentie.** Een bekende `command_id` met dezelfde `payload_hash` geeft het eerdere resultaat terug. Met een andere payload volgt `source_group_command_conflict`.
3. **Actualiteit.**
   - Het document moet op `expected_revision` staan; anders `SNAPSHOT_OBJECT_WRITE_CONFLICT`.
   - De `members_hash` moet overeenkomen met de actuele leden; anders `source_group_members_changed`. De beoordelaar heeft dan iets anders bevestigd dan er nu staat.
4. **Voorcontrole van alle leden vóór de eerste schrijfactie.** Elk lid moet:
   - nog bestaan;
   - nog aan de groepssleutel voldoen;
   - geen relatie of rol hebben die de losse opdracht zou weigeren;
   - een open origineel hebben (`_require_open_original`);
   - geen goedgekeurd kennisobject zijn.

   Eén weigering laat de hele groep weigeren.
5. **Schrijven.** Per lid dezelfde wijziging als de losse opdracht met rol `excluded`. Alle leden gaan in **één opslagtransactie**: allemaal of niets.
6. **Audit.** Eén ledger-event `source_group_confirmed` met:
   - `command_id`, actor, tijd, reden en `members_hash`;
   - per lid: object-id, oude en nieuwe versie, en literal-hash.

   Elk lid draagt bovendien zijn eigen `source_role`-record met `command_id`.

Uitvoer: de bijgewerkte leden en de nieuwe revisie.

### 3.4 Onderbouwingssecties (voorstel, geen automatische uitsluiting)

Op een kop met een van de volgende namen (na normalisatie, als laatste deel van het sectiepad) stelt het systeem de groepsreden `onderbouwing` voor:
- Literatuurconclusies, Literatuursamenvatting;
- Zoeken en selecteren;
- Overwegingen, Van bewijs naar aanbeveling (overwegingen), Rationale;
- Voor- en nadelen van de interventie en de kwaliteit van het bewijs;
- Waarden en voorkeuren van patiënten (en hun naasten);
- Kosten (middelenbeslag), Aanvaardbaarheid, haalbaarheid en implementatie;
- Duurzaamheid, Gelijkheid.

Dit is alleen een **voorstel**. Uitsluiten gebeurt pas na bevestiging door een mens, dus de regel "never exclude by chapter location alone" blijft gelden.

### 3.5 Terugdraaien

Met "Groep terugdraaien" voert het systeem met een nieuwe `command_id` de bestaande rol `reset` uit voor alle leden van een eerdere `command_id`. Daarbij:
- worden de leden weer `not_yet_assessed`;
- komen ze weer in de stapels;
- worden ze niet verwijderd;
- blijft de audit van beide opdrachten bewaard.

Terugdraaien kan niet meer na publicatie. Het gepubliceerde werk blijft immutable.

Terugdraaien vergelijkt eerst, in dezelfde transactie, elk lid met het groeps-event. Elk lid moet nog de objectversie na de groepsbevestiging hebben, en een `source_role` met de `command_id` van de groep. Is één lid daarna afzonderlijk gewijzigd, dan wordt het hele terugdraaien geweigerd met `source_group_members_changed`. Een later besluit wordt dus nooit stil overschreven.

### 3.6 Vaste niet-kennisregels (optie 3)

Er komen extra regels in `accounting_reason` (alleen bronverantwoording; de vorming blijft `metadata_reason` gebruiken), alleen over de **hele passage**. Elke regel krijgt:
- een positieve test;
- een negatieve test met een klinische zin die erop lijkt.

De kandidaten worden afgeleid uit de echte passages van deze bron, offline en buiten GitHub. Elke regel wordt afzonderlijk ter goedkeuring voorgelegd. Wat een regel afvangt, telt automatisch als verantwoord, zoals nu al het geval is.

### 3.7 Open vormingstaken

Een vormingstaak blijft open zolang een `pending_rejection` zijn bronbereik overlapt (`bounded_formation_v1.is_open`). Of een bevestigde groep die taken mag sluiten, is **nog niet vastgesteld**. Het vormingsbewijs en de bronafhandeling zijn nu gescheiden eigenaren.

Ontwerpkeuze vóór de bouw:
- (a) een bevestigde bronafhandeling over het hele bereik van een pending rejection telt als afgehandeld voor de vormingsvoltooiing;
- of (b) de vorming blijft open en de beoordelaar kiest expliciet "vorming afsluiten" voor die sectie.

**BESLOTEN: (a)** (projectlead, 30 oktober 2026). Dat is alleen toegestaan als de bevestigde passages het bereik volledig dekken, en het wordt vastgelegd met dezelfde `command_id`.

Deze stap heeft **Rewrite risk: high**. Vóór de bouw komt er een eigen change contract met alle velden van lifecycle-vsa §13A:
- de huidige autoriteit, schrijvers en lezers van vormingsvoltooiing;
- het effect op opgeslagen toestand en migratie;
- rollback en herstel;
- het cutovermoment;
- de blast radius;
- een aparte adversariële review op omwegen.

## 4. Domeininvarianten

- Geen kennisobject wordt goedgekeurd of gepubliceerd door een groepsbesluit. Uitsluitend de rol `excluded` (en `reset` om terug te draaien).
- Een classificatie van het model alleen sluit nooit een bronpassage af. Alleen een mens of een bewezen vaste regel doet dat.
- De bron blijft onveranderd. Spans, literal-hashes en provenance van elk lid blijven gelijk; alleen rol, passageregister en governancestatus veranderen, zoals in de losse opdracht.
- Gepubliceerde werkrevisies blijven onveranderbaar.
- De beoordelaar bevestigt exact wat hij zag (`members_hash`). Een wijziging tussen tonen en bevestigen leidt tot weigering.

## 5. Gedrag bij storingen

| Situatie | Uitkomst |
| --- | --- |
| Dubbele klik of nieuwe poging met dezelfde `command_id` | Hetzelfde resultaat; geen tweede wijziging. |
| Andere schrijver tussen tonen en bevestigen | `SNAPSHOT_OBJECT_WRITE_CONFLICT` of `source_group_members_changed`; niets gewijzigd. |
| Fout bij één lid in de voorcontrole | Hele groep geweigerd; niets gewijzigd. |
| Fout of herstart tijdens het schrijven | Eén transactie: alles of niets. Nieuwe poging met dezelfde `command_id` is veilig. |
| Twee beoordelaars tegelijk | De eerste wint. De tweede krijgt een revisieconflict en ziet de nieuwe stand. |

## 6. Bewijs (tests)

- Een groep met N leden geeft per lid **dezelfde** objecten (rol, register, governance) als N losse opdrachten. Alleen het groeps-event en de `command_id` verschillen.
- Na bevestiging tellen de leden als `accounted`, en verdwijnt onderbouwing uit `review_repair_duties`.
- Terugdraaien herstelt exact de stand van vóór de bevestiging, behalve de objectversies, die doorlopen.
- Weigeringen:
  - een niet-aangewezen reviewer;
  - een gepubliceerd document;
  - een verouderde revisie;
  - een gewijzigde `members_hash`;
  - een lid dat een goedgekeurd kennisobject is;
  - meer dan 50 leden;
  - een dubbele `command_id` met een andere payload.
- Native PostgreSQL:
  - gelijktijdige bevestiging door twee beoordelaars;
  - herstart tijdens het schrijven;
  - een schrijver tussen tonen en bevestigen.
- Een meting op Richtlijn Smetten: het aantal handmatige handelingen vóór en na.

## 7. Effect op publicatie

| Voorwaarde | Effect |
| --- | --- |
| Review | Geen. Kennis blijft per object beoordeeld. |
| Bronpassages | ~376 losse handelingen worden naar schatting 30–50 groepsbevestigingen, minus wat vaste regels automatisch afvangen. |
| Herstelwerk | ~100 stukken onderbouwing gaan via groepen. De rest (~116) blijft echt herstelwerk. |
| Vorming | Met keuze (a) sluiten 7 van de 9 open taken. |

## 8. Buiten scope

- Het automatisch accepteren van de classificatie van het model (optie 1, afgewezen).
- Onderbouwing koppelen aan een specifieke aanbeveling (optie C). Dat is pas aan de orde als MET-7 aantoont dat het nodig is.
- Groepsgoedkeuring van kennisobjecten.

## 8a. Uitvoering

- **Stap 1 (#934):** vaste regels in `accounting_reason`.
- **Stap 2a (#939):** de bestaande batch-uitsluiting per sectie voor V3-records die het model als metadata/structuur voorstelde.
- **Stap 2b-1:** `confirm_source_group` en `reset_source_group` voor de overige open bronpassages, volgens §3.3 en §3.5. Op twee punten wijkt de uitvoering af van het ontwerp, of vult die aan:
  - **`members_hash`:** de hash dekt de *getoonde* leden (id, versie, literal-hash). De opdracht krijgt ook die getoonde ids mee; de bevestigde leden zijn de getoonde minus wat als kennis is uitgevinkt. Zo blijft de hash geldig wanneer de reviewer een lid uitvinkt.
  - **Schrijvers bij invoering van B6.** De batch en de groep deelden `source_role_version`. De losse opdracht behield volgens optie A van de projectlead tijdelijk een eigen schrijver. Een proef vergeleek de uitkomst bij uitsluiting.
- **Vervolg [MET-435](https://linear.app/metis-phoenix/issue/MET-435) (#1761, vervolg op #942).** Ook de losse opdracht bouwt de opvolgende bronversie met `source_role_version`. Zij beheert zelf de koppelingen en herbeoordeling van doelen. Alleen een groepsuitsluiting krijgt het groepskenmerk. Groepsherstel neemt het oude register uit de versiegeschiedenis over. Een losse reset registreert de heropening door de reviewer. De bestaande PostgreSQL-transactie, audit en opslagvorm blijven gelijk. Terugkeer naar de voorgaande applicatieversie vergt geen dataconversie. De [toetslijst](1761-agent-proof.json) koppelt dit aan de proeven voor de drie opdrachten, herstel en schrijfconflicten.
- **Stap 2b-2 (onderbouwing, §3.4) en §3.7 (vorming afsluiten, rewrite risk high):** volgen apart.

## 8b. Incident 2026-10-30 en herstel

- **Wat er gebeurde:** in productie (2cf13200) bleef één batch-uitsluiting op Richtlijn Smetten meer dan 26 minuten in zijn schrijftransactie hangen. Zolang die liep, bleven ook aanmeldingen hangen. De app is teruggezet naar 31d854c6; er bleef geen half besluit achter.
- **Oorzaak:** de batch- en groepsopdracht controleerden per lid of de passage in het origineel te openen is. Die controle las bij elk lid opnieuw alle objecten, haalde de bronbytes opnieuw op en verifieerde ze, en opende de volledige PDF opnieuw. Op een kleine HTML-test merk je daar niets van; op een grote PDF met tientallen leden duurt het minuten.
- **Herstel:** `_source_batch` haalt de bronbytes één keer op en opent de PDF één keer (`_open_original_reader`). Daarna krijgt elk lid dezelfde controle met dezelfde foutcodes. De losse opdracht verandert niet.
- **Bewijs:** `tests/test_b6_source_batch_scale.py`. Op een gegenereerde PDF met 200 regels gebeurt per opdracht één bronread en hoogstens twee keer een PDF-open (één voor de controles, één voor de bestaande fragmentread), ongeacht het aantal leden. Voor elk record geeft de gedeelde controle hetzelfde resultaat als de losse controle, ook de weigering `open_original_required`. Tegen de oude code faalt de test.
- **Scenario:** GIVEN een PDF-document met 200 open bronregels, WHEN de aangewezen reviewer alle voorgestelde regels in één opdracht uitsluit, THEN wordt de bron één keer gelezen, zijn alle leden verantwoord, en geeft elk lid dezelfde controle en foutcodes als de losse controle (`test_batch_exclusion_on_a_large_pdf_reads_the_source_once`).
- **Nazorg na de deploy:** eerst één kleine sectie bevestigen, met één klik, en daarna de duur van `request_finished` in de logs controleren. Pas daarna verder.
- **Niet in dit herstel:** de reden waarom aanmeldingen op de lange transactie wachtten. Na dit herstel duurt de transactie seconden, maar de wachtketen zelf is niet bewezen. Die analyse volgt apart; aan de sloten verandert hier niets.

## 9. Vervolg na goedkeuring

1. Vaste regels (3.6): per regel een kleine PR.
2. Groepsafhandeling: opdracht, schermen en tests, in één PR met change class A.
3. Keuze 3.7: eerst een eigen change contract met rewrite risk high (§13A), daarna bouwen.
4. Meten op Richtlijn Smetten.
