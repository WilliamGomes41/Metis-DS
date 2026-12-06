# Verificatielijst: Publiceren per kennisobject (#1293)

Issue: [#1293](https://github.com/WilliamGomes41/Metis-DS/issues/1293) · Linear MET-199 · contractbron [#991](https://github.com/WilliamGomes41/Metis-DS/issues/991). Werkwijze: de skill [`verify-this`](../../.agents/skills/verify-this/SKILL.md). Hoort bij het change contract [`1293-publiceren-per-kennisobject.md`](1293-publiceren-per-kennisobject.md). De stand per claim staat in §E. **Class A · Rewrite risk: high.**

Elke claim is toetsbaar geformuleerd: conditie → maatstaf → drempel. De baseline draait op main `ef579dd52d` (of op de laatste commit van de vorige slice). De treatment draait op de branch van de slice. Baseline en treatment gebruiken hetzelfde commando, dezelfde fixture en dezelfde omgeving. Per claim geldt precies één uitkomst: `VERIFIED`, `NOT VERIFIED` of `INCONCLUSIVE`. Een ontbrekende of mislukte claim is geen PASS (AGENTS.md, "Done means evidence"). PostgreSQL-skips tellen niet als bewijs.

Artefacten: `output/verify-this/1293/<claim>/{claim.md,baseline/,treatment/,diff/,verdict.md}`. CI uploadt ze als artifact `publiceren-per-ko-verify`. Gebruik alleen synthetische fixtures, zoals de Smetten-fixture in `tests/fixtures/`. Bewaar geen bronbinaries, accountgegevens of geheimen.

## 0. Vastgelegde baseline (main `ef579dd52d`, 5 december 2026)

Deze feiten zijn op de baseline vastgesteld. Een treatment-claim die "verandert" zegt, verandert ten opzichte van deze waarden.

| Feit | Bewijs op baseline |
| --- | --- |
| B1 · Publiceren werkt op documentniveau | `POST /publish` (`src/operations_console_app.py`) neemt alleen `snapshot_id` en `publish_confirmed` aan en roept `state.publish(actor_id, snapshot_id)` aan. Er is geen KO-ID, versie of hash in het verzoek. |
| B2 · Intrekken werkt op documentniveau | `POST /publish/withdraw` (`src/publication/publish_readiness_ui_v1.py`) en `withdraw_logical_document` / `withdraw_document` trekken de release van het logische document in. |
| B3 · Opvolging vervangt het hele document | `tests/test_successor_release_cutover_v1.py::test_successor_release_with_changed_object_set_replaces_entire_logical_document` |
| B4 · Documentdiagnose is een zelfstandige pagina | `GET /inzicht/document` in `src/settings/insight_v1.py`. |
| B5 · Callerinventaris | `python scripts/publication_entry_inventory.py --ref ef579dd52d` geeft in `src/`: `diagnosis_html` 20, `diagnosis_label` 7, `evidence_routes` 18, `document_publish` 2 en `document_withdraw` 3. |

## A. Vaste repositorycontroles (elke slice, elke PR)

| # | Controle | Commando | Drempel |
| --- | --- | --- | --- |
| R1 | Wijzigingscontract | `python scripts/validate_change_contract.py` (in CI: PR-body met `Refs #1293`) | exit 0, Class A en alle high-risk- en levenscyclusvelden |
| R2 | Repository-preflight | `python scripts/repository_preflight.py` | exit 0 |
| R3 | Releasecontrole | `python scripts/release_control_preflight.py --base origin/main` | geen `required` categorie zonder marker of bewijs |
| R4 | Compileren | `python -m compileall -q src tests` | exit 0 |
| R5 | Architectuurgrenzen | `python scripts/check_architecture_boundaries.py` | exit 0, geen nieuwe publicatieautoriteit buiten `src/publication/` en de kernel |
| R6 | Architectuurinvarianten | `python -m pytest -q tests/test_architecture_invariants.py` | 0 failed, 0 skipped |
| R7 | PostgreSQL | `bash scripts/test_postgres.sh` | beschikbaar; daarna 0 skips in de PostgreSQL-tests van deze lijst |
| R8 | Volledige suite | `python -m pytest -q` | 0 failed |
| R9 | Product API | `python scripts/product_api_contract.py --check --base-ref origin/main` | geen brekende wijziging zonder vastgelegd #991-besluit |
| R10 | Callerinventaris | `scripts/publication_entry_inventory.py`, baseline en treatment (§D) | diff geüpload; `--retired` alleen na de slice die de ingang opheft |
| R11 | UI-bewijs | Gerenderde browserproef van Publiceren, Review en Documenten op desktop (1280) en mobiel (390) (Impeccable, AGENTS.md) | screenshots en trace aanwezig, 0 skipped |

## B. Claims (verify-this)

Kolom **AC** verwijst naar het acceptatiebewijs in #1293 (1–7). Kolom **Slice** verwijst naar de implementatieslices 0–7. Testpaden met `(nieuw)` bestaan nog niet; de genoemde bestaande test is het model.

| # | Slice | AC | Claim (conditie → maatstaf → drempel) | Kleinste oppervlak | Baseline verwacht | Treatment verwacht |
| --- | --- | --- | --- | --- | --- | --- |
| V01 | 0 | – | Het change contract `1293-publiceren-per-kennisobject.md` bevat de besluiten uit #991 over kanaal en bevoegdheid, pakket en envelop, opvolging en intrekking, en bestaande releases. Per besluit is er een verifieerbaar voorbeeld voor één KO, een selectie KO's, een actieve voorganger en een gedeelde afhankelijkheid. Drempel: `validate_change_contract` exit 0 en 4 van de 4 voorbeelden aanwezig. | `tests/test_1293_publiceren_per_kennisobject_doc.py` | contract ontbreekt | exit 0, 4/4 |
| V02 | 3 | 1 | Na de definitieve goedkeuring van een KO zonder vereiste tweede review staat het KO na herladen niet meer in de actieve Review-lijsten en wel in Publiceren. Maatstaf: aanwezigheid van object-ID en versie in beide HTML-antwoorden. Drempel: Review 0, Publiceren 1. | `tests/test_publiceren_ko_overview_postgres.py::test_final_approval_moves_object_to_publiceren` (nieuw), naar het model van `test_ko_publication_readiness_postgres.py` | Review 1 (overlappend overzicht), Publiceren documentregel zonder KO-versie | Review 0, Publiceren 1 |
| V03 | 3 | 1 | Bij een vereiste tweede beoordeling blijft het KO na de eerste goedkeuring in Review en verschijnt het niet in Publiceren. Na de tweede, onafhankelijke goedkeuring geldt V02. Drempel: vóór de tweede beoordeling Publiceren 0, erna 1. | `...::test_second_review_holds_object_until_independent_decision` (nieuw) | n.v.t. | 0 → 1 |
| V04 | 4 | 2 | Een volledig verantwoord KO wordt vrijgegeven terwijl een onafhankelijk KO in hetzelfde document openstaat. Maatstaf: actieve uitleverset in het register. Drempel: precies het vrijgegeven KO-versie-ID actief, het open KO niet. | `tests/test_publish_knowledge_object_postgres.py::test_publish_exact_ko_in_open_workflow_and_replay_through_restart` | document geblokkeerd, 0 actief | 1 actief, peer 0 |
| V05 | 4 | 2 | Ontbrekende verplichte context, een oude reviewbinding en een relevante integriteitsblokkade verhinderen elk de vrijgave. Drempel: 3 van de 3 geweigerd met een concrete reden en eigenaar, en de actieve set is ongewijzigd. | `tests/test_publish_knowledge_object_postgres.py::test_missing_source_package_failed_integrity_and_stale_review_refuse_release` en `tests/test_publish_knowledge_object_postgres.py::test_reviewed_relation_requires_exact_active_target` | n.v.t. | 3/3 geweigerd, delta actieve set 0 |
| V06 | 4 | 2 | Een onbevoegd verzoek (geen publisher-rol) of een verzoek met een andere versie of hash dan de goedgekeurde activeert niets. Drempel: 2 van de 2 geweigerd, 0 registerwijzigingen. | `tests/test_publish_knowledge_object_postgres.py::test_publish_exact_ko_in_open_workflow_and_replay_through_restart` | n.v.t. | 2/2, 0 wijzigingen |
| V07 | 4 | 2, 4 | Een herhaald vrijgaveverzoek voor dezelfde KO-versie levert dezelfde duurzame uitkomst. Maatstaf: aantal vrijgaverecords en auditregels. Drempel: delta 0 bij herhaling, zelfde release-ID terug. | `tests/test_publish_knowledge_object_postgres.py::test_publish_exact_ko_in_open_workflow_and_replay_through_restart` | n.v.t. | delta 0 |
| V08 | 4 | 2 | Vrijgave start geen nieuwe Bouw. Maatstaf: aantal bouwopdrachten vóór en na vrijgave. Drempel: delta 0. | `tests/test_publish_knowledge_object_postgres.py::test_publish_exact_ko_in_open_workflow_and_replay_through_restart` | n.v.t. | delta 0 |
| V09 | 2 | 3 | Smetten-regressie: een los bronrecord `Sterk – voor`, met gevalideerd sterktebewijs bij de actuele goedgekeurde aanbeveling, wordt in de bronafhandeling afgesloten. Drempel: het bronrecord is gesloten en blokkeert niet. | `tests/test_human_annotation_smetten_regression.py::test_loose_strength_label_closes_with_current_recommendation` (nieuw), op `tests/fixtures/smetten-documenttoets.html` | bronrecord open, blokkeert | gesloten, 0 blokkades |
| V10 | 2 | 3 | Ontbrekend sterktebewijs, een verkeerd bronbereik en een oude objectversie blijven elk zichtbaar als open of herstelbaar werk, met de exacte reden en een link naar de juiste werkplek. Dat geldt op een nieuwe werkrevisie én op een bestaande werkrevisie met bewaarde bronbinding. Drempel: 3 × 2 = 6 van de 6 open met reden en bestemming. | `...::test_unproven_strength_label_stays_open` (parametrisch, nieuw) | n.v.t. | 6/6 |
| V11 | 5 | 4 | Vervangen werkt op de verwachte actieve KO-versie: de opvolger wordt actief en alleen de voorganger wordt beëindigd. Andere KO's van hetzelfde document blijven actief. Drempel: 1 nieuw actief, 1 beëindigd, delta overige 0. | `tests/test_replace_withdraw_knowledge_object_postgres.py::test_successor_replaces_only_expected_version` (nieuw), tegenhanger van baseline B3 | hele document vervangen | alleen de verwachte versie |
| V12 | 5 | 4 | Intrekken met reden en verwachte actieve versie beëindigt de uitlevering van dat KO. Afhankelijke KO's volgen de #991-regel. De historische vrijgave en het intrekkingsbewijs blijven raadpleegbaar. Drempel: KO niet actief, afhankelijken volgens contract, historie leesbaar. | `...::test_withdraw_applies_dependency_rule_and_keeps_history` (nieuw) | document ingetrokken (B2) | alleen het KO en de afhankelijken volgens #991 |
| V13 | 5 | 4 | Twee publishers vervangen of trekken hetzelfde KO gelijktijdig in. Precies één slaagt, de ander krijgt een conflict op de verwachte versie. Een verouderd verzoek raakt de opvolger niet. Drempel: 1 succes, 1 conflict, opvolger ongewijzigd. | uitbreiding van `tests/test_workflow_postgres_concurrency.py` (nieuw scenario) | n.v.t. | 1/1 |
| V14 | 5 | 4 | Een fout vóór de commit laat de actieve set intact. Na een fout na de commit en een herstart herstelt de kernel de afgeleide toestand uit het register, en een ingetrokken of vervangen versie wordt niet opnieuw actief. Drempel: actieve set gelijk aan de verwachte set in 3 van de 3 foutmomenten (vóór commit, na commit, herstart). | naar het model van `test_console_withdrawal_v1.py::test_committed_withdrawal_reports_pending_projection_and_retry_repairs_it` en `test_successor_release_cutover_v1.py::test_replay_of_superseded_release_cannot_reactivate_removed_object_ids` | n.v.t. | 3/3 |
| V15 | 5 | 4 | De uitlevering (Product API en het afgeleide Athena-pakket) volgt het register na vervangen en intrekken. Voor ongewijzigde KO's is het antwoord byte-gelijk. Drempel: ingetrokken KO 0 keer uitgeleverd, ongewijzigde KO's hash gelijk. | `tests/test_product_api_contract_guard_v1.py` plus `tests/test_publication_registry_serving_authority_v1.py` (uitgebreid) | antwoord A | ingetrokken weg, rest A |
| V16 | 6 | 7 | Een bundel van een selectie vrijgaveklare KO-versies uit één documentversie wordt atomair actief. Het bewijs noemt exact de geselecteerde ID's, versies en hashes. Drempel: actieve set = selectie, bewijs = selectie, 1 registertransactie. | `tests/test_publish_document_bundle_postgres.py::test_bundle_activates_exact_selection_atomically` (nieuw) | n.v.t. (bundel bestaat niet) | gelijk, 1 transactie |
| V17 | 6 | 7 | Als één KO tussen voorvertoning en bevestiging wijzigt, geblokkeerd raakt of zijn verplichte context verliest, wordt de hele bundel geweigerd. Publiceren wijst dat KO aan. Drempel: 0 leden actief, reden noemt het KO-ID, in 3 van de 3 varianten. | `...::test_changed_member_refuses_whole_bundle` (parametrisch, nieuw) | n.v.t. | 3/3, 0 actief |
| V18 | 6 | 7 | Een herhaalde bundelbevestiging maakt geen extra vrijgave. Drempel: delta vrijgaverecords 0, zelfde bewijs-ID. | `...::test_repeated_bundle_confirmation_is_idempotent` (nieuw) | n.v.t. | delta 0 |
| V19 | 6 | 7 | Een bundel van één KO en een enkelvoudige vrijgave van hetzelfde KO lopen door dezelfde kernelvalidatie. Maatstaf: identieke weigeringscodes voor dezelfde invoer. De console rekent publiceerbaarheid niet zelf uit. Drempel: codes gelijk; statische scan vindt 0 readiness-berekeningen in de console-UI-module. | `...::test_single_and_bundle_share_kernel_validation` (nieuw) plus `tests/test_t12_publication_readiness_authority.py` (uitgebreid) | n.v.t. | gelijk, 0 |
| V20 | 6 | 7 | Na een bundelvrijgave raakt het vervangen of intrekken van één lid de overige leden alleen volgens de afhankelijkheidsregels van #991. Drempel: delta overige leden 0, tenzij de regel ze aanwijst. | `...::test_member_replace_or_withdraw_respects_dependency_rules` (nieuw) | n.v.t. | volgens #991 |
| V21 | 1 | 5 | Alle bewijsdownloads (verwerkingsspoor, blokkaderapport, passage-export JSON/CSV, diagnostiek, detaildiagnostiek, CSV-verwerkingsbewijs en publicatiebewijs) blijven bereikbaar voor dezelfde rollen, met hetzelfde formaat en dezelfde selectie van documentversie of poging. Maatstaf: statuscode, content-type en hash per download en per rol. Drempel: per download en rol gelijk aan de baseline; onbevoegd blijft 403. | `tests/test_evidence_downloads_relocation_v1.py` (nieuw), naar het model van `test_processing_diagnostics_export_v1.py` en `test_publication_evidence_v1.py` | matrix M | matrix M |
| V22 | 1, 7 | 5 | Elke bestaande link naar de Documentdiagnose landt op bruikbaar bewijs of een gerichte vervolgactie, inclusief de teruglinks van weergavecontrole en blokkaderapport. `GET /inzicht/document?document=…&attempt=…` geeft de afgesproken doorverwijzing met behoud van document en poging. Drempel: alle callers uit de baseline-inventaris (B5) zijn omgezet; de oude route geeft 30x naar de nieuwe bestemming of de afgesproken fout. | inventaris (§D) plus `tests/test_insight_diagnostics_navigation_v1.py` (omgezet) | 200 HTML-pagina, 20 callers | redirect, `diagnosis_html` 0 in `src/` (op de route-registratie na, als compatibiliteit is besloten) |
| V23 | 7 | – | De oude documentcommando's `POST /publish` en `POST /publish/withdraw` hebben geen neveneffect meer zonder exacte KO-versies. Een verouderd mutatieverzoek publiceert of trekt nooit een grotere selectie of een andere actieve versie in. Maatstaf: registerwijzigingen na een oud formulierverzoek. Drempel: 0, of de bewust behouden compatibiliteitsingang roept de kernelroute aan met exacte versies. | negatieve routeproef `tests/test_retired_document_publication_routes.py` (nieuw) | document gepubliceerd (B1) | 0 wijzigingen |
| V24 | 7 | – | Verouderde schermen, handlers en helpers zijn verwijderd zodra hun callers om zijn. Maatstaf: `publication_entry_inventory.py --retired …` voor de opgeheven ingangen. Elke behouden compatibiliteitsingang heeft een eigenaar, een verwijdervoorwaarde en een test in het change contract. Drempel: exit 0. | inventaris (§D) | exit 1 | exit 0 |
| V25 | 3–7 | 6 | Ketentest in de productiecompositie met testdata: Vorming → Documentcontrole (menselijke route) → Bouw (onderbroken en hervat) → Review → Publiceren → uitlevering. Een gewijzigde bronselectie vóór activatie weigert de oude bouwinvoer. Review → gerichte broncorrectie → bouw/herstel → Review: de gewijzigde versie verschijnt pas na de nieuwe beoordeling in Publiceren, een ongewijzigde peer behoudt zijn besluit, en de actieve uitleverset verandert pas bij een bevoegd publicatiebesluit. | `tests/test_publiceren_chain_postgres.py` (nieuw), naar het model van `test_human_annotation_review_postgres.py` en `test_worker_handover_v1.py` | keten eindigt op documentpublicatie | alle 6 controles groen |
| V26 | 3–6 | 5 | Gerenderde console op desktop (1280) en mobiel (390): Publiceren toont goedgekeurde KO's per documentversie met gereedheid, reden en eigenaar van de vervolgactie, actieve versie en historie. Review toont alleen open werk. De bundelvoorvertoning toont open en geblokkeerde KO's. Drempel: 0 console-errors, geen horizontale overloop, screenshots per breedte. | `tests/test_publiceren_browser.py` (nieuw), naar het model van `tests/test_ko3_readiness_browser.py` | documentkaart | KO-overzicht |
| V27 | 0–7 | 4 | Auditbewijs bij vrijgave, vervanging, intrekking en bundel bevat actor, tijdstip, reden of bevestiging, kanaal, bron, exacte KO-versie en hash, relevante context, vorige en nieuwe vrijgave en de duurzame uitkomst. Drempel: 11 van de 11 velden aanwezig in elk van de 4 overgangen. | `tests/test_publication_evidence_v1.py` (uitgebreid) | documentniveau | 4 × 11 |

## C. Uitvoer per claim (verify-this-format)

```text
VERIFIED | NOT VERIFIED | INCONCLUSIVE
Claim: <V-nummer en falsifieerbare claim>

Evidence:
<maatstaf>: baseline=<...>, treatment=<...>, delta=<...>, threshold=<...>

Reasoning:
<één alinea met het bewijs en eventuele confounds>
```

`INCONCLUSIVE` geldt bij een ontbrekende baseline, een overgeslagen PostgreSQL- of browsertest, of een omgevingsverschil tussen baseline en treatment. Dat blokkeert de merge net als `NOT VERIFIED`. Claims met "n.v.t." als baseline zijn nieuw gedrag: daar is de baseline het bewijs dat de test op main faalt of niet bestaat. De treatment moet de test uitvoeren, niet overslaan.

## D. CI-inrichting

De stappen sluiten aan op de bestaande jobs in `.github/workflows/ci.yml`. Iedere slice voegt alleen de stappen toe voor de tests die zij oplevert. Een stap die naar een nog niet bestaande test verwijst, breekt CI.

1. **Altijd (vanaf deze PR), job `suite`.** `tests/test_1293_publiceren_per_kennisobject_doc.py` draait mee in de volledige suite. De test bewaakt dat deze lijst, de baseline en `scripts/publication_entry_inventory.py` dezelfde ingangen noemen. Vanaf slice 0 controleert hij ook het change contract (V01).
2. **Callerinventaris, job `preflight` (actief vanaf deze PR).** Deze job haalt `origin/main` al op en draait:

   ```sh
   python scripts/publication_entry_inventory.py --ref origin/main --output output/1293-inventory-baseline.json
   python scripts/publication_entry_inventory.py --kept evidence_routes --output output/1293-inventory-treatment.json
   python scripts/publication_entry_inventory.py --compare output/1293-inventory-baseline.json output/1293-inventory-treatment.json --output output/1293-inventory-diff.json
   ```

   Na slice 1 draait de tweede regel met `--retired diagnosis_label --limit diagnosis_html=1`: het label is weg en alleen de route-registratie van de oude HTML-ingang blijft, als redirect. Slice 7 zet `--retired` voor `diagnosis_html` (als de redirect vervalt), `document_publish` en `document_withdraw`. Upload `output/1293-inventory-*.json` als artifact `publiceren-per-ko-inventory` met `if-no-files-found: error`.
3. **PostgreSQL-claims, job `test`.** Actief voor slices 1–3 sinds deze stap (artifact `publiceren-per-ko-native-3.13`). Volg het bestaande patroon van A10 en A08: haal de uitgevoerde tests uit de suitevoering en eis dat ze echt draaiden.

   ```sh
   python scripts/export_test_evidence.py --source output/d6a-after.xml --output output/1293-native.xml \
     tests/test_human_annotation_smetten_regression.py tests/test_human_annotation_review_postgres.py \
     tests/test_ko_publication_readiness_postgres.py tests/test_t10_strength_label_accountability.py \
     tests/test_document_diagnosis_redesign_v1.py tests/test_insight_diagnostics_navigation_v1.py \
     tests/test_vsa_publish_readiness_ui_v1.py tests/test_processing_diagnostics_export_v1.py
   ```

   Gevolgd door een assert, zoals bij A10: testcases aanwezig, geen `skipped`, geen `failure` of `error`, en de kerntests van V02, V03, V09, V10 en V22 aanwezig. `tests/test_annotation_strength_label_pdf.py` staat er bewust niet in: twee tests daarin vragen de originele Smetten-PDF, die niet in de repository staat. Slices 4–7 voegen hun eigen testbestanden toe zodra die bestaan.
4. **Browserclaims (V26, R11), job `browser`.** Voeg `tests/test_publiceren_browser.py` toe aan de bestaande pytest-regel. De bestaande assert (geen `skipped`) en de upload `review-browser-desktop-mobile` gelden dan ook voor deze proef.
5. **Verdicts.** Schrijf per claim `output/verify-this/1293/<claim>/verdict.md` en upload `output/verify-this/1293/**` als `publiceren-per-ko-verify` met `if-no-files-found: error`. Neem in de PR-body een tabel op met per claim de verdict en de geteste commit.
6. **Mergepoort.** Ongewijzigd: de vereiste CI-checks, het controlerapport van Forge en de letterlijke GO van William. De gezamenlijke release van #1293 vereist dat V01–V27 `VERIFIED` zijn op één commit.

## E. Stand per claim

Gemeten op 6 december 2026. Baseline: code van main `ef579dd52d` met de tests van `9a7057e`. Treatment: main `9a7057e`. Zelfde lokale PostgreSQL-server en hetzelfde commando. Per claim staat de uitkomst in `output/verify-this/1293/<claim>/verdict.md` en de junit-uitvoer in `baseline/` en `treatment/`. `open` betekent: de slice is nog niet gebouwd.

| Claim | Uitkomst | Bewijs |
| --- | --- | --- |
| V01 | VERIFIED | Contract valideert (exit 0) en bevat 4/4 voorbeelden; `tests/test_1293_publiceren_per_kennisobject_doc.py` |
| V02 | VERIFIED | `tests/test_human_annotation_smetten_regression.py::test_smetten_exception_survives_human_annotation_build_and_review`: baseline FAILED, treatment PASSED (Review 0, Publiceren 1, ook na herstart) |
| V03 | VERIFIED | `tests/test_human_annotation_review_postgres.py::test_correction_preserves_required_independent_ingest_reviewers`: 2/2 varianten, baseline FAILED, treatment PASSED |
| V04 | open | slice 4 |
| V05 | open | slice 4 |
| V06 | open | slice 4 |
| V07 | open | slice 4 |
| V08 | open | slice 4 |
| V09 | VERIFIED | `tests/test_t10_strength_label_accountability.py`: 5/5 sluitende varianten, baseline FAILED, treatment PASSED. De tests met de originele Smetten-PDF slaan over en tellen niet mee |
| V10 | INCONCLUSIVE | `tests/test_t10_strength_label_accountability.py::test_unproven_label_remains_open_in_both_projections`: 13/13 defecten blijven open, aan beide kanten. Reden per defect en de variant met een bestaande werkrevisie zijn niet afzonderlijk gemeten |
| V11 | open | slice 5 |
| V12 | open | slice 5 |
| V13 | open | slice 5 |
| V14 | open | slice 5 |
| V15 | open | slice 5 |
| V16 | open | slice 6 |
| V17 | open | slice 6 |
| V18 | open | slice 6 |
| V19 | open | slice 6 |
| V20 | open | slice 6 |
| V21 | INCONCLUSIVE | Rechten- en formaattests van alle downloads: baseline 78 + 2 FAILED (alleen verplaatste pagina en import), treatment 80 PASSED. De hash-matrix per download en rol is niet gemeten |
| V22 | VERIFIED | Inventaris `diagnosis_html` 20 → 1 (route-registratie met redirect), `diagnosis_label` 7 → 0; `tests/test_document_diagnosis_redesign_v1.py` redirect- en bookmarktests: baseline FAILED, treatment PASSED |
| V23 | open | slice 7 |
| V24 | open | slice 7 |
| V25 | open | slices 3–7, ketentest |
| V26 | open | slices 3–6, browserproef Publiceren |
| V27 | open | auditbewijs bij de vrijgaveslices |

Om V10 en V21 op `VERIFIED` te krijgen: meet de reden en bestemming per defect op een nieuwe én een bestaande werkrevisie (V10), en leg per download en rol statuscode, content-type en hash vast op baseline en treatment (V21).

