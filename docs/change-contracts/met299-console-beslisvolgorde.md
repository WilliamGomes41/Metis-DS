# MET-299 · Beslisvolgorde vóór ontvlechting

Deze nulmeting op `fe9dc87e` vult de [eigenarentabel van MET-272](met272-console-eindinventaris.md#overerving-en-effectieve-eigenaren) aan. Beide productieconsoles gebruiken PostgreSQL. Azure voegt controle van de onveranderlijke bron toe. Vier definities van `review_object` betekenen geen vier beoordelingen. De publieke ingang roept benoemde stappen aan. De twee overige publieke aliassen voor correctie zijn evenmin verplichte tussenstappen.

## De 23 kritieke namen

Onderstaande routes beschrijven de codepaden. De nieuwe [gedragstests](../../tests/test_console_decision_order.py) observeren de gewone afwijzing en een expliciete tekstcorrectie. Voor vertakkingen staat verderop welk aanvullend bewijs nodig is.

### Review en correctie

1. **Toegang.** ReviewClosureConsole begint bij `review_object`, `correct_object` en `submit_review_resolution` met `_require_review_store_configured`. De PostgreSQL-reviewlaag weigert een ontbrekende of afwijkende database. De identiteitslaag laat `_require_role` de rol via OperationsConsole toetsen en weigert ook ingetrokken accounts. `_require_mutable_working_revision` beschermt gepubliceerde revisies. Bij voorbereiding gebruikt die controle de meegegeven publicatiestatus.
2. **Eén beoordeling.** Bij een zelfstandige opdracht met sleutelwoordargumenten buiten de koppenbatch opent [execute_review_command](../../src/review/review_command_v1.py) het opdrachtpad. Eerst gelden rol, toewijzing en wijzigbaarheid. Onder het schrijfslot en binnen de workflowtransactie worden autorisatie en document vergrendeld en de actuele invoer gecontroleerd. De compacte generatievariant heeft een afzonderlijk voorbereidingspad. Bij geneste uitvoering kan de console direct door naar `_apply_review_submission`.
3. **Beslissing.** Na de controle op wijzigbaarheid stuurt `_review_with_repair_gate` ongeldige herstelverzoeken terug. `_review_with_follow_up` verwerkt vervolgvragen en uitstel. Bij gewone afwijzing gaat `_apply_review_decision` naar [apply_review_decision](../../src/review/first_review_v1.py). Die controleert de menselijke beoordelaar en schrijft de beslissing met bewijs. Een fout vóór het verlaten van de transactie draait beide terug. Een tweede beoordeling heeft eigen ingangen.
4. **Correctie.** Na de wijzigbaarheidscontrole filtert `_correct_source_bound_object` een oud automatisch correctieverzoek dat al is verwerkt. Bij een gewone tekstpatch volgt bronvalidatie. Geconstrueerde boomeenheden gebruiken de kernel. `_correct_object_revision` verwijst naar [correct_object](../../src/review/object_correction_v1.py). Een onderzoeker of toegewezen reviewer mag corrigeren. Onder het schrijfslot binnen de herverwerkingstransactie toetst `_recheck_before_commit` opnieuw bron, revisie en bevoegdheid. De objectversie, koppelingen en twee auditregels horen bij elkaar. Na een fout volgt herstel en wordt de fout doorgegeven.
5. **Gestructureerd herstel.** Voor broneenheden met verwachte revisie kan `submit_review_resolution` via `execute_source_resolution` lopen. `_submit_review_resolution` controleert wijzigbaarheid en kiest expliciet [DeterministicRepairReviewConsole.submit_review_resolution](../../src/review/deterministic_review_repair_v1.py). Die valideert de indiening en herstelsoort voordat herverwerking en atomaire snapshotmutatie de beoordeling, reparatie en herbeoordelingsstatus vastleggen. Een afwijkend type geeft `repair_kind_mismatch`.
6. **Batch.** ClosedLoopReviewConsole leidt `batch_review_normal_risk` na de opslagcontrole via `execute_review_batch` of een atomaire snapshotmutatie naar ProportionateReviewConsole. Daar gelden reviewerrol, selectie, risico en de revisie per lid. Een conflict breekt de hele batch af. Zie [batchproeven](../../tests/test_review_batch_atomic_postgres.py).

### Gereedheid en publicatie

* **Lezen.** [consider_publish](../../src/publication/publication_readiness_v1.py) vereist de uitgeversrol. De actorloze projectie `publication_readiness` hergebruikt de actieve leesscope of transactie waar mogelijk. `_read_publication_readiness` verzamelt invoer en levert bij afgevangen invoerfouten een mislukte beoordeling. Deze projectie schrijft geen uitgave.
* **Conflicten.** `technical_publication_readiness` voert eerst de technische basiscontrole uit. ClosedLoopReviewConsole voegt via `_disposition_conflicts` eventuele tegenstrijdige beslissingen als blokkade toe. Zonder meegegeven koppelingen leest `object_review_bindings` de opdrachtgegevens, de leescontext of de reviewopslag en laat OperationsConsole ze op de objecten toepassen. Een opslagfout geeft `workflow_review_unavailable`.
* **Schrijven.** `publish` gaat naar [publish_document](../../src/publication/document_publication_v1.py). Na de uitgeverscontrole volgen schrijfslot, workflowtransactie, documentrijslot en herladen. Een gewijzigde bevestigde boomselectie stopt de opdracht. Durable controleert in `_publish_locked` opnieuw de rol en reconcilieert een bestaande uitgave of toetst een nieuwe via `consider_publish`. Bij blokkade volgt geen nieuwe uitgave. De canonieke commit staat los van de workflowtransactie. Test herstel dus ook na een al vastgelegde uitgave.
* **Bronnen.** Bij validatie van de publicatiestatus roept Durable vóór projectie `_verify_publication_sources` aan. De standaardimplementatie is leeg. Azure verifieert de actieve bronnen opnieuw in Blob-opslag. Een mislukte verificatie onderbreekt deze validatie. Zie [herstelproeven](../../tests/test_publication_chain_recovery_v1.py).

## Lagen en alle overlappende namen

Volgorde van buiten naar binnen. De kolom met namen groepeert elke overlap eenmaal bij de eerste eigenaar. De gelinkte MET-272-tabel geeft de achterliggende definities. De laatste kolom noemt een toets voor het risico bij verwijdering, geen bewijs dat een aparte klasse noodzakelijk is.

| Laag | Overlap en verantwoordelijkheid | Te toetsen bij verwijdering |
|---|---|---|
| FastBadgePostgresCompleteWorkflow… (Azure of Durable) | Productiesamenstelling, geen eigen beslissing | Beide fabrieken starten en kunnen na herstart lezen |
| _PostgresBadgeCountsMixin | Leesoptimalisatie voor `family_tree`, `snapshot_is_published`, `waiting_task_counts` | Gelijke tellingen in test_console_badge_counts_postgres_v1 |
| _PostgresRemainingWorkflowMixin | Buitenste constructor, overige workflowopslag | Historie en schema in test_workflow_remaining_cutover_v1 |
| _PostgresWorkflowReviewMixin | Transactie en herstel via `_recover_after_failed_correction`, `_reload_store_locked`, `_require_review_store_configured`, `object_review_bindings` | Rollback en herstart in test_console_decision_order |
| _PostgresWorkflowDocumentsMixin | Documentautoriteit voor `_apply_release_state`, `_delete_unpublished_snapshot_authority`, `_delete_unpublished_snapshot_locked`, `_envelope`, `list_envelopes` | Actualiteit in test_workflow_documents_cutover_v1 |
| _PostgresIdentityMixin | Identiteit via `_public_account`, `_require_role`, `_resolve_named_reviewers` | Rollen en intrekking in test_workflow_identity_postgres_v1 |
| AzureAuthoritativePublicationConsole (alleen Azure) | `_verify_publication_sources` | Beschadigde bron in test_publication_chain_recovery_v1 |
| DurablePublicationConsole | Canonieke uitgave en `document_release_serving_status` | Uitgave na herstart in test_console_publication_chain |
| DocumentStatusReadinessMixin | Documentstatus en gereedheid | Blokkades in test_vsa_meaningful_document_status_v1 |
| ReviewClosureConsole | Toegang en routering van `review_object`, `correct_object`, `submit_review_resolution`. Herstelbeleid in `repair_kind_for_submission`, `_source_repair_provenance_patch` | Beslisvolgorde en herstelbewijs in test_console_decision_order en test_a09_source_repair |
| PublicationReadinessMixin | Autorisatie en projectie via `consider_publish` | Gelijke uitkomst in test_t12_publication_readiness_authority |
| DeterministicRepairReviewConsole | Herstel en `accept_source_continuation` | Brongebonden revisie in test_a09_source_repair |
| ClosedLoopReviewConsole | Opvolging, `batch_review_normal_risk`, `select_for_question`, `technical_publication_readiness` | Batchrollback en uitsluiting van conflicten |
| ProportionateReviewConsole | Risicoselectie en `next_review_object_id` | Werkvolgorde in test_queue_selection |
| OperationsConsole | Basisvoorzieningen, aliassen en resterende regels | Invoer tot publicatie in test_console_publication_chain |

**Zes constructors.** Bij binnenkomst gaat de aanroep van Remaining naar Review (zet de reviewopslag), Documents (zet de documentopslag en controleert de combinatie), Identity, Durable (vereist canonieke opslag) en OperationsConsole (initialiseert de runtime). Bij terugkeer koppelt Durable de canonieke opslag, Identity controleert het identiteitsschema, Documents verifieert en ververst documenten, Review verifieert het schema, laadt koppelingen en registreert het auditbackend. Remaining controleert als laatste het overige schema. De herstartproef telt iedere constructor eenmaal. De volgorde van de afzonderlijke schemahandelingen volgt uit codelezing.

## Vervolg en reproductie

* Verplaats bij een volgende wijziging de ontvangstregels van `ingest` naar documentinvoer. Test dat een beslisboom bij ontvangst nog geen vorming start.
* Breng `_require_human_reviewer` onder bij reviewautorisatie. Test verboden gebruikersnaam en weergavenaam afzonderlijk.
* Breng `_diff_objects` onder bij revisievergelijking. Test dat vervangen versies en documentobjecten buiten de vergelijking blijven.
* Voer `python scripts/check_console_ownership.py --snapshot` uit. Zonder object telt Azure 15 klassen en Durable 14. Inclusief de constructors overlappen 27 en 26 functienamen, met descriptors 29 en 28. Voor de 23 kritieke namen zijn er 13 en 12 extra implementaties. Herhaal op PostgreSQL met `python -m pytest -q tests/test_console_decision_order.py tests/test_console_publication_chain.py tests/test_a09_source_repair.py` voordat een laag vervalt.
