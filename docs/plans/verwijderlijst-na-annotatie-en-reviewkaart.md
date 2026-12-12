# Verwijderlijst na annotatie-vorming en de nieuwe reviewkaart

> Tweede controle verwerkt op 11 november 2026. Uitvoering: [verwijderplan](verwijderplan-na-annotatie-en-reviewkaart.md), #1047 / MET-69 onder MET-11. Dit document blijft een kandidateninventaris.

Change class: C — deze inventaris verandert geen runtimegedrag.
Rewrite risk: none — voor deze lijst. Elke verwijdering uit deel B is Class A of B met
eigen contract; de vorming- en reviewkern zijn `Rewrite risk: high`.

Opdracht William (2026-11-11): neem de veranderingen in Linear en GitHub door en maak
een lijst van code en modules die ontkoppeld en verwijderd moeten worden, zodat er geen
dode code en geen tweede weg of tweede schrijfroute overblijft.

## Basis en methode

- Code: `main` `d5715e61ca47554b89853f190202ad388c30ed07` (na de merge van #1046).
- Gelezen: Linear MET-57 (#1013), MET-61 (#1017, HA-4), MET-56 (#995, KO-programma);
  `docs/plans/ko-statechart-program.md` (KO-5, KO-6);
  `docs/change-contracts/1012-ko5-single-way.md`,
  `1017-human-annotation-transition.md`, `1017-prose-transition.md`;
  `docs/architecture/prose-transition-1017.md`; `docs/LEGACY_ROUTES.md`;
  `config/code_lifecycle_inventory.v1.json` (peildatum 2026-10-04, dus van vóór de annotatieroute).
- Gemeten op de code: de importgraaf van alle `src`-modules, `vulture` over `src` en
  `scripts` (zonder tests, zodat "alleen door tests gebruikt" zichtbaar wordt), elke
  naam daarna met `grep -w` nagelopen in `src`, `scripts`, `.github` en `db`, en de
  volledige lijst van HTTP-routes met hun eigenaar.

Dit is statische inspectie. Aanroepen via `getattr`, een ingang die een operator
buiten de repo gebruikt, en gedrag op productiedata zijn hiermee niet uitgesloten.
Niets in deze lijst is uitgevoerd of getest als verwijdering.

## Doelbeeld: één weg

| Stap | De ene route | Eigenaar |
| --- | --- | --- |
| Vorming van proza | bron openen → annoteren → afsluiten → bouwen | `/annotations/*`, `human_annotation_v1`, `human_annotation_build_v1` |
| Kandidaten maken | deterministische materialisatie | `knowledge_materialisation_v1.materialise_knowledge_candidates` (harde invariant in `AGENTS.md`) |
| Vorming van een beslisboom | bestaande boomroute | `decision_tree_route_v1` |
| Beoordelen | reviewkaart met inhoudsopgave en drie vragen | `ko_review_page_v1`, `ko_document_context_ui_v1` |
| Opslaan van een besluit | één command, één transitietabel | `POST /review` → `review_command_v1` → `ko_transitions_v1.apply_ko_event` |
| Terugzien | bon na opslag | `ko_receipt_ui_v1` |
| Publiceren en serving | canoniek register | `PostgresCanonicalPublicationStore` |

Alles hieronder wijkt van dit doelbeeld af of wordt er niet meer door gebruikt.

## A. Kandidaten zonder aangetoonde productie-aanroep

### A1. Geen directe aanroep gevonden, ook niet door tests

#1047 verwijdert uitsluitend `validate_source_integrity`, `knowledge_open_count`,
`session_is_expired` en `list_processing_history_inputs`. De tabel bewaart hun
oorspronkelijke vindplaatsen. #1221 behandelt de twee overige functies.

| Plek | Naam | Opmerking |
| --- | --- | --- |
| `src/integrity_kernel.py:160` | `validate_source_integrity` | Komt nergens anders voor |
| `src/operations_console_app.py:1997` | `knowledge_open_count` | Alleen nog genoemd in `docs/change-contracts/domain-workplaces.md` |
| `src/operations_console_v1.py:355` | `session_is_expired` | Komt nergens anders voor |
| `src/review/deterministic_review_repair_v1.py:360` | `_finalize_source_provenance` | Verwijderd in #1221. Bronselectie en samenvoegen gebruiken beide de bronverificatie en hashregels in `OperationsConsole.correct_object`. De oude wrapper had op `068b2a6f` geen aanroeper in de repository. De hersteltests doorlopen de reviewroute, herstart en rollback. |
| `src/workflows/workflow_documents_cutover_v1.py:420` | `list_processing_history_inputs` | Komt nergens anders voor |
| `src/workflows/workflow_remaining_cutover_v1.py:149` | `prior_object_audit_history` | Behouden in #1221 voor eerder gearchiveerde klassewijzigingen. De PostgreSQL-console leest de objecten uit het opgeslagen dossier. De regressietest leest twee wijzigingen na migratie en herstart, inclusief metadata, objectversies en volgorde. [Behoudsbesluit](../change-contracts/semantic-only-formation.md) · [Gedragstest](../../tests/test_workflow_remaining_cutover_v1.py) |
| `src/storage_prepare.py` | hele module | `LEGACY-UNUSED`, maar expliciet behouden als OPENVRAAG-S3 in `docs/history/DEAD_CODE_REMOVAL.md`; extern operatorgebruik eerst besluiten |

### A2. Alleen nog door tests gebruikt

De statische inspectie vond alleen testaanroepen; de aantallen horen bij de
inspectiebasis. Dit bewijst niet dat het contract vervalt. Bepaal eerst testdoel,
herstelcontract en operatorgebruik. Verwijder geen test om een verwijdering groen
te krijgen. Controleer ook of de functie bewust een weigering bewijst
(`public_signup`, `silently_edit_object`): dan hoort de weigering in de test thuis, niet
als methode op de console.

| Module | Namen (testbestanden) |
| --- | --- |
| `src/operations_console_v1.py` | `remaining_unclassified` (6), `remaining_not_duty` (1), `_save_objects_pinned` (1), `public_signup` (1), `snapshot_containers` (3), `silently_edit_object` (1), `live_snapshot` (1), `researcher_path` (1) |
| `src/operations_console_app.py` | `_coverage_panel` (1), `_processing_diagnostics_html` (2) |
| `src/review/beslisboom_path_v1.py` | `scorelist_item_model`, `boom_serving_activated`, `class_outranks`, `split_or_reject_multi_bullet_outcome`, `outcome_strength_applies`, `preferred_same_family_advice` (elk 1) |
| `src/review/proportionate_review_v1.py` | `normal_risk_batch_counts` (1) |
| `src/review/review_duty_v1.py` | `repair_duty_count` (1) |
| `src/review/domain_dimensions_v1.py` | `project_review_domain_dimensions` (1) |
| `src/review/review_ledger.py` | `unregister_backend` (5) — testhulp; hoort in testondersteuning |
| `src/vorming/admission_gate_v1.py` | `blocked_audit_lane` (5) |
| `src/vorming/extract_metrics_v1.py` | `extract_quality_claim_allowed` (3), `compute_extract_metrics` (3), `measure_admission_language_variation` (2) — de hele module (761 regels) heeft geen productie-importeur |
| `src/vorming/heading_parent_list_v1.py` | `freeze_heading_anchors` (1), `default_structural_parent` (1) |
| `src/vorming/recommendation_semantics_v1.py` | `legacy_recommendation_semantics_view` (1) |
| `src/knowledge_relations_v1.py` | `knowledge_relation_set_hash` (1), `legacy_knowledge_relations_view` (1) |
| `src/object_taxonomy_v1.py` | `stamp_value` (1), `is_truncated_sentence` (1), `is_tiny_confirmable_text` (4) |
| `src/serving_relations_v1.py` | `applies_if_targets` (1), `except_if_targets` (1) |
| `src/publication/published_projection_v1.py` | `PublishedProjection` (1) — hele module zonder productie-importeur |
| `src/publication/publication_refusal_store_v1.py` | `store_path` (2), `read_records` (1) |
| `src/publication/publish_refusal_audit_v1.py` | `suppressed_failure_count` (1) |
| `src/compiled_knowledge_v1.py` | `compiled_knowledge_inputs` (1) — hele module zonder productie-importeur |
| `src/audit_retention_v1.py` | `AuditRetentionService` (3), `list_archived` (2) — behouden onder `audit-room-retirement.md` |
| `src/workflows/workflow_remaining_cutover_v1.py` | `PostgresAuditRegistry` (3) — behouden audit-/herstelonderdeel |
| `src/workflows/workflow_review_postgres_v1.py` | `read_events_after` (1) |
| `src/workflows/operational_document_inputs_v1.py` | `prepare_operational_inputs` (3), `activate_operational_inputs` (3) — zie B8 |
| `src/workflows/processing_archives_v1.py` | `processing_archive_header` (1) |
| `src/vorming/decision_tree_experiment_v1.py` | `route_output` (1), `compare_to_reference` (1) |
| Overig | `storage_app_settings` (`deploy_identity_v1`), `class_change_consequence` (`klasse_wijzigen_v1`), `validate_extract_gold` (`evaluation/validate_golden_set`), `assert_url_destination_allowed` (`ingest_limits_v1`), `apply_clean_wwwroot` (`runtime_data_inventory_v1`) |

#### Stap 4 · Besluiten over kwaliteitsmeting (#1211, 29 november 2026)

Beide modules zijn verplaatst naar `src/evaluation/`. Hun aanroepers in deze
repository zijn acceptatietests. De inventaris hierboven beschrijft de eerdere
situatie. De referentiedatasets staan in `data/golden/`, `data/holdout/` en
`data/audit/`.

| Module en functie | Eigenaar | Besluit en aangetoonde functie | Aanroeper die dit controleert |
| --- | --- | --- | --- |
| `extract_metrics_v1.compute_extract_metrics` | Extractie-evaluatie | Verplaatst. Een onterecht geselecteerde passage verlaagt de precisie. | `tests/test_extract_metrics_independent_quality.py` |
| `extract_metrics_v1.extract_quality_claim_allowed` | Extractie-evaluatie | Verplaatst. Het vastgelegde onafhankelijke referentiepakket kan een kwaliteitsclaim dragen. Een ontwikkelfixture wordt geweigerd. | `tests/test_extract_metrics_wave4_quality_claim.py` |
| `extract_metrics_v1.measure_admission_language_variation` | Extractie-evaluatie | Verplaatst. Telt gemiste passages en onterechte toelatingen bij taalvariatie. | `tests/test_admission_language_variation.py` |
| `audit_semantic_safety_v1.load_frozen_safety_suite` | Semantische veiligheidsevaluatie | Verplaatst. Valideert de hash en risicodekking van de vaste referentieset. | `tests/test_audit_semantic_safety_v1.py` |
| `audit_semantic_safety_v1.run_frozen_semantic_safety_suite` | Semantische veiligheidsevaluatie | Verplaatst. Rapporteert per casus onder meer een weggevallen voorwaarde of een afgewezen voorstel. | `tests/test_audit_semantic_safety_v1.py` |

#### Stap 4 · Besluiten over afgeleide publicatie en kennis (#1213)

| Symbool | Eigenaar en laatst aangetoonde aanroeper | Besluit en bewijs |
| --- | --- | --- |
| `PublishedProjection` | Publicatie. Alleen de terugtrekproef in `test_v212_kernel_v211_ingest_v210_console.py` gebruikte de klasse. | Verwijderd. `test_lifecycle_withdrawal_recovery_v1.py` trekt een release in via HTTP en controleert via de Product API zowel het ingetrokken document als het andere actieve document. |
| `atomic_replace_projection` | Testdata voor de Product API. Drie fixturetestsuites schreven hiermee JSONL. | Verwijderd. De suites voor protocol v2.12, v2.13 en reviewvolledigheid gebruiken de bestaande `write_jsonl` uit `src.retrieval.retrieval_projection_v2` om hun testgegevens te schrijven. |
| `compiled_knowledge_inputs` | Afgeleide kennis na publicatie (PROTOCOL §12.1). Alleen `tests/test_llm_provider_v1.py` importeert de functie. | Behouden op het gedocumenteerde importpad. De functie levert actieve objecten en publicatiegegevens na verificatie van de bronbytes. De tests bewaken ook weigering bij een afwijkende bron of dubbel object. De compiler zelf is een toekomstige functie. |

#### Stap 4 · Historische routevergelijkingen (#1215)

De laatste console-aanroeper verdween in #1188. Het contract voor de annotatieroute
(#1015) bewaart de opgeslagen experimenten als alleen-lezen bewijs.

| Symbool in `src/settings/route_comparison_v1.py` | Eigenaar en laatst aangetoonde aanroeper | Besluit en bewijs |
| --- | --- | --- |
| `claim_arm`, `finish_arm`, `fail_arm` | Experimentuitvoering. Alleen de levenscyclustest startte en voltooide nog pogingen. | Verwijderd. De oude HTTP-runroute geeft ook met een bestaand dossier 404. |
| `assess`, `analyze`, `close`, `cancel` | Experimentbeoordeling. Alleen de levenscyclustest schreef nog beoordelingen, rapporten en besluiten. | Verwijderd. Bestaande beoordelingen, rapporten, besluiten en gebeurtenissen zijn via `get` integraal teruggelezen. |
| `ComparisonStore.create`, `ComparisonStore.change` en hun schrijf- en vergrendelcode | Experimentopslag. Alleen de levenscyclustest maakte of wijzigde nog dossiers. | Verwijderd. De lezer schrijft geen lockbestanden en werkt binnen een alleen-lezen PostgreSQL-transactie. |
| `ComparisonStore.get`, `ComparisonStore.list`, `blind_view` | Historisch experimenteel bewijs. De archieftests lezen afgesloten en lopende dossiers. | Behouden. `tests/test_route_comparison_v1.py` controleert beide opslagvormen, snapshotbereik, eigenaarsfilter en de oorspronkelijke geblindeerde uitvoer. |

### A3. Modules zonder importeur in `src`

Geen andere `src`-module importeert deze. Ze leven op een script, een test of een
CLI-ingang. Het register noemt `protocol_approval_manifest`, `register_source_binary`,
`azure_step9_cutover_v1` en `g2_azure_preflight` al `ACTIVE-OPERATOR` onder oude
paden. Behoud die status tot nieuw bewijs of een expliciet uitfaseringsbesluit.

| Module | Regels | Gebruikt door | Voorstel |
| --- | --- | --- | --- |
| `src/audit_pdf_text_completeness.py` | 90 | 1 test | Verwijderen, tenzij een operator het los draait |
| `src/protocol_approval_manifest.py` | 69 | 1 test | `ACTIVE-OPERATOR`; gebruik en uitfasering eerst vaststellen |
| `src/ingest/register_source_binary.py` | 122 | 2 tests | `ACTIVE-OPERATOR` onder oud plat pad; behouden tot gebruik/uitfasering is vastgesteld |
| `src/vorming/decision_tree_experiment_v1.py` | 154 | 1 script, 1 test | Experiment; verwijderen na besluit over de boomroute |
| `src/evaluation/*` (vier modules) | 586 | tests, shellscripts | Evaluatiegereedschap; houden als dat zo bedoeld is |
| `src/publication/legacy_canonical_recovery_v1.py` | 238 | 1 script, 2 tests | Hersteltool; verwijderen zodra het herstel aantoonbaar klaar is |
| `src/azure_step9_cutover_v1.py`, `src/g2_azure_preflight.py` | 693 | eenmalige cutover-scripts | Verwijderen als de cutover is afgesloten |
| `src/workflows/workflow_postgres_migration_v1.py`, `workflow_chain_recovery_v1.py`, `account_retirement_v1.py` | 1.439 | scripts | Operatorgereedschap; houden |

#### Stap 4 · Zelfstandige beheercommando’s (#1217)

De controle op `main` `068b2a6f` omvatte Python-imports en CLI-aanroepen in
`src/`, `scripts/` en tests, de runbooks, de GitHub-workflows, de Azure-pipeline
en de verpakte ingang in `pyproject.toml`. In deze repository is geen geplande
taak gevonden die een van de vijf commando’s start. De eigenaar hieronder is de
rol die over behoud of uitfasering gaat. De tabel onderscheidt geteste functies
van bekend gebruik door een beheerder.

| Commando (vanaf de repositoryroot met `python -m`) | Eigenaar / aangetoond gebruik op de onderzochte basis | Besluit en toets |
| --- | --- | --- |
| `src.audit_pdf_text_completeness` | PDF-broncontrole. `test_pdf_text_completeness.py` gebruikt de functies voor visueel beoordeelde tekstankers. Het levenscyclusregister noemt dit operatorgereedschap. | **Behouden.** Bij twee ankers waarvan er één op de opgegeven pagina ontbreekt, schrijft de CLI het rapport met één geslaagd en één mislukt anker en eindigt met code 2. |
| `src.evaluation.validate_golden_set` | Retrieval- en extractie-evaluatie. De retrievaltest gebruikt `validate`. Vier extractietestsuites gebruiken de Python-functie `validate_extract_gold`. De historische [stap 6](../history/STEP6_RETRIEVAL_ACCEPTANCE_PREP_REPORT.md) beschrijft de retrievalset. | **Behouden.** De CLI toetst retrievalvragen. De vastgelegde set voor fractuurpreventie levert 24 geldige vragen op, waarvan zes een onthouding vereisen. |
| `src.ingest.register_source_binary` | Bronbeheer. `test_register_source_binary.py` en `test_g2_source_store.py` gebruiken de registratiecode voor de exacte bronbytes en de opslaglocatie. | **Behouden.** Het commando schrijft de SHA-256-hash van het bestand in een JSON-register. Bij lokale registratie zonder onveranderlijke opslaglocatie blijft de status `blocked_pending_immutable_storage`. |
| `src.protocol_approval_manifest` | Projecteigenaar voor protocolgoedkeuring. De historische auditketen bevat goedkeuringsmanifesten onder `data/assurance/`. `test_protocol_approval_manifest.py` controleert het formaat. | **Behouden voor historische reconstructie.** Met het oorspronkelijke documentpad en de vastgelegde commit schrijft de CLI versie 2.2 byte voor byte gelijk aan `data/assurance/protocol_v2_2_approval.json`. |
| `src.storage_prepare` | Projecteigenaar / beheerder van de pilot. Alleen het [historische stappenplan](../history/STEP5_PREP_README.md) noemt een uitvoering. In de applicatie, tests en beheerscripts is op de onderzochte basis geen aanroeper gevonden. | **Besluit nodig (OPENVRAAG-S3).** Wordt dit commando buiten Git nog gebruikt voor een import of taak? Tot de eigenaar uitfasering bevestigt, blijft het bestaande pad beschikbaar. De proef met twee objecten gaf één goedgekeurde uitvoerregel en één geblokkeerd object in het rapport. |

De vier behouden module-ingangen zijn via een nieuw Python-proces getest, inclusief
exitcode en geschreven bestand. [CLI-contracttests](../../tests/test_operator_cli_contracts.py)

## B. Tweede wegen die nog aanstaan: eerst ontkoppelen, dan verwijderen

### B1. Oude AI-vorming van proza naast annotatie

De kaart staat al in `docs/change-contracts/1017-human-annotation-transition.md`
("Huidige codekaart en benodigde subtractie"). Stand op deze code:

- **Al gedaan:** `document_spec` staat in `document_spec_v1`; bronfilters in
  `prepared_source_views_v1`; leescontracten in `semantic_proposal_contract_v1`;
  boomtransport in `bounded_model_call_v1`. Het stopcommando per werkrevisie bestaat
  (`prose_transition_v1`).
- **Nog aan:** `console_asgi` installeert `bind_pre_review_semantic_processing` bij
  elke start. `POST /source-selection/start` reserveert nog een AI-poging voor proza
  dat niet door een mens is overgenomen. De knop "Hervatten" gebruikt die ingang.
  `/tree/reprocess` en `/tree/resume-formation` navigeren alleen naar bronselectie.
  `/tree/processing-recovery` autoriseert herstel als afzonderlijke handeling.
  Bestaande pending taken en interne/achtergrondcallers moeten ook worden gesloten.

Te verwijderen na de bewezen overgang, in deze volgorde:

1. Ingangen: `POST /source-selection/start` voor proza, herstelautorisatie en
   interne/achtergrondcallers voor proza, en de experimenten die oude proza kunnen uitvoeren
   (`settings/audit_semantic_safety_v1`, `settings/route_comparison_app_v1` importeren
   `semantic_units_before_review`).
2. Uitvoering: in `pre_review_semantic_v1` de prompts, het proposalschema, de
   providercall en de modelmodi (`_semantic_instruction`, `_request_payload`,
   `_provider_proposal`, `_semantic_execution_before_review`,
   `semantic_units_before_review`, `semantic_spec_from_fragments`). Wat de boom nodig
   heeft, blijft in `decision_tree_route_v1` en `bounded_model_call_v1`.
3. Alles wat alleen de oude uitvoering dient. Kandidaten, per stuk na te lopen op
   boom- en historiegebruik: `semantic_passage_v1` (1.092 regels),
   `semantic_transform_generic_v1`, `semantic_replay_v1`, `bounded_formation_v1`,
   `recoverable_formation_v1`, `formation_checkpoint_v1`, `recommendation_task_plan_v1`,
   `recommendation_coverage_v1`, `context_scan_v1`, `source_bound_fields_v2` en `_v3`,
   `passage_formation_policy_v1`, `processing_document_budget_v1`.
4. De tijdelijke re-exports in `pre_review_semantic_v1`, daarna het bestand zelf en de
   startup-binding.
5. Scripts die de oude uitvoering aanroepen: `measure_source_task_reuse.py`,
   `measure_formation_validation.py`, `probes/probe_source_repair_mapping.py`
   (binden de oude verwerking), `replay_recorded_formation.py`,
   `verify_source_container_diagnostic.py`, `verify_eenzaamheid_semantic.py`
   (gebruiken oude helpers). Houden wat historie alleen leest; de rest weg.
6. Configuratie: `METIS_PASSAGE_FORMATION_MODE` en de modelinstellingen die alleen
   proza dienen; de pagina `/settings/llm` voor zover zij alleen proza instelt.

Voorwaarde: de praktijkvergelijking en cutover van HA-4 (#1017). Historische
bewijslezers en de beslisboom blijven werken zonder provider.

### B2. De oude reviewkaart naast de nieuwe

`_render_review_room` (`src/operations_console_app.py:3378`) kiest per object: een
kennisobject krijgt de nieuwe kaart (`render_review_page`); al het andere krijgt de
oude kaart. "Al het andere" is volgens `is_knowledge_object`: koppen en structuur,
bronrecords, en op het boompad een `path`. Daarnaast gebruikt
`review_command_response_v1.review_command_error` de oude kaart bij een mislukte
KO-opslag. De nieuwe kaart importeert `_source_bound_fields_html`; andere helpers
dienen bronselectie en deterministische correctie. Eerst die callers migreren;
de onderstaande bouwstenen niet collectief verwijderen.

Nog in gebruik voor die objecten, en dus de tweede weg:

| Oude onderdeel | Plek | Wat het nog doet |
| --- | --- | --- |
| `_render_review_card` | `operations_console_app.py:3045` | Kaart met stappen a–f voor niet-kennisobjecten |
| `_render_second_review_card` | `:2289` | Tweede beoordeling in de oude vorm |
| `_source_context_card`, `_source_context_panel` | `:3267`, `:2759` | Het oude contextpaneel; zie B3 |
| `_knowledge_review_html`, `_stamp_block`, `_recommendation_semantics_block`, `_heading_chooser`, `_review_context_block`, `_knowledge_relation_review_block`, `_source_bound_fields_html`, `_broncontext_html`, `_source_discrepancy_block`, `_review_conflict_html` | `:1072`–`:2264` | Bouwstenen van de oude kaart |
| Inline script voor het oude formulier | `:687`, `:736`–`:788`, `:922`–`:967` | Tonen en verbergen van oude velden |
| `_render_review_index`, `_review_inventory`, `_review_section_groups`, `_review_lane_copy`, `_lane_total` | `:1865`–`:3045` | Het documentoverzicht en de lanes |

Besluit dat eerst nodig is: krijgen koppen, structuur, bronrecords en boompaden een
eigen lichte kaart in de nieuwe vorm, of handelt de inhoudsopgave van de nieuwe kaart
ze af? Pas daarna kan de oude kaart weg. Het documentoverzicht blijft nodig, maar
hoort dan naast de nieuwe kaart in `src/review/`, niet in `operations_console_app.py`.

De 24 goldens in `tests/characterization/golden/review_room/` leggen het oude
overzicht en de oude kaart vast; die gaan mee.

### B3. "Broncontext vastleggen"

MET-61 noemt deze pagina als vervangen. Nog aanwezig: `render_context` in
`source_selection_ui_v1` (`:361`), het formulier `POST /review/source-context`, en
`POST /review/context/accept`. De nieuwe reviewkaart linkt er zelf nog naartoe
("Broncontext vastleggen of aanpassen in Vorming", `ko_review_page_v1.py:153`), dus
die link moet eerst een nieuw doel krijgen. Menselijke correctie hoort terug te gaan naar de
oorspronkelijke annotatie. Verwijderen samen met B1; de gedeelde context- en
reviewautoriteit (`source_context_review_v1`) blijft.

### B4. Schrijfroutes voor review

Het doelbeeld is één command. Nu bestaan deze schrijf-ingangen naast elkaar:

| Route | Eigenaar | Status ten opzichte van het doelbeeld |
| --- | --- | --- |
| `POST /review` | `operations_console_app.review_post` | Eerste review; de nieuwe kaart gebruikt bij tweede review nog `/review/second-review` |
| `POST /review/second-review` | `operations_console_app` | Aparte ingang voor dezelfde transitietabel; kan een `task` op `/review` worden |
| `POST /review/relations` | `operations_console_app` | Aparte ingang; de nieuwe kaart vraagt relaties in dezelfde beoordeling |
| `POST /review/headings/batch-confirm` | `operations_console_app`, daarna vervangen door `review_workboard_v1` | Zie B9 |
| `POST /review/resolve` | `deterministic_review_repair_v1` | Herstelroute uit de oude vorming; nalopen na B1 |
| `POST /review/source-context`, `/review/context/accept` | `operations_console_app` | Zie B3 |
| `POST /review/source-group`, `/review/source-group/reset`, `/review/source-exclusions` | `operations_console_app` | Groepsafhandeling van bronpassages (#941/#946, MET-33); blijft tot B6-acceptatie, daarna tegen annotatie leggen |
| `POST /review/decision-passage`, `/review/decision-graph`, `/review/successor`, `/review/policy` | `decision_review_ui_v1` | Boomroute; blijft |
| `POST /review/participants` | `review_participation_ui_v1` | Deelname; blijft |

Alle menselijke KO-besluiten gaan al langs `apply_ko_event`
(`tests/test_ko_single_way.py`). Wat overblijft is het aantal HTTP-ingangen en
formulieren, niet een tweede beslisregel.

### B5. Twee schrijvers voor bronrollen

Open onder #942 / MET-35 (`Rewrite risk: high`): de losse bronopdracht en
`source_role_version` schrijven beide bronrollen. KO-5 heeft dit bewust niet
samengevoegd. Eén schrijver, daarna de andere weg.

### B6. Spiegelvelden in opgeslagen data (KO-6)

KO-5 haalde de beslissende rol weg; de velden staan er nog. Verwijzingen in `src`:
`second_review` 47 in 11 bestanden, `clinical_rereview_required` 9 in 4,
`publication_status` 6 in 3, `review_passes` 1, `historical_has_publication` 2.
De schema's `knowledge_object.schema.v1.0`–`v1.4` eisen `publication_status` en
`second_review` nog. Verwijderen kan alleen onder KO-6: schriftelijke goedkeuring,
back-up en herstelproef.

### B7. Twee leesmodi voor reviewkaarten

`CONSOLE_REVIEW_CARD_READS` kent `legacy` en `compact`; de keuze vertakt op vier
plekken in `workflow_badge_counts_postgres_v1` en één in `document_status_ui_v1`.
Standaard is `legacy`. Kies er één, verwijder de andere tak en de vlag, en neem de
stappen uit `docs/AZURE_RELEASE_RUNBOOK.md` (1.7 en de terugwissel) mee.

### B8. Twee opslaglayouts voor verwerkingsinvoer

Zie de [opslaginventaris en stopvoorwaarden](opslaginventaris-b8.md). Afbouw blijft geblokkeerd tot de beheerder de telling en het herstel heeft bevestigd.

`processing_storage_version` vertakt 24 keer in `workflow_documents_cutover_v1`,
`operational_document_inputs_v1`, `formation_checkpoint_v1`, `formation_recovery_v1`
en `worker_handover_v1`. De stoproute ondersteunt bewust "beide inputlayouts".
`prepare_operational_inputs` en `activate_operational_inputs` hebben geen
productie-aanroeper meer. Na migratie van alle documenten naar één layout: de andere
tak en de migratiefuncties verwijderen.

### B9. Gedrag dat achteraf over de pagina heen wordt gelegd

Deze lagen veranderen een route of de HTML van een andere module nadat die is
geregistreerd. Functioneel werkt het; het is wel een tweede plek waar hetzelfde
scherm wordt bepaald.

| Laag | Plek | Voorstel |
| --- | --- | --- |
| `review_workboard_v1` haalt `GET /review` en `POST /review/headings/batch-confirm` uit de routelijst en zet eigen versies terug die de oude aanroepen | `review_workboard_v1.py:672`–`:887` | De workboard wordt de eigenaar; de oorspronkelijke handlers uit `operations_console_app.py` verdwijnen |
| `document_status_ui_v1` vervangt `_document_card_heading` in twee modules | `document_status_ui_v1.py:65`–`:68` | Status rechtstreeks in de kaartkop laten berekenen |
| `console_navigation_simplify_v1` verwijdert met reguliere expressies links uit elke HTML-respons | hele module, 100 regels | De links niet meer renderen; middleware weg |
| `GET /publish` staat in `publish_readiness_ui_v1`, `POST /publish` in `operations_console_app`; de installer weigert alleen een dubbele GET | `publish_readiness_ui_v1.py:389`–`:397` | Het hele Publiceren-scherm bij één eigenaar |

### B10. Overerving van de productieconsoles (MET-261, #1455)

De twee FastBadge-eindklassen in `workflow_badge_counts_postgres_v1.py` noemen
hun basisklassen rechtstreeks. De acht lege Durable- en Azure-tussenklassen
voor identiteit, documenten, Review en de overige workflowopslag vervallen.
Ze hadden geen eigen methoden of initialisatie. De tests bouwen onvolledige
combinaties alleen nog als negatieve proef in `tests/incomplete_console_support.py`.
Externe Python-importeurs van de oude klassennamen zijn niet onderzocht.

**Volgorde van methodekeuze** vanaf elke FastBadge-eindklasse, zonder Python
`object`. Durable gaat van 18 naar 14 klassen en Azure van 19 naar 15.

1. `_PostgresBadgeCountsMixin`, `_PostgresRemainingWorkflowMixin`,
   `_PostgresWorkflowReviewMixin`, `_PostgresWorkflowDocumentsMixin`, `_PostgresIdentityMixin`.
2. Alleen Azure voegt `AzureAuthoritativePublicationConsole` vóór
   `DurablePublicationConsole` toe. Azure controleert de bronbytes en SHA-256
   van actieve publicaties in Blob. Beide gebruiken dezelfde canonieke publicatieopslag.
3. `DocumentStatusReadinessMixin`, `ReviewClosureConsole`, `PublicationReadinessMixin`,
   `DeterministicRepairReviewConsole`, `ClosedLoopReviewConsole`,
   `ProportionateReviewConsole`, `OperationsConsole`.

| Handeling | Eerste implementatie en vervolg in beide varianten |
| --- | --- |
| Opstart | Remaining → Review → Documents → Identity → Durable → OperationsConsole. Review stelt de opslag beschikbaar voordat Documents de combinatie controleert. De schemacontroles blijven bij hun eigen opslag. |
| Autorisatie | Identity roept voor `_require_role` de rolcontrole van OperationsConsole aan en weigert daarna ook een ingetrokken account. |
| Review en correctie | ReviewClosure controleert de opslag en werkrevisie. De herstelroute bewaakt revisies. Bij een batch bewaakt ClosedLoop de opdracht en voert Proportionate de lidcontroles uit. |
| Reviewkoppelingen | Review kiest voor `object_review_bindings` de actieve opdracht of PostgreSQL. OperationsConsole verwerkt de meegegeven koppelingen. Bij herladen ververst Documents eerst de documenten en Review daarna de koppelingen. |
| Gereedheid | PublicationReadiness behandelt `consider_publish`. Voor `technical_publication_readiness` vult ClosedLoop de technische controle van OperationsConsole aan en blokkeert tegenstrijdige beoordelingen. |
| Vraagselectie | ClosedLoop laat OperationsConsole via `super()` familie en klasse selecteren. Daarna vallen niet-goedgekeurde objecten en uitgesloten of onbeoordeelde passages af. |
| Publicatie en herstel | Durable beheert de canonieke publicatie. Documents schrijft de uitkomst via `_apply_release_state`. Review bewaakt de opslagopdracht en laat herstel na correctiefouten alleen bij een zelfstandige actieve transactie door aan OperationsConsole. |
| Verwijderen | OperationsConsole start de opdracht. Documents opent de onafhankelijke transactie, roept de controles van OperationsConsole aan en verwijdert via de documentopslag. Bij fouten ververst Review de toestand na rollback. |

**Bewijs.** Vergelijk voor elke methodenaam de definities in `__mro__` met
`4765cd01`. De volgorde van de implementaties bleef gelijk. De gedragstests in
`test_665_tier_d_refused_postgres.py`, `test_708_reprocessing_guard_postgres.py`,
`test_718_workflow_topology.py` en `test_vsa_publish_document_v1.py` vergelijken
beide configuraties op PostgreSQL met lokaal gesimuleerde Blob-opslag.

### B11. Oude adressen die alleen doorverwijzen

`install_insight_legacy_routes` (elf adressen) en `/audit/review-signals` sturen door
naar `/inzicht/…`. `/settings/quality/compare/*` bestaat daarnaast nog als volledige
tweede set POST-routes naast `/inzicht/routevergelijking/*`. Redirects weg zodra geen
link of bladwijzer ze meer gebruikt; de dubbele POST-set direct.

### B12. Contractversies van de oude proza

`docs/LEGACY_ROUTES.md` L02, L03 en L07: semantisch V1, V2 en V3 zijn alle drie nog
kiesbaar. Met B1 vervalt het kiezen; wat blijft is het lezen van historische
contracten.

## C. Bewust laten staan

- `materialise_knowledge_candidates` en de admission- en bronbindingscontroles: de ene kandidaatmaker.
- De beslisboomroute (`decision_tree_*`, `decision_graph_v1`, `decision_review_*`).
- Historische bewijs- en diagnoselezers (`formation_evidence_v1`, `forensic_trace_v1`,
  `processing_evidence_export_v1`, `attempt_diagnostics_v1`), voor zover ze lezen en niet uitvoeren.
- `prose_transition_v1` en de drie database-guards: die houden gestopte pogingen gestopt.
- `service_app.py` naast `product_api_v1.py`: inspectie tegenover de product-API;
  `PROTOCOL_V2_23` verbiedt verwijdering.
- `review_workflow_v3._apply_review_state`: de private transformer achter de KO-4-policy.
- De fysieke kolom `clinical_rereview_required` en de serializers, tot KO-6.
- Operatorgereedschap voor migratie, herstel en accountbeëindiging.

## Volgorde

De uitvoeringsvolgorde staat in het [verwijderplan](verwijderplan-na-annotatie-en-reviewkaart.md).
Eerst vier A1-functies (#1047/MET-69); overige A-kandidaten vragen afzonderlijke
contractcontrole. Reviewmigratie omvat ook foutweergave en gedeelde helpers.
**B3 volgt samen met B1/B12 pas na de HA-4-praktijkcutover.** B5 blijft bij #942;
B6 bij KO-6. B10 is uitgevoerd in MET-261. Werk het bestaande register
per uitgevoerde stap bij, niet pas aan het einde.

## Besluiten die nodig zijn

- B2: hoe worden koppen, structuur, bronrecords en boompaden beoordeeld als de oude kaart weg is?
- B7: wordt `compact` de enige leesmodus?
- A3: welke losse modules zijn operatorgereedschap en welke restant?
- B4: blijft groepsafhandeling van bronpassages bestaan naast annotatie?

## Niet onderzocht

- Tests: welke van de 572 testbestanden alleen een oude route bewaken, is niet per
  bestand vastgesteld.
- JavaScript, CSS en de databasemigraties in `db/` zijn niet op dode delen nagelopen.
- Productiedata: of er nog documenten in de oude layout, met een lopende AI-poging of
  met `legacy_revise` bestaan, vraagt een telling door de operator.
- GitHub-issues zijn niet één voor één gelezen; de Linear-werkpakketten en de
  contracten in de repo zijn de bron geweest.
