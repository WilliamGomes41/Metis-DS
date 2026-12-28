# MET-431 · Bescherming van lokale consoleaccounts

Change class: C
Promise: De beoordeling toont wanneer lokale accounts en wachtwoordgegevens behouden blijven en welke aanmeldroute na herstel beschikbaar is.
Proof: Vier proeven met synthetische accounts toetsen herstart, Entra, de bestaande opslagvorm en herstel rond uitdienststelling. Het advies koppelt deze uitkomsten aan richtlijnen en lokale metingen.
Touches lifecycle invariants: no
Rewrite risk: none

[Linear](https://linear.app/metis-phoenix/issue/MET-431) · [Registratie #1753](https://github.com/WilliamGomes41/Metis-DS/issues/1753) · [Toetslijst](1753-agent-proof.json)

## Advies

Behoud lokale aanmelding voor geïsoleerde ontwikkel- en testomgevingen met synthetische accounts. Kies Entra voor gedeeld gebruik. Zolang lokale accounts in een blijvende database of back-up kunnen staan, adviseer ik een afzonderlijke wijziging naar een onderhouden wachtwoordbibliotheek met **Argon2id en versieerbare parameters per account**. Alleen de globale constante verhogen zou alle huidige lokale aanmeldingen met bestaande wachtwoorden breken.

De productieconsole blijft uitsluitend via Entra toegankelijk. De keuze blijft bij [de opstartconfiguratie](../../src/console_auth_config.py#L15-L45) en [de samenstelling van de console](../../src/console_asgi.py#L179-L215) uit MET-324 en MET-368. Deze beoordeling past geen productcode, configuratie of accounts aan. Een overgang vergt een afzonderlijk besluit.

## Levensduur en herstel

| Omgeving | Ontstaan en levensduur | Effect van herstel |
| --- | --- | --- |
| Ontwikkeling buiten Azure | Alleen expliciet `development` en `local`. Aanmaak bij opstarten, via de consoleopdracht of door een publisher. De rij in PostgreSQL overleeft een herstart. | Een actief lokaal account op het herstelpunt kan opnieuw aanmelden in lokale modus. Een nieuw opstartwachtwoord wijzigt een bestaand account niet. |
| Test buiten Azure en erkende Azure-testsite | Expliciet `local` met omgeving `test` of de geldige testsite. Dezelfde opslag. Een gedeelde testdatabase kan accounts over meerdere testrondes bewaren. | Het herstelpunt bepaalt de accountstatus. Testsite en productiedatabase moeten geïsoleerd blijven. De Azure-configuratie is lokaal gesimuleerd. |
| Geautomatiseerde tests | De [testvoorziening](../../tests/complete_workflow_support.py#L25-L44) maakt een eigen database en [ruimt die op](../../tests/postgres_support.py#L100-L119) na de test. | De herstelproef gebruikt uitsluitend synthetische momentopnamen binnen de test. Opruimen van een testdatabase zegt niets over elders opgeslagen kopieën. |
| Productie en overige Entra-installaties | [Nieuwe Entra-profielen](../../src/console_entra_v1.py#L145-L171) hebben lege wachtwoordvelden. Koppeling aan een bestaand profiel behoudt de ID en kan eerder opgeslagen lokale gegevens laten staan. | De console weigert lokale aanmaak en aanmelding ook na herstart en herstel. Een oude lokale sessie is ongeldig. Een nieuwe geldige Microsoft-aanmelding is vereist. |
| Ontbrekende of strijdige configuratie | Geen impliciete lokale modus. Ontbrekende aanmeldmodus, strijdige site of identiteit en ongeldige productieconfiguratie blokkeren de opstart. | Een herstelde database kan de geconfigureerde aanmeldmethode niet vervangen. |

De [sessieduur van twaalf uur](../../src/operations_console_v1.py#L126-L127) begrenst geen account. Voor lokale wachtwoordgegevens vond ik geen automatische vervaldatum. [Historisch maken](../../db/migrations/015_historical_accounts.sql) wist salt en hash en trekt sessies in, terwijl de account-ID voor de historie blijft bestaan. De normale opstart importeert geen oude accountbestanden. Zie [de aparte migratieroute](../RUNTIME_DATA_RECOVERY.md#expliciete-workflow-migratie).

De [workflow-export](../../src/workflows/workflow_chain_recovery_v1.py#L78-L84) bevat salt, hash en accountstatus. De herstelproef toont dat een oudere kopie een later ingetrokken account met zijn toenmalige wachtwoord terugbrengt. Een kopie van na intrekking behoudt de blokkade en de lege wachtwoordvelden. Beide herstelpunten weigeren de oude actieve sessie. Bescherm de archieven daarom als gevoelige gegevens. Houd een hersteldoel gesloten totdat latere intrekkingen en blokkeringen uit een gezaghebbende bron zijn verwerkt, zoals de [herstelprocedure](../RUNTIME_DATA_RECOVERY.md#L145-L160) voorschrijft.

Onbekend blijven het werkelijke externe gebruik, het aantal bewaarde accounts, de ouderdom van kopieën en de bewaartermijnen per installatie. Er is geen productieomgeving of echt account onderzocht. Deze proeven betreffen de workflowhersteladapter, geen infrastructuurherstel van een volledige server.

## Opslag en belasting

De [huidige afleiding](../../src/operations_console_v1.py#L252-L255) gebruikt per account 16 willekeurige bytes salt. [Aanmaak en verificatie](../../src/workflows/workflow_identity_postgres_v1.py#L367-L394) gebruiken PBKDF2-HMAC-SHA256 met 80.000 iteraties. [Verificatie](../../src/workflows/workflow_identity_postgres_v1.py#L468-L479) gebruikt dezelfde globale instelling en een vergelijking met `compare_digest`. De rij vermeldt de gebruikte methode en kosten niet. Het risico betreft vooral bewaarde kopieën van lokale wachtwoordgegevens.

- [OWASP Password Storage Cheat Sheet](https://github.com/OWASP/CheatSheetSeries/blob/3e708e442163f95d3fc99dc6d208b7fd3619f2fc/cheatsheets/Password_Storage_Cheat_Sheet.md) beveelt Argon2id aan met minimaal 19 MiB, twee iteraties en één parallelle baan. Voor PBKDF2-HMAC-SHA256 noemt OWASP 600.000 iteraties.
- [NIST SP 800-63B-4 §3.1.1.2](https://pages.nist.gov/800-63-4/sp800-63b.html#passwordver) adviseert kosten af te stemmen op de capaciteit van de verifier en methode en kosten per wachtwoord vast te leggen voor migratie. De huidige 128 bits salt voldoen aan de ondergrens van 32 bits. [Geraadpleegde versie](https://github.com/usnistgov/800-63-4/blob/4f2487bb81adecdc84ccaac6920bf0b500b379ae/sp800-63b.html).

| Eén afleiding | Mediane verstreken tijd | P95 | Mediane CPU-tijd |
| --- | ---: | ---: | ---: |
| Huidige console, 80.000 iteraties | 14,6 ms | 26,0 ms | 14,6 ms |
| PBKDF2-HMAC-SHA256, 600.000 iteraties | 108,3 ms | 167,0 ms | 108,3 ms |
| Argon2id, 19 MiB, twee iteraties, één baan | 29,1 ms | 51,6 ms | 29,2 ms |

Lokale meting op `fff5554b`, x86-64, Python 3.13.5, vier CPU-equivalenten en 16 GiB geheugenlimiet. Per ronde kregen de drie functies dezelfde nieuwe synthetische invoer van 32 hextekens en 16 willekeurige saltbytes. Draai de volgorde per ronde door. Na drie opwarmrondes volgden 30 seriële metingen per variant met `perf_counter_ns` en `process_time_ns`. P95 is de 29e gesorteerde tijd. Gebruikt zijn `_hash_password`, `hashlib.pbkdf2_hmac` en `cryptography` 44.0.3 `Argon2id.derive` met 32 uitvoerbytes. De 19 MiB is de ingestelde geheugenparameter. De proef meet geen piekgeheugen, gelijktijdige aanmeldingen, databaseverkeer of productielatentie.

## Overgang en terugval bij een vervolgwijziging

1. Inventariseer per installatie of lokale aanmelding nog vereist is. Laat wegwerpaccounts met de testdatabase vervallen. Behoud identiteiten waar beoordeling of historie eraan gekoppeld is. Kies bij blijvende lokale toegang een onderhouden bibliotheek die de methode, versie, kosten, salt en uitkomst samen codeert en controleert.
2. Lever eerst een lezer die beide formaten herkent. Accepteer alleen het eenduidige bestaande formaat als oude invoer. Weiger onbekende of beschadigde records en lege wachtwoordvelden. Houd Entra en historische accounts buiten dit pad.
3. Schrijf daarna nieuwe lokale wachtwoorden in de nieuwe vorm. Werk een bestaand record pas na geslaagde lokale aanmelding atomair bij, met controle op gelijktijdige intrekking of wijziging. Voor achterblijvers is na een afgesproken einddatum een gecontroleerde reset met identiteitscontrole en sessie-intrekking nodig. Bootstrap is hiervoor ongeschikt.
4. Houd bij terugval de lezer voor beide formaten in stand. Stop nieuwe omzettingen en sluit lokale toegang bij twijfel. Zet geen oude software terug die de nieuwe records niet kan lezen. Volg voor productie uitsluitend [herstel met Entra](../CONSOLE_AUTH_RECOVERY.md).
5. Toets oude en nieuwe records naast elkaar, een fout wachtwoord zonder mutatie, gelijktijdige aanmelding en intrekking, herstelpunten aan beide zijden van de overgang en terugval. Meet op het beoogde testplatform ook geheugen en wachttijd bij gelijktijdige aanmeldingen. Vervang bij die wijziging de [bestaande controle op de letterlijke constante](../../tests/test_security_harden_wave3.py#L436-L441) door gedragsbewijs voor de oude lezer en de nieuwe schrijfregels.

De [opstartproeven](../../tests/test_console_auth_startup.py) testen onder meer een zelfstandig opgebouwd bestaand account. Die proef signaleert een onbedoelde uitsluiting bij een gewijzigde standaard. De [compositieproeven](../../tests/test_console_auth_composition.py) bewaken de weigering van lokale methoden vóór en na installatie van de HTTP-routes.
