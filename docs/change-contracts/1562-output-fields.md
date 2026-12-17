# MET-317 · Uitvoer van auditdetails en telemetrie

Bij uitlezen gelden dezelfde veldlijsten voor historische en nieuwe records. Er is geen
herschrijving van JSONL, metadata, reviewlog of exportopslag. Een nieuwe sleutel wordt
pas zichtbaar na expliciete opname in het uitvoercontract en een positieve proef.
Een object in een scalair veld levert null op. Inhoud van toegestane tekstvelden
blijft onder de bestaande redactie vallen. Dit bewijst geen anonimiteit van vrije tekst.

| Uitvoer | Herkomst en grens |
|---|---|
| Telemetrie-export, samenvatting en verzoekdetail | `telemetry/export_fields.py` past de redactie van de hub toe vóór projectie. Onbekende events krijgen de naam unknown met uitsluitend de gemeenschappelijke tijd-, runtime- en correlatievelden. De hub pseudonimiseert snapshot_id naar doc_ref. |
| Verzoeken en fouten | `request_diagnostics_v1` levert fasen en tellers, `console_performance_v1` de databasecijfers. Foutketens en logregels volgen `telemetry/errors` en `logging_bridge`. |
| Domeinevents | De velden per registratie volgen `processing_trace_v1`, `human_annotation_application_proposal_v1`, `publication_evidence_v1` en `publish_refusal_audit_v1`, inclusief aantallen weggelaten onderdelen. |
| Document, passages en vergelijking | `settings/metis_mcp_fields_v1.py` begrenst kaart, inhoud, structuur, bronfragmenten, relaties en metadata vóór vergelijking. De actuele reviewregels in governance blijven naast oudere metadata beschikbaar volgens `review_policy_rules_v1`. Bevestigde relaties behouden de doelversie volgens `knowledge_relation_review_v1.legacy_confirmed_mirror`. |
| Aanbevelingen | De acht velden uit D3.1 in `recommendation_semantics_v1` blijven expliciet toegestaan voor voorstellen en bevestigingen. Voorstellen zonder aangegeven sterkte blijven te onderscheiden van voorstellen met een onbekend bronlabel. Inhoud, volgorde en herkomst volgen het kennisschema v1.4. De statustelling gebruikt de gedeelde verzamelingen uit `knowledge_object_state_v1`. |
| Reviewgeschiedenis en verwijderde documenten | De reviewlog levert de buitenste eventvelden. Onder details blijven onder meer snapshotbinding, beslissing, reden, bronverwijzing en hashes beschikbaar. Opslagcontrole geeft alleen status en omvang terug. |
| Publicatiestatus | `decision_graph_v1` levert knopen, relaties en gekoppelde bewijs-ID's. Alleen die ID's selecteren bewijs. Onbekende beoordelingsstatussen vallen onder unknown. Registratieregels volgen `active_registry_summary`. |
| Verwerkingsbewijs | `processing_evidence_export_v1.SCHEMAS` bepaalt de tabelkolommen naast snapshot en revisie. De bronlocators van lineage en source_views hebben een eigen geneste veldlijst. De overige samengestelde bewijswaarden zoals validation_findings.admission en context_evidence.source_bound_context behouden hun bestaande producentcontract. Er is geen algemene geneste veldcontrole voor die afzonderlijke bewijsformaten. |

De toegangscontrole en MCP-redactie blijven gelden. De HTTP-proeven in
`test_metis_mcp_v1.py` en `test_telemetry_v1.py` controleren toegestane waarden en
synthetische extra velden, inclusief eerdere JSONL en de tekstweergave van MCP.
