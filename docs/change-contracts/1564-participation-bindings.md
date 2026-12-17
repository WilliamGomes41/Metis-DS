Change class: A
Promise: Een wijziging van reviewdeelname trekt uitsluitend de juiste actuele PostgreSQL-bindings in en legt die vast, ook bij verouderde processtaat.
Proof: Twee PostgreSQL-consoles, mislukte refresh, conflict, archivering, controle van audit, rollback en herstart in tests/test_review_participation_management.py.
Touches lifecycle invariants: yes
Rewrite risk: none

Lifecycle entity: WorkingRevision van de geselecteerde snapshot.
Lifecycle transition: actieve reviewer archiveren binnen bestaand deelnamebeleid.
Initial durable state: open revisie met primaire en vereiste tweede reviewer en actuele goedkeuringen.
Trigger: manage_review_participation met actie archive en verwachte revisie.
Authorization: bestaande uitgeversbevoegdheid voor archiveren, bestaand beleid voor overige acties.
Validation: bestaande opdracht-, revisie-, status-, beleids- en identiteitscontroles, exacte bindings onder slot.
Mutable entities: beleid, documentversie, projecties, ingetrokken autorisaties en deelnamebewijs in de werkrevisie.
Immutable entities: bron, overige autorisaties, historische audit, canonieke publicaties.
Workflow state before: open werkrevisie met afgeronde review.
Workflow state after: open werkrevisie met onvervulde reviewplicht.
Release state before: geen release voor deze werkrevisie.
Release state after: geen release voor deze werkrevisie.
Serving state before: bestaande registertoestand.
Serving state after: ongewijzigd.
Expected API result: geen nieuw API-resultaat, bestaande publicatie blijft gelijk.
Expected UI result: gearchiveerde deelnemer niet meer actief, vereiste vervanging blijft zichtbaar.
Failure result: conflict of opslagfout zonder gedeeltelijke mutatie of audit.
Restart result: actuele deelname en ingetrokken bindings blijven behouden.
Recovery result: PostgreSQL blijft eigenaar, geen reconstructie op basis van de procesmap.
Legacy-data result: bestaande bindings blijven in oorspronkelijke volgorde inclusief reeds ongeldige rijen.
Required black-box scenario: GIVEN twee consoles met gedeelde werkrevisie WHEN na goedkeuring en refreshfout de uitgever de tweede reviewer archiveert THEN de eerste reviewer behoudt bewijs, de tweede verliest geldigheid met audit en de API blijft ongewijzigd, ook na herstart.
Explicit non-goals: beleidswijziging, andere reviewroutes, publicatie, API, schema, opslaglayout of auditbackend wijzigen.

## Routekaart MET-318 op basis 610b5f86

De uitgever verstuurt `POST /review/participants`. De console geeft de opdracht via
`manage_review_participation` door aan `review_participation_v1.execute`.
De bestaande Storeopdracht vergrendelt eerst de autorisaties en dan het document.
Voorheen las de opdracht na de reload de hele procesmap. Bij een achtergebleven
projectie kon een ontbrekende tweede goedkeuring geldig blijven en in het
intrekkingsbewijs ontbreken. De gewone reload verkleint die kans. De proef
forceert de oude projectie ook na die reload en bewijst geen productie-incident.

De deelnameopdracht leest bij mogelijk bewijsverlies alleen de betreffende
snapshot via `review_command_v1.participation_bindings`. De opgeslagen rijen
inclusief eerder ongeldig gemaakte versies blijven beschikbaar voor de audit.
Na de bestaande documentcontrole en vóór de commit vergelijkt de adapter de
rijen via `apply_review_binding_delta` en invalideert uitsluitend de betrokken
autorisaties. Document, beleid, audit en wijziging van de geldigheid vallen
onder dezelfde transactie. De procesmap bepaalt geen verschil voor deze opdracht.
De generieke documentbundel kan die map nog steeds kopiëren als projectie.
Een onafhankelijke lezing gebruikt `object_review_bindings` uit PostgreSQL.

## Resterende afhankelijkheden

* `workflow_review_cutover_v1` vult de procesmap en vergelijkingsbasis bij start,
  reload van een Storeopdracht, na generiek opslaan en bij herstel na een fout
  in een deelnemer of eigenaar. `workflow_documents_cutover_v1` combineert
  voorbereide wijzigingen met de projectie. `_save_bindings` bepaalt aan de hand
  van de vergelijkingsbasis welke snapshots het moet vervangen.
* `decision_review_commands_v1` kopieert de procesmap voor graafopdrachten.
  `source_context_commands_v1._source_batch` doet dat alleen zonder document-
  en reviewstore. Met PostgreSQL gebruikt de bronbatch al de reviewopdracht.
* `review_bindings_view` geeft buiten een native reviewopdracht de procesmap.
  Mogelijke lezers zijn kenniswijziging, heropening, deterministisch herstel,
  eerste en tweede review, type- en relatiebevestiging, objectcorrectie,
  klassewijziging en broncontext. Binnen de native opdracht zien diezelfde
  aanroepers alleen de opdrachtgegevens. De gewone koppenbatch is al native.
  De terugval bij een lopende transactie ververst achteraf, een oudere
  `atomic_snapshot_mutation` ververst bij revisieconflict of terugdraaien.
* Vormingsherstel, herextractie en bronselectie gebruiken de map als controle
  op eerder werk. Verwijdering van testdocumenten of ongepubliceerde snapshots
  verwijdert ook vermeldingen uit de projectie. Deze routes blijven ongemoeid.
