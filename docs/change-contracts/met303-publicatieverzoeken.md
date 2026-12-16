# MET-303 · Gelijktijdige publicatielezers

Diagnose op `e8c02b0ed83acea4338d8e46752dc5091d9a03e4` voor #1541.
Class C voor bewijs en tests. Rewrite risk: none. De productiecode is ongewijzigd.

## Wat de proef onderscheidt

A leest de actieve release r1 en de bijbehorende bron vóór de databasecommit.
B begint **na** de commit en leest aantoonbaar de nieuwe toestand.
Een geheel oud antwoord aan A is hier een controlewaarneming. De vraag of A bij
intrekking alsnog moet afbreken blijft een afzonderlijk domeinbesluit. Een oud
of gemengd antwoord aan B is onder beide interpretaties fout.

De proeven gebruiken één Product API in real-modus, twee gelijktijdige HTTP-verzoeken,
een tijdelijke PostgreSQL-database en synthetische bronbytes. De applicatie verifieert
de bron via de normale locator en SHA-256-controle. De bestaande Scenario-hulp
registreert echte consumenten en verleent documentrechten in PostgreSQL.
De objecten child en parent behouden hun ID. Het versienummer en de tekst wijzigen.
In r1 staan beide onder x. In r2 staat parent onder context. De PostgreSQL-store
accepteert deze synthetische mapping. Of de productieschrijfroute die specifieke
verplaatsing kan maken is niet onderzocht. Er is geen productie-incident vastgesteld.

## Reproduceerbare volgorde

Gebruik de opbouw en HTTP-lezers van `tests/test_product_publication_overlap.py`.
De groene controle laat B voltooien voordat A hervat. Voor de afzonderlijke
foutproef regelen vier gebeurtenissen de volgorde, zonder wachttijden als synchronisatie.

1. Pauzeer A bij binnenkomst van `_install_records` met geverifieerde r1.
2. Trek r1 in met `withdraw_logical_document` of publiceer r2 met
   `persist_published_release`. Start B na terugkeer uit de store.
3. Laat B zijn eigen projectie installeren. Controleer dat de invoer leeg is bij
   intrekking en alleen r2 bevat bij vervanging. Pauzeer B op het punt uit de tabel.
4. Hervat A en wacht op het volledige r1-antwoord. Hervat daarna B.
   Start C na afloop met dezelfde rechten als B. De proef wijzigt geen records,
   indices of autorisatie-uitkomsten.

| Pauzepunt B | Verwacht voor B | Waargenomen voor B |
| --- | --- | --- |
| Na installatie van de lege set, vóór selectie | knowledge 404 en retrieve abstain | Beide leveren r1 |
| Na installatie van r2, vóór selectie | Volledige r2 | Beide leveren r1 |
| Vóór de rechtencontrole op child r2, alleen toegang tot x | knowledge 404 en retrieve abstain | Beide leveren child r2 inclusief afgeschermde tekst van parent r2 |
| Vóór de indexkeuze met toegestane r2-records | retrieve geeft versie 2 bij r2 | Zowel parent als child bevatten tekst en release r2 met objectversie 1 |

C geeft in elke proef het verwachte antwoord. De positieve controles bewijzen
ook dat r2 voor een volledig bevoegde gebruiker leesbaar is, dat heropenen
de actuele toestand leest en dat bronuitval of een onbereikbare autoriteit
een fout geeft ondanks een eerder geladen r1.

## Vervolg

De late installatie door A vervangt de gedeelde projectie. Tijdens uitlevering
leest B opnieuw gedeelde velden. De rechtencontrole kan zo de documentmapping
van r1 gebruiken voor tekst uit r2. De indexsleutel kan de actuele globale
revisie combineren met object-ID's uit een andere aanvraag.

Voor herstel is een afzonderlijke Class A-opdracht nodig. Leg het observatiemoment
voor A vast. Behoud één gezaghebbende PostgreSQL-selectie met bronbewijs per
verzoek en gebruik dezelfde projectie tot en met de respons, inclusief context
van niet-zoekbare objecten, rechten, adviesgrenzen, versie, hashes en release.
Toets ook referentiecontrole en herstart. Laat de zeven foutproeven op publiek
gedrag slagen en bespreek het bewijs bij MET-199 vóór activering van de gezamenlijke
schrijfroute. De groene controles alleen bewijzen geen herstel.
