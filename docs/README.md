# Wegwijzer voor Metis

[PROTOCOL.md](../PROTOCOL.md) is de enige actuele norm. Bij tegenstrijdigheden geldt de volgorde **PROTOCOL.md → acceptatietests → code**. [Governance](GOVERNANCE.md) licht toe hoe Metis de productregels toepast.

## Gebruiken en koppelen

| Ik wil… | Begin bij |
| --- | --- |
| Inloggen of toegang regelen | [Microsoft-aanmelding](ENTRA_SIGN_IN.md) |
| Documenten raadplegen via ChatGPT | [Metis via MCP](METIS_CHATGPT_MCP.md) |
| Gepubliceerde kennis opvragen | [Product API](product-api/CONSUMER_GUIDE_V1.md) en de [Python-client voor zoeken](../examples/product_api_client.py) |
| Nagaan of een eerdere verwijzing nog geldig is | [Voorbeeld voor lokale verwerking van de controleresultaten](../examples/publication_reference_consumer.py) |

## Ontwikkelen en beheren

| Taak | Technische instructies |
| --- | --- |
| Een wijziging voorbereiden | [Werk in Linear](agents/issue-tracker.md), [bijdragen](../CONTRIBUTING.md) en [ontwikkelproces](DEVELOPMENT_WORKFLOW.md) |
| De omgeving opzetten en testen | [Installatie, PostgreSQL en Docker](STACK_SETUP_BASELINE.md) en [repositoryafspraken](REPOSITORY_CONVENTIONS.md) |
| Lokale zoekresultaten en zoekdrempels onderzoeken | [Inspectieservice en verschil met de Product API](change-contracts/1473-lokale-inspectie.md) |
| Beveiliging controleren | [Beveiligingsbeleid](../SECURITY.md) en [lokale beveiligingsproeven](SECURITY_SANDBOX.md) |
| Een release voorbereiden | [Testen en vrijgeven](TEST_AND_RELEASE_RUNBOOK.md) en [Azure-releases](AZURE_RELEASE_RUNBOOK.md) |

## Architectuurvoorstel

De [doelarchitectuur](architecture/doelarchitectuur.md) is een voorstel voor evaluatie na stabilisatie. De beslissing over herbouw staat nog open.

## Wijzigingen en historisch bewijs

- Het [wijzigingsoverzicht](../CHANGELOG.md) beschrijft eerdere wijzigingen. Controleer de code, tests en CI op `main` voor de actuele implementatie.
- De [auditindex](audit/README.md) koppelt bevindingen A01–A27 aan hun GitHub-issues. De [protocolvergelijking](audit/protocol-code-alignment-2026-11-01.md) beschrijft de situatie op de onderzoeksdatum.
- Het [historisch archief](history/README.md) bevat eerdere rapporten en momentopnamen. De [oude protocolketen](history/protocol-v2/PROTOCOL_ROOT_FINAL_2026-09-10.md) en de bestanden `PROTOCOL_V2_*` dienen als historisch bewijs.

## Waarom sommige bestanden in de hoofdmap blijven

GitHub kan de [instructies voor bijdragen](../CONTRIBUTING.md) en het [beveiligingsbeleid](../SECURITY.md) rechtstreeks tonen. De [tests voor de documenthiërarchie](../tests/test_governance_document_hierarchy.py) bewaken hun locatie en die van [het wijzigingsoverzicht](../CHANGELOG.md). De voorbeeldclients blijven onder [examples/](../examples/) zodat bestaande opdrachten en de [import in de referentietests](../tests/test_publication_references_v1.py) blijven werken.
