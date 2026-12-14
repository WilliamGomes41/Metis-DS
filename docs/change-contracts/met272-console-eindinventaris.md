# MET-272 · Eindinventaris van de console

De negentien wijzigingen van #1482 tot en met #1500 verplaatsten beslissingen naar de domeinen. De vijfde en laatste afrondende PR voegt een ketenproef toe. De console is kleiner en de publicatiecontrole heeft één tussenstap minder. De productieklassen hebben nog steeds dezelfde overervingsdiepte. Een besluit over vervanging van overerving door compositie valt buiten deze reeks.

## Wat de proef bewijst

`tests/test_console_publication_chain.py` gebruikt de productieopbouw van Durable en Azure met PostgreSQL. De bestaande opstelling uit `tests/test_console_publication_c5.py` registreert HTML via ingest, vormt kandidaten met een gesimuleerde modelrespons, laat een aangewezen reviewer één object goedkeuren en handelt de overige kandidaten af. Model en blobopslag zijn lokaal gesimuleerd.

1. De reviewwerkvoorraad is leeg. Precies één object uit dezelfde familie en klasse is selecteerbaar en de bronhash komt overeen.
2. De reviewer mag niet publiceren. Vervanging van de bronbytes blokkeert de gereedheidscontrole voor de uitgever. Er is nog geen canonieke uitgave en revisie en reviewaudit blijven gelijk.
3. Na herstel van de bron en herstart publiceert de uitgever. Na nog een herstart verwijzen workflow en canonieke opslag naar dezelfde uitgave. De bronhash en de volledige lijst object-ID’s kloppen. De publicatieteller staat op nul.

`tests/test_vsa_publish_document_v1.py` onderbreekt afzonderlijk de canonieke schrijfactie en de workflow vóór en na het schrijven. Bij herstel na een canonieke commit moet dezelfde uitgave worden hergebruikt. `tests/test_a09_source_repair.py` controleert onder meer ingetrokken bevoegdheid, een concurrerende revisie, bronwijziging en de twee auditgebeurtenissen na herstart. Deze proeven dekken geen live Azure-configuratie, alle documentsoorten of alle externe aanroepers.

## Meting

Vergelijking van `6908d014` (vóór #1482) en `ee374238` (na #1500). De laatste PR wijzigt geen productiecode.

| Module | Regels | Functiedefinities | Directe interne afhankelijkheden |
| --- | ---: | ---: | ---: |
| operations_console_v1 | 4.753 → 1.560 | 145 → 105 | 93 → 78 |
| review/closed_review_loop_v1 | 654 → 627 | 28 → 26 | 19 → 19 |
| operations_console_app | 4.416 → 4.416 | 99 → 99 | 80 → 80 |

De eerste module werd 3.193 regels kleiner (67,2%). In heel `src` kwamen netto 719 regels bij over 37 bestanden. De HTTP-module bleef even groot. De telling gebruikt `splitlines()`, alle AST-nodes van type `FunctionDef` inclusief geneste functies en unieke absolute imports onder `src` op alle niveaus. Bij een geïmporteerde submodule telt het eigen Python-bestand, anders de module van de import. De klasse OperationsConsole zelf ging van 107 naar 81 direct gedefinieerde methoden.

| Maatstaf | Azure | Durable |
| --- | ---: | ---: |
| Diepte zonder object | 15 → 15 | 14 → 14 |
| Constructors | 6 → 6 | 6 → 6 |
| Meervoudig gedefinieerde functienamen | 27 → 27 | 26 → 26 |
| Idem inclusief descriptors | 29 → 29 | 28 → 28 |
| Kritieke namen met meerdere implementaties | 10 → 10 | 9 → 9 |
| Extra implementaties boven de eerste voor de 23 kritieke namen | 14 → 13 | 13 → 12 |

Alleen `consider_publish` verliest een definitie. De eerste eigenaar van alle 23 kritieke namen blijft dezelfde. De CI-controle vergelijkt per naam de volgorde, groei en eerste kritieke eigenaar met de basiscommit. Ze bewijst niet dat iedere noodzakelijke controle tijdens uitvoering wordt aangeroepen.

## Beslissingen en transactiegrenzen

- **Correctie.** ReviewClosureConsole controleert de reviewopslag en de wijzigbaarheid. ClosedLoopReviewConsole controleert de brongebonden correctie. De expliciete ingang `_correct_object_revision` verwijst naar `review/object_correction_v1.py`. Daar gelden rol, toewijzing en verwachte revisie. Na voorbereiding worden onder het schrijfslot bron, revisie en bevoegdheid opnieuw gecontroleerd. De revisie, gewijzigde koppelingen en audit horen bij dezelfde opslagopdracht.
- **Review.** ReviewClosureConsole leidt de indiening naar de herstelcontrole, opvolging en uiteindelijk de beslissing in `review/first_review_v1.py`. De tweede beoordeling heeft eigen goedkeurings- en afwijzingsfuncties. Een rechtstreekse basisklasseaanroep kan tussencontroles overslaan. Productieaanroepers moeten de samengestelde console gebruiken.
- **Gereedheid.** PublicationReadinessMixin controleert de uitgeversrol bij `consider_publish` en vraagt de actuele beoordeling op. De onderliggende compatibiliteitsingang gebruikt dezelfde beoordeling. De extra doorstap in ClosedLoopReviewConsole verviel in #1485. De technische controle en controle op conflicterende beoordelingen blijven nodig.
- **Publicatie.** `publication/document_publication_v1.py` controleert de uitgeversrol, neemt het schrijfslot, opent de workflowtransactie en vergrendelt de documentrij vóór herladen. Bij de toepasselijke boomroute wordt de bevestigde selectie opnieuw vergeleken. DurablePublicationConsole controleert de rol opnieuw en hergebruikt een bestaande uitgave. De canonieke commit is onafhankelijk van de workflowtransactie. Azure voegt bronverificatie toe.

## Overerving en effectieve eigenaren

De eerste klasse in elke rij is de effectieve ingang. De volgorde toont waar Python een naam vindt, niet welke methoden elkaar aanroepen. De tabel bevat alle kritieke namen en alle meervoudige definities inclusief descriptors. Beide consoles delen de volgorde tenzij anders vermeld.

| Methode | Kritiek | Zoekvolgorde na #1500 |
| --- | --- | --- |
| `__init__` | nee | `_PostgresRemainingWorkflowMixin` → `_PostgresWorkflowReviewMixin` → `_PostgresWorkflowDocumentsMixin` → `_PostgresIdentityMixin` → `DurablePublicationConsole` → `OperationsConsole` |
| `_apply_release_state` | nee | `_PostgresWorkflowDocumentsMixin` → `DurablePublicationConsole` |
| `_apply_review_decision` | ja | `OperationsConsole` |
| `_apply_review_submission` | ja | `ReviewClosureConsole` |
| `_correct_object_revision` | ja | `OperationsConsole` |
| `_correct_source_bound_object` | ja | `ClosedLoopReviewConsole` |
| `_delete_unpublished_snapshot_authority` | nee | `_PostgresWorkflowDocumentsMixin` → `OperationsConsole` |
| `_delete_unpublished_snapshot_locked` | nee | `_PostgresWorkflowDocumentsMixin` → `OperationsConsole` |
| `_disposition_conflicts` | ja | `ClosedLoopReviewConsole` |
| `_envelope` | nee | `_PostgresWorkflowDocumentsMixin` → `OperationsConsole` |
| `_public_account` | nee | `_PostgresIdentityMixin` → `OperationsConsole` |
| `_publish_locked` | ja | `DurablePublicationConsole` |
| `_read_publication_readiness` | ja | `PublicationReadinessMixin` |
| `_recover_after_failed_correction` | nee | `_PostgresWorkflowReviewMixin` → `OperationsConsole` |
| `_reload_store_locked` | nee | `_PostgresWorkflowReviewMixin` → `_PostgresWorkflowDocumentsMixin` |
| `_require_mutable_working_revision` | ja | `OperationsConsole` |
| `_require_review_store_configured` | ja | `_PostgresWorkflowReviewMixin` → `_PostgresWorkflowDocumentsMixin` |
| `_require_role` | ja | `_PostgresIdentityMixin` → `OperationsConsole` |
| `_resolve_named_reviewers` | nee | `_PostgresIdentityMixin` → `OperationsConsole` |
| `_review_with_follow_up` | ja | `ClosedLoopReviewConsole` |
| `_review_with_repair_gate` | ja | `DeterministicRepairReviewConsole` |
| `_source_repair_provenance_patch` | nee | `ReviewClosureConsole` → `DeterministicRepairReviewConsole` |
| `_submit_review_resolution` | ja | `ReviewClosureConsole` |
| `_verify_publication_sources` | ja | Azure `AzureAuthoritativePublicationConsole` → `DurablePublicationConsole`<br>Durable `DurablePublicationConsole` |
| `accept_source_continuation` | nee | `DeterministicRepairReviewConsole` → `OperationsConsole` |
| `batch_review_normal_risk` | ja | `ClosedLoopReviewConsole` → `ProportionateReviewConsole` |
| `consider_publish` | ja | `PublicationReadinessMixin` → `OperationsConsole` |
| `correct_object` | ja | `ReviewClosureConsole` → `ClosedLoopReviewConsole` → `OperationsConsole` |
| `document_release_serving_status` | nee | `DurablePublicationConsole` → `DocumentStatusReadinessMixin` |
| `family_tree` | nee | `_PostgresBadgeCountsMixin` → `OperationsConsole` |
| `list_envelopes` | nee | `_PostgresWorkflowDocumentsMixin` → `OperationsConsole` |
| `next_review_object_id` | nee | `ProportionateReviewConsole` → `OperationsConsole` |
| `object_review_bindings` | ja | `_PostgresWorkflowReviewMixin` → `OperationsConsole` |
| `publication_readiness` | ja | `PublicationReadinessMixin` |
| `publish` | ja | `OperationsConsole` |
| `repair_kind_for_submission` | nee | `ReviewClosureConsole` → `DeterministicRepairReviewConsole` |
| `review_object` | ja | `ReviewClosureConsole` → `DeterministicRepairReviewConsole` → `ClosedLoopReviewConsole` → `OperationsConsole` |
| `select_for_question` | nee | `ClosedLoopReviewConsole` → `OperationsConsole` |
| `snapshot_is_published` | nee | `_PostgresBadgeCountsMixin` → `DurablePublicationConsole` |
| `submit_review_resolution` | ja | `ReviewClosureConsole` → `DeterministicRepairReviewConsole` |
| `technical_publication_readiness` | ja | `ClosedLoopReviewConsole` → `OperationsConsole` |
| `waiting_task_counts` | nee | `_PostgresBadgeCountsMixin` → `OperationsConsole` |

## Resterende methoden van OperationsConsole

De onderstaande groepen omvatten alle 81 directe methodedefinities. De indeling geeft de huidige reden voor behoud. De expliciet genoemde beslisregels verdienen beoordeling bij een vervolg op de overerving.

| Functie en reden voor behoud | Methoden |
| --- | --- |
| Initialisatie en begrenzing van lees- en schrijfoperaties | `document_read_operation`, `_document_reads`, `__init__`, `_store_write_lock` |
| Revisies vastzetten, gewijzigde documenten bepalen en gepubliceerde revisies beschermen | `_rebase_snapshot_map`, `_objects_expected_revs`, `_save_objects_pinned`, `_require_mutable_working_revision`, `_changed_snapshot_ids`, `_guard_prepared_working_revision_mutation` |
| Identiteit, accounts en reviewconfiguratie. Hier staan nog rol- en invoercontroles | `_require_role`, `_envelope`, `public_signup`, `_public_account`, `_resolve_named_reviewers`, `manage_review_participation`, `change_review_policy`, `update_decision_graph`, `confirm_decision_graph`, `_validated_review_policy`, `create_managed_account` |
| Reviewkoppelingen, revisieopslag en relaties coördineren | `object_review_bindings`, `_prepare_knowledge_revision`, `_commit_knowledge_change`, `confirm_relations` |
| Bronbytes en bronidentiteit verifiëren | `_source_cache_path`, `_verified_source_bytes`, `_assert_source_work_unchanged` |
| Invoer en bronselectie aansturen. Ingest kiest nog de route voor beslisbomen en valideert klasse, titel, datum en versie | `_ingest_operational`, `ingest`, `create_review_successor`, `_durable_receipt`, `receive_source`, `reserve_source_selection`, `execute_source_selection` |
| Verwerkingsinvoer samenstellen, taakopslag aansluiten en hervatten aansturen | `_processing_limits`, `_bounded_semantic_preparation`, `_formation_envelope`, `_tree_envelope`, `_processing_command_envelope`, `_processing_history_envelope`, `_processing_envelope`, `processing_status`, `_read_current_objects`, `_can_resume_formation`, `resume_formation`, `_reprocessing_transaction`, `_diagnostic_writer`, `authorize_processing_recovery` |
| Fouten vastleggen, opnieuw proberen en herverwerking starten | `_record_processing_failure`, `_source_attempt_failure`, `_execute_source_attempt`, `retry_pre_review`, `reextract_unpublished` |
| Verwijderen onder het bestaande slot met de juiste opslagvoorzieningen | `_maybe_remove_unpublished_freeze_bytes`, `_delete_unpublished_snapshot_authority`, `delete_unpublished_snapshot`, `_delete_unpublished_snapshot_locked` |
| Extractie, historische bronweergave en vergelijking van kandidaatversies. De verschillen worden nog lokaal berekend | `_extract`, `_legacy_review_source_envelope`, `_prepared_review_source`, `prepare_review_source_views`, `configure_source_processing`, `_fragments_and_spec`, `_diff_objects` |
| Ontvangstbewijs en leesprojecties leveren, volgend reviewobject opvragen | `_receipt`, `snapshot_objects`, `snapshot_containers`, `next_review_object_id` |
| Menselijke reviewer bewaken, context bevestigen, herstel en weigering van stille mutaties | `_require_human_reviewer`, `confirm_source_context`, `_recover_after_failed_correction`, `silently_edit_object` |
| Gereedheid en publicatie verbinden met de geverifieerde bronopslag | `technical_publication_readiness`, `_publication_source_blocker`, `consider_publish`, `publish` |
| Compatibiliteit voor lijsten, opdrachten op documentnaam en de onderzoekerstoegang | `list_envelopes`, `move_family_document`, `promote_class_document`, `researcher_path` |

### Gekoppelde functies

Deze namen blijven beschikbaar op de klasse om bestaande aanroepers en hun parameters te ondersteunen. De koppelingen voegen geen nieuwe methode met een eigen functiebody toe.

| Naam | Implementatie in de klasse |
| --- | --- |
| `waiting_task_counts` | `task_counts_v1.waiting_task_counts` |
| `confirm_object_type` | `object_type_confirmation_v1.confirm_object_type` |
| `open_source_passage` | `source_passages_v1.open_source_passage` |
| `_require_open_original` | `source_passages_v1._require_open_original` |
| `_open_original_reader` | `source_passages_v1._open_original_reader` |
| `account_source_page` | `source_accounting_v1.account_source_page` |
| `_read_source_fragments` | `source_views_v1._read_source_fragments` |
| `_require_resolved_candidate_source` | `source_views_v1._require_resolved_candidate_source` |
| `review_source_fragments` | `source_views_v1.review_source_fragments` |
| `resolve_family_label` | `document_families_v1.resolve_family_label` |
| `family_tree` | `document_families_v1.family_tree` |
| `move_family` | `document_families_v1.move_family` |
| `promote_class` | `klasse_wijzigen_v1.promote_class` |
| `_apply_review_decision` | `first_review_v1.apply_review_decision` |
| `review_object` | `partialmethod(_apply_review_decision, None)` |
| `approve_second_review` | `second_review_v1.approve_second_review` |
| `reject_second_review` | `second_review_v1.reject_second_review` |
| `correct_object` | `object_correction_v1.correct_object` |
| `_correct_object_revision` | `object_correction_v1.correct_object` |
| `accept_source_continuation` | `source_continuation_v1.accept_source_continuation` |
| `live_snapshot` | `document_selection_v1.live_snapshot` |
| `select_for_question` | `document_selection_v1.select_for_question` |
| `resolve_document` | `document_selection_v1.resolve_document` |

## Beoordeling en vervolg

De afgesproken reeks en de ketenproef zijn afgerond. De daling van de kritieke overlap is beperkt tot één definitie per console. De ingangen voor correctie, review, rollen en publicatie worden nog via overerving gekozen. Ook de invoerregels in `ingest`, de menselijke reviewercontrole en de lokale vergelijking in `_diff_objects` verhinderen de conclusie dat alle domeinregels buiten de console staan. Modulefuncties zoals `review_stacks` vallen buiten de telling van de 81 methoden.

Behoud de werkende route totdat een vervolg per kritieke handeling de verantwoordelijke functie, aanroepvolgorde en transactiegrens expliciet heeft vastgelegd. Begin bij de vier definities van `review_object` en de drie van `correct_object`. Controleer daarbij ook de zes constructors. Verwijder geen ingang uitsluitend omdat zoekopdrachten alleen testgebruik tonen.

### Reproductie

Voer onderstaande opdrachten uit op de eindversie met de repositorydependencies en de PostgreSQL-testomgeving. Voor de eerste meting kan dezelfde checker met `--snapshot` vanuit een aparte checkout van `6908d014` worden uitgevoerd. Tel voor elke naam in `CRITICAL` het aantal klassen na de eerste en sommeer per console.

```sh
git diff --shortstat 6908d014 ee374238 -- src
python scripts/check_console_ownership.py --base 6908d014
python scripts/check_import_cycles.py
python -m pytest -q tests/test_console_publication_chain.py tests/test_vsa_publish_document_v1.py tests/test_a09_source_repair.py tests/test_t12_publication_readiness_authority.py tests/test_queue_selection.py
```
