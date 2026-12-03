# Review en Publicatie op lokale PostgreSQL

Eén productiemeting op 1.1.645 registreerde 5,69 seconden voor een Review-document en in totaal 15.995.933 bytes gedecodeerde PostgreSQL-JSON. Van die gegevens hoorden 9.396.461 bytes bij de bron. Het enige aangeleverde bezoek aan Publicatie opende het overzicht in 0,42 seconde. De telemetrie identificeert daar geen geselecteerd document of publicatieopdracht.

## Review

Een lokaal document bevatte twintig uitspraken en negentig extra historische objectrevisies. De proef opende steeds hetzelfde document via de normale HTTP-route. Iedere combinatie kreeg één opwarmverzoek. In de gepaarde reeks wisselde de volgorde van de bestaande en de nieuwe leesbewerking per herhaling. Deze vergelijking herstelt de twee oorspronkelijke leesbewerkingen binnen hetzelfde proces. Twee aanvullende reeksen voerden de route op de afzonderlijke checkouts uit.

| Handeling | Servermediaan vóór en na, 12 paren | DB-JSON per opening vóór en na | Servermediaan in afzonderlijke runs, 6 per versie |
| --- | --- | --- | --- |
| Eerste inhoudelijke beoordeling | 369 → 180 ms | 901.577 → 232.648 bytes | 127 → 133 ms |
| Tweede beoordeling | 417 → 227 ms | 901.577 → 232.648 bytes | 110 → 121 ms |
| Volledige broninventaris | 297 → 235 ms | 901.577 → 901.577 bytes | 115 → 252 ms |

Beide reeksen bevestigen dat de eerste en tweede beoordeling minder historie ophalen. De inventaris vraagt het volledige bronbewijs. Het opnieuw opbouwen van gedeelde blokverwijzingen kostte in de gepaarde inventarisproef 11,6 en 3,3 ms mediaan. De tijd van het hele verzoek varieerde tussen runs. Een vaste productiewinst kan hieruit niet worden berekend. [Alle verzoeken en spreiding](review-publicatie.csv)

## Publicatie

De publisher opende het overzicht en daarna hetzelfde geselecteerde document bij één en 27 ontvangen documenten. De gerapporteerde serverduur loopt vanaf de middleware tot de volledige HTTP-respons. Iedere combinatie heeft zeven metingen na de opwarming.

| Handeling | Servermediaan bij 1 document | Servermediaan bij 27 documenten |
| --- | --- | --- |
| Publicatieoverzicht | 40 ms | 136 ms |
| Document met gereedheidscontrole | 202 ms | 260 ms |

Bij één document kostte de gereedheidscontrole 153 ms mediaan, bij 27 documenten 134 ms. De actieve publicatie, intrekking en hun bestaande transactievoorwaarden zijn afzonderlijk herkenbaar in de meetgegevens. Er is geen productiemeting van de duur van die twee opdrachten. [Alle verzoeken en spreiding](review-publicatie.csv)
