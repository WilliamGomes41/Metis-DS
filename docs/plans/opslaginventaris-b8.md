# B8 · Welke opslag moet Metis nog kunnen lezen?

**Besluit op 12 december 2026 — behoud beide leesroutes.** De projectlead
beslist over uitfasering. De bevoegde databasebeheerder levert de telling
en herstelproef. 31 maart 2027 blijft een voorgesteld beoordelingsmoment.
Een verwijderdatum is nog niet verantwoord. Voor productie ontbreken een
bevestigde omgeving en meettijd, de totalen, de actieve schrijvers en bewijs
uit een teruggezette back-up. Onbekend betekent nergens nul.

## Wat de versies betekenen

Een document is hier één rij van `workflow.documents` (één snapshot).
De telling omvat alle rijen, ook historische en vervangen versies.
Ze telt geen unieke titels of dossiers. De eerste versie hieronder gaat
over het document, de tweede over de verwerking.

- [030](../../db/migrations/030_operational_document_inputs.sql) geeft
  `document_storage_version` standaard 0 (envelop). Bij 1 gebruikt de
  applicatie compacte invoer. NULL en andere waarden schenden het schema.
- [021](../../db/migrations/021_formation_task_records.sql) introduceert
  `processing_storage_version` zonder historische conversie. NULL betekent
  inline pogingen, 1 betekent afzonderlijke taakrecords. Behandel 0 apart.
  De voorbereiding gebruikt ook 0 via `COALESCE`, maar de
  [taakselectie](../../src/workflows/workflow_documents_cutover_v1.py)
  controleert expliciet op `IS NULL`. Bij 0 of een andere onverwachte
  waarde moet de beheerder eerst de herkomst en leesbaarheid vaststellen.

| Document / verwerking | Lezen en schrijven | Herstel en eventuele volgorde |
| --- | --- | --- |
| 0 / NULL | De documentstore bewaart de envelop inclusief pogingen. De oude route blijft nodig voor historie. | Herstel envelop en bron. Vergelijk volgorde en inhoud van pogingen. Onderzoek eerst conversie naar 0 / 1 op een kopie. |
| 0 / 1 | De documentstore leest de envelop. FormationTaskStore schrijft losse pogingen. De worker leest processing_attempts.payload. | Herstel ook taken, checkpoints en archieven. Vergelijk revisie en taakstatus. Beproef daarna voorbereiding en activatie naar 1 / 1. |
| 1 / 1 | De documentstore reconstrueert uit document_inputs. De worker leest processing_attempt_inputs via de poging. De compacte schrijver onderhoudt deze invoer. | Herstel ook invoerrijen, archiefleden, verwijzingen en bronbestanden. Bewijs hervatten zonder dubbel werk of verlies van historie. Geen conversie gepland. |
| 1 / NULL, elke 0 in verwerking, NULL bij document of overige waarden | Geen bewezen combinatie van lezer en schrijver. 030 vereist verwerking 1 voor compact. | Stop. Bewaar origineel en back-up. Verklaar afwijkingen op een geïsoleerde kopie. |

De beoogde eindversie is voor elk veld 1. Voor verwerking mogen de inline
lezers pas weg als geen schrijver, oud dossier of herstelpunt ze nog vereist.
Voor documenten geldt hetzelfde voor de envelop, inclusief toegankelijke
archieven en identieke publicatie- en reviewhistorie. Alleen de namen van
versies tellen is onvoldoende bewijs voor die gelijkheid.

## Alleen-lezen meting door de beheerder

Gebruik een reeds goedgekeurde PostgreSQL-verbinding met uitsluitend leesrechten
en zicht op alle rijen. Controleer de bestemming onafhankelijk. De parameter
is een omgevingslabel en selecteert geen database. Gebruik een lokaal
ingerichte libpq-service en deel geen verbindingsgegevens.

```sh
python scripts/storage_inventory.py --environment production
```

Herhaal op een geïsoleerd hersteld exemplaar met `--environment restore`.
De [meting](../../scripts/storage_inventory.py) gebruikt één alleen-lezen
transactie met een vaste momentopname en een limiet van 60 seconden per query.
Bij rijfilters moet de telling falen. Leg omgeving, meettijd met tijdzone,
scriptcommit, totaal, beide verdelingen en de twee matrices vast in het
beveiligde beheerbewijs. Rijen zijn documentversies, kolommen verwerkingsversies.
Vergelijk het onafhankelijke totaal met beide verdelingen en de som van alle
documentcellen. De tweede matrix telt lopende pogingen, ook zonder vervaldatum,
en sluit verlopen pogingen uit. Eén document kan meerdere pogingen hebben.
Gebruik bij ontbrekende invoer of onbekende combinaties geen taakstand als bewijs.

Exit 1 betekent dat de meting is mislukt. Exit 2 meldt blokkades, waaronder
een lege populatie, afwijkende totalen, ontbrekende invoer, actieve pogingen
of rijen buiten de doellayout. Exit 0 bevestigt alleen de geteste voorwaarden
in deze momentopname. Ook dan blijven onderstaande controles verplicht.

## Bewijs voor een volgend besluit

1. Controleer per actieve app en worker de werkelijk gebruikte instellingen.
   [Nieuwe compacte ontvangst](../../src/workflows/operational_document_inputs_v1.py)
   gebruikt met `METIS_DOCUMENT_INPUT_STORAGE=v1` altijd taakopslag.
   Laat `METIS_FORMATION_TASK_STORAGE=v1` staan zolang oudere versies of
   terugval naar de oude documentroute mogelijk zijn. In deze versie mag de
   tweede instelling bij compacte ontvangst ontbreken. Een expliciete andere
   waarde blokkeert die ontvangst. Een lege documentinstelling of `legacy`
   laat de oude documentroute toe. Vergelijk met echte nieuwe
   ontvangsten en herhaal de telling na een representatieve werkperiode.
2. Vergelijk elke nog herstelbare back-upgeneratie met de telling op het
   bijbehorende back-upmoment. Test per aanwezige combinatie oud en recent
   werk, inclusief publicaties, taakherstel, bronnen en revisies. Leg
   afwijkingen uit, ook wanneer een lease tijdens herstel is verstreken.
3. Beproef migratie en terugval afzonderlijk in MET-264. Het bestaande
   [migratiescript](../../scripts/migrate_processing_attempts.py) weigert
   vergrendelde publicatiehistorie en lopende pogingen. Herschrijf die nooit
   om een nulstand te halen. Behoud compatibele lezers zolang herstel ze vereist.
   Bij afwijkingen stopt de proef. Herstel de uitgangskopie met een compatibele
   applicatieversie en vergelijk opnieuw. Een vlag terugzetten converteert
   bestaande compacte rijen niet terug.
4. De projectlead beoordeelt het bewijs vóór verwijdering. Alleen de oude
   vertakkingen en de tijdelijke voorbereidings- en activeringsfuncties
   zijn kandidaten. Op main bij c996cd76 vond ik voor die twee functies
   in src en scripts alleen de definities. Dat sluit extern gebruik niet uit.
   Deze inventarisatie wijzigt geen schrijvers, opslag, back-ups of productie.
