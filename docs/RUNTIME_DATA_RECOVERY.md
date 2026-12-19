# Runtime-data en publicatieketen: backup, restore en integriteitscontrole

De productie-authority is niet langer `/home/data/metis-console`.

Na de volledige workflow-cut-over bestaat de authority uit:

1. Azure Blob voor immutable canonical source bytes;
2. PostgreSQL publicatieschema voor canonical object versions, bronlineage, releases, release-items, publication registry en publication audit-events;
3. PostgreSQL `workflow`-schema voor accounts, sessies, documenten/envelopes, work objects, review-events, publish authorizations, Audit-records en versleutelde Audit-secretpayloads.

Na D5 leest, schrijft of verwijdert de volledige PG-console geen workflowspiegels, publicatieprojectie of releasemanifests. Bestaande bestanden blijven ongebruikt staan. `/home/data/metis-console` bevat daarnaast locks, caches, lokale bronkopieën en overige artefacten; het is **geen workflow-authority** en geen authority voor gepubliceerde kennis.

## Authority-matrix

| Gegeven | Authority na volledige cut-over | Lokale `/home/data`-kopie |
| --- | --- | --- |
| accounts / rollen / sessies | PostgreSQL `workflow` | oude bestanden ongebruikt; geen herstelbron voor PG |
| documenten / envelopes | PostgreSQL `workflow` | oude bestanden ongebruikt; geen herstelbron voor PG |
| work objects | PostgreSQL `workflow` | oude bestanden ongebruikt; geen herstelbron voor PG |
| review ledger | PostgreSQL `workflow` | oude bestanden ongebruikt; geen herstelbron voor PG |
| publish authorizations | PostgreSQL `workflow` | oude bestanden ongebruikt; geen herstelbron voor PG |
| klassewijzigingshistorie | document-envelope in PostgreSQL `workflow` | oude `class_change_history/*.jsonl` alleen migratiebron |
| Audit-records | PostgreSQL `workflow` | oude `audits/*.json` alleen migratiebron |
| legacy versleutelde Audit LLM-payload | inert rollback-/recoverydata in PostgreSQL `workflow` | oude `audit_secrets/llm_api_key.json` alleen migratiebron; geen actieve providerauthority |
| canonical kennis + releases + registry | PostgreSQL publicatieschema | geen authority-kopie |
| immutable bronbytes | Azure Blob | lokale freeze is cache/werkexemplaar |
| release manifests | PostgreSQL releasegegevens zijn authority | oude bestanden ongebruikt; geen herstelbron voor PG |
| Product API projectie | canonical/publication PostgreSQL | oude bestanden ongebruikt; geen herstelbron voor PG |

De actieve LLM-providerconfig (`METIS_LLM_API_KEY` en `METIS_LLM_MODEL`) blijft deployment-owned en buiten de database. Bestaande versleutelde Audit-secretpayloads kunnen voor rollback/recovery bewaard blijven, maar worden niet meer als runtime-providerauthority gelezen.

## Auditretentie na migratie 011

In volledige PostgreSQL-modus zijn `workflow.audit_records` en de bestaande
Azure auditcontainer samen de duurzame auditopslag. De kolom `retention_state`
onderscheidt `LIVE`, `ARCHIVED` en `PURGING`; de bestaande payload bevat bij
non-LIVE uitsluitend de compacte archiefreferentie. Lijst, detail en acties
lezen dezelfde PostgreSQL-registry, zonder lokale fallback. De auditinhoud,
identiteit en oorspronkelijke metadata veranderen niet bij archive/restore.

Archiveren verifieert Blobbytes vóór de DB-overgang. Een onzekere commituitkomst
geeft geen toestemming de Blob te wissen. Herstellen commit eerst de exacte
LIVE-inhoud. Mislukte Blob-opruiming laat die audit beschikbaar; de Console toont
dat herstel is geslaagd en biedt dezelfde opdracht voor een opruimretry.
Purge vereist de bestaande researcherrol en exacte titelbevestiging, commit
eerst actor/tijd van het verwijderbesluit en verwijdert daarna Blob en referentie.
Een onderbreking blijft zichtbaar als `PURGING`; restore is dan geblokkeerd en
dezelfde purge-opdracht kan afronden, ook als de Blob al weg is. Na afronding
blijft geen payload-tombstone achter.

Retentieacties gebruiken een PostgreSQL-lock per audit over de Blob- en
DB-grenzen. Volledige backup houdt de bijbehorende exclusieve auditlock vanaf
de databasesnapshot tot alle archiefbytes zijn gelezen. Een archive bevat de
exacte `ARCHIVED` bytes in `audit_blobs`; `PURGING` bewaart het geautoriseerde
verwijderbesluit zonder reeds verwijderde inhoud terug te halen. Restore schrijft
en verifieert alle audit-Blobs vóór de databasecommit. Verificatie vergelijkt
manifest, verwijzingen, recordmetadata en checksums. De Azure auditconfiguratie
wordt pas benodigd wanneer er archiefbytes zijn; dezelfde account/container-
coördinaten blijven vereist, zoals bij bronnen. `check-live` leest ook auditbytes.

Voer deze cutover offline uit: stop oude writers, maak een gecontroleerde
veiligheidskopie, pas migratie 011 toe en voer de bestaande remaining-migratie
uit met toegang tot de auditcontainer. De importer vergelijkt lokale refs met
exacte Blobbytes en bestaande PG-records vóór schrijven. Een conflict blokkeert;
lokale bestanden worden niet verwijderd. Nieuwe lokale `PURGING`-gevallen moeten
bij ontbrekende bytes eerst in de oorspronkelijke omgeving worden afgerond.
Bestaande live records krijgen automatisch `LIVE`. Activeer daarna de nieuwe
readers en controleer lijst/detail/restore vanuit een verse runtime.

Rollback naar oude readers is alleen veilig zolang geen ARCHIVED/PURGING-data
is aangemaakt: oude code kent de betekenis van die payloads niet. Na gebruik
van retentie: nieuwe code behouden of een bewezen herstelpunt geïsoleerd
herstellen. Geen gemengde oude/nieuwe writers tijdens de cutover.

Nieuwe volledige workflowarchieven gebruiken versie 14, inclusief retentie en
historische accountstatus. Controleer bij oudere archieven of de herstelsoftware
ze volledig kan verwerken. Bewaar onvolledige archieven en exporteer opnieuw
vanuit de oorspronkelijke database. Volg ook de [controle van accounts en
toegang](CONSOLE_AUTH_RECOVERY.md) vóór heropening.

## Expliciete workflow-migratie

Startup importeert geen lokale authority-state meer stil in PostgreSQL. De migratievolgorde is expliciet:

1. `002_workflow_schema.sql`;
2. `003_workflow_document_envelope_payload.sql`;
3. `004_workflow_review_authority.sql`;
4. `005_workflow_remaining_authority.sql` en daarna de actuele workflowmigraties,
   inclusief `011_workflow_audit_retention.sql` vóór remaining-cutover;
5. `scripts/migrate_workflow_identity_postgres.py --runtime <runtime>` voor accounts/sessies;
6. `scripts/migrate_workflow_documents_postgres.py --runtime <runtime>` en daarna document-cut-over voorbereiden;
7. review ledger + publish authorizations expliciet migreren;
8. `scripts/migrate_workflow_remaining_postgres.py` uitvoeren voor Auditstate, Audit-secretpayload en klassewijzigingshistorie;
9. pas na verificatie de bijbehorende `METIS_WORKFLOW_*`-schakelaars activeren.

Een ontbrekend klassehistoriebestand, afwijkende object-ID-volgorde of conflicterende bestaande PostgreSQL-state blokkeert de migratie fail-closed.

De migratie verplaatst workflow-authority naar een **managed database**. Dit is bewust een reeks kleine, omkeerbare stappen en **geen grote databasemigratie**. Het doel hiervan is uiteindelijk meerdere App Service-instances veilig dezelfde gedeelde authority te laten gebruiken; het aanzetten van meerdere instances is echter een aparte topology-wijziging.

## Lokale runtime-inventaris

`inventory_runtime_data()` in `src/runtime_data_inventory_v1.py` blijft alleen beschikbaar om bestanden van de verwijderde bestandsopstelling (D6b) offline te inventariseren. De console kent sinds D6b alleen de PG-topologie, die deze inventaris niet aanroept voor backup of herstel. Oude workflowspiegels, projectie en manifests zijn ook tijdens code-rollback geen herstelbron; code-rollback moet zijn PG-compatibiliteit afzonderlijk bewijzen.

Historisch rapporteert de inventaris onder meer:

- `accounts.json`;
- `envelopes.json` en lokale source freezes;
- `review_ledger.jsonl`;
- `objects/*.jsonl`;
- `publish_authorizations.json`;
- `release_manifests/*.json`;
- `published_projection.jsonl`.

Na volledige cut-over mogen deze bestanden niet worden gebruikt als fallback wanneer PostgreSQL leeg, onbereikbaar of afwijkend is.

## Volledige recoveryketen

De operator-CLI `scripts/publication_chain_recovery.py` gebruikt de bestaande publication-chain archive en Blob restore-guard, uitgebreid met de volledige `workflow`-authority. `backup_workflow_chain` en `restore_workflow_chain` gebruiken alleen PostgreSQL en vereiste Blob-data, zonder runtime-bestanden. Legacy `runtime_root`/`runtime_dest`-argumenten worden in de PG-workflowwrapper niet meer gebruikt; oude runtimebijlagen worden niet uitgepakt. De generieke lokale bestandsbackup blijft beschikbaar.

D5 verandert de PG-backupinhoud. Voer het herstelbewijs van #695 daarom op de uiteindelijke D5-code uit vóór de eerste deploy. `processing_evidence_export_v1` is diagnostiek, geen volledige backup; het exporteert het reviewledger niet.

De database-export bevat drie delen in dezelfde `database.json`:

- `tables`: canonical/publication PostgreSQL;
- `workflow_tables`: accounts, sessies, documenten, reviewers, objects, review-events, authorizations, audits en Audit-secretpayloads.
- `api_access_tables`: consumers, applicaties, scopes/resources, credentialhashes,
  lifecycle-/policyversies en toegangs-audit uit alle acht migratie-010-tabellen.

De export gebeurt in één `REPEATABLE READ, READ ONLY` PostgreSQL-transactie. Daardoor horen workflow- en publicatiestate bij exact dezelfde databasesnapshot.

Workflow recovery v4 bewaart `logical_document_id`, `working_revision_id` en
`working_revision_number` expliciet uit de authority-kolommen. De verifier
controleert hun overeenkomst met de envelope, unieke revisies en acyclische
voorgangerrelaties. Revisienummergaten en oorspronkelijke werk-ID's blijven bij
restore behouden. Een v1-archive zonder deze authority-identiteiten wordt voor
volledig herstel afgewezen met `workflow_backup_lifecycle_identity_missing`;
maak een nieuwe export uit de oorspronkelijke authority.
Een v2-archive mist de expliciete toegangsdekking en wordt met
`workflow_backup_api_access_missing` afgewezen voor volledig herstel. De nieuwe
export neemt toegang mee in dezelfde repeatable-read snapshot. Herstel schrijft
de drie onderdelen in één transactie terug en vergelijkt het resultaat met de
verwachte toestand na de sessie- en toegangscontroles. Ook een doel met alleen
`api_access`-gegevens geldt als bezet. Bescherm het archief als gevoelige
hersteldata omdat het hashes van sleutels bevat.

Na [workflowherstel](change-contracts/1572-herstel-api.md) moet iedereen opnieuw
aanmelden. Het herstel trekt alle actieve API-sleutels in en schorst elke actieve
toepassing. De bestaande audit blijft behouden en krijgt per ingreep een nieuwe
regel. Houd het doel afgeschermd. Een bevoegde publisher controleert eerst de
actuele afnemer, scopes, documenten en limieten per tenant en toepassing. Activeer
alleen goedgekeurde toepassingen via Instellingen → API Access en geef alleen
daarvoor nieuwe sleutels uit. Controleer vóór openstelling dat oude sleutels HTTP
401 geven en dat nieuwe sleutels uitsluitend de bedoelde toegang verlenen.

Een archive bewijst de toestand op haar herstelpunt. Latere intrekkingen,
revocations en verwijderingen staan niet vanzelf in een oudere backup. Houd een
herstelbestemming geïsoleerd totdat relevante latere besluiten uit een geldige
duurzame bron zijn meegenomen; geef bij ontbrekend bewijs geen productie-serving
of toegang vrij. Deze procedure belooft geen nul dataverlies/PITR zonder bewezen
operationele backupconfiguratie.

Restore vereist een lege, geïsoleerde doelomgeving en database-ownerrechten.
De import neemt exclusieve locks op de doeltabellen en controleert daarna opnieuw
dat ze leeg zijn. Alleen de identiteitstoekenningstrigger op `workflow.documents`
wordt binnen die transactie tijdelijk opgeschort, omdat nieuwe nummeruitgifte geen
herstel van een bestaande identiteit is. Voorgangers worden vóór opvolgers
ingevoegd; FK's, unieke constraints en alle overige triggers blijven actief.
De allocator wordt vóór commit weer ingeschakeld. Bij een fout rolt PostgreSQL
zowel de rows als deze trigger-DDL terug; er blijft geen herstelmodus achter.
Normale ingest en UPDATE-immutability veranderen niet. Een niet-lege bestemming
of een vooraf al uitgeschakelde allocator wordt geweigerd.

De restorevolgorde blijft fail-closed:

1. backup-archive en hashes controleren;
2. immutable Blob-bytes herstellen en teruglezen;
3. optionele lokale mirrors herstellen;
4. workflow + canonical/publication PostgreSQL in **één database-transactie** herstellen;
5. database opnieuw exporteren en roundtrip vergelijken;
6. canonical/publication-integriteit én workflow-integriteit opnieuw bewijzen.

PostgreSQL wordt dus pas authoritative nadat de bronbytes aanwezig en gecontroleerd zijn.

Het Blobmanifest omvat zowel canonical `source_snapshots` als de immutable
bronverwijzingen uit alle `workflow.documents`. Dat geldt ook voor ongepubliceerd
werk, opvolgversies in review en geblokkeerde documenten zonder objecten. Gelijke
locator/hash-verwijzingen worden gededupliceerd. Een ontbrekende/verkeerde bron
of ontbrekend manifestitem blokkeert volledig herstel; lokale freezes zijn geen
vervanging voor deze dekking. De bestaande G2-account/containercoördinaten moeten
bij het herstel overeenkomen; deze route verhuist historische locators niet.

## Workflow-integriteitsbewijs

`src/workflows/workflow_chain_recovery_v1.py` controleert aanvullend:

- referentiële identiteit van accounts, sessies, documenten en reviewers;
- dat ieder document een volledige `envelope_payload` heeft;
- objectvolgorde (`position`) en authorization-volgorde;
- snapshot- en reviewerreferenties;
- de volledige review-ledger hash-chain, inclusief exacte `event_payload`-hash;
- Audit-record creator-relaties en JSON payloads;
- aanwezigheid en vorm van versleutelde Audit-secretpayloads.

Een checksum-geldige archive waarin een reviewevent inhoudelijk is aangepast en waarvan `database.json` opnieuw is gehasht, wordt daardoor alsnog afgewezen.

## Publicatieketen

Voor gepubliceerde kennis blijft de kern dezelfde:

- PostgreSQL publicatiegegevens worden transactioneel vastgelegd;
- Azure Blob bevat de exacte immutable bronbytes;
- de volledige PG-topologie maakt of leest geen lokale release manifests of publicatieprojectie;
- de Product API leest de canonical publication registry; oude lokale kopieën kunnen PG-publicaties niet terugdraaien.

In de volledige PG-workflowmodus herstelt startup de gepubliceerde envelope-status en het auditevent vanuit PostgreSQL, met expliciete Blob-verificatie in Azure. Daarbij worden geen workflowspiegels, projectiebestanden of manifests gelezen of geschreven. De lokale bestandsopstelling behoudt haar bestaande bestanden tot D6.

## Publicatie intrekken via de Console

Een publisher kan in **Publiceren** een actieve release intrekken met een reden
en expliciete bevestiging. Het formulier legt de getoonde release-ID vast. De
canonical transactie vergelijkt die ID opnieuw met de actieve release en
vergrendelt hetzelfde logische document als de publicatietransactie. Een oud
formulier voor R1 kan daardoor R2 niet intrekken. Intrekking zet de bestaande
registry inactief en legt release-status, actor, reden en tijd atomair vast;
historische objecten en open opvolgerwerk blijven ongewijzigd.

Na een verloren antwoord is dezelfde opdracht veilig herhaalbaar. Bij een
mislukte verversing van de publicatiestatus meldt de Console dat de intrekking is vastgelegd
maar de weergave nog moet worden ververst; dezelfde opdracht probeert alleen
de bestaande publicatiestatus opnieuw bij te werken. Bij een onbekende database-
uitkomst meldt de route dit expliciet. Lees de actuele publicatiestatus of
herhaal dezelfde opdracht. Maak geen nieuwe publicatie om de UI te herstellen.

De volledige herstelarchive bewaart ook de inactieve registry en de intrekkings-
audit. Herstel en startup-reconciliatie activeren geen oudere release. De
Product API blijft de registry lezen, onafhankelijk van een oude lokale cache.
Historische releases zonder duurzame logische-documentidentiteit krijgen geen
intrekknop op basis van een gegokte koppeling.

Voor deze uitbreiding is geen nieuwe database-migratie nodig. Stop bij handmatige
ZIP-cutover de oude writers voordat de nieuwe versie start: een oudere writer
neemt de gedeelde publicatie-/intrekkingslock nog niet. De bestaande grens van
één instance en maximaal twee workers bij volledige PostgreSQL-cutover blijft
gelden. Rol alleen terug naar een versie die bestaande withdrawn/registry-state
respecteert, met alle writers gestopt; zet geen oude database terug om een
intrekking ongedaan te maken. De strengere rollbackbeperking voor auditretentie
elders in dit document blijft gelden.

De gecombineerde test in `tests/test_lifecycle_withdrawal_recovery_v1.py` gebruikt
de productieklasse met alle PostgreSQL-workflowstores: R1 wordt door R2 vervangen,
R2 wordt via HTTP ingetrokken terwijl W3 open blijft, en een ander document blijft
actief. Na backup verdwijnen database en oorspronkelijke Console-bestanden;
herstel naar een lege database en Blob-teststores bewaart de IDs, hashes en
historische audit. Oude API-sleutels blijven geweigerd. Pas na heractivering
geeft een nieuwe sleutel toegang tot het andere actieve document. Een verse
Console hervat vervolgens W3 zonder oude broncache.
Dit is gecontroleerd testbewijs; de afzonderlijke Azure-herstelproef blijft nodig.

## `--clean true`

`az webapp deploy --clean true` wist de deployment-managed `wwwroot`, niet `/home/data`. Dat blijft nuttig omdat lokale caches/mirrors niet bij iedere deployment hoeven te verdwijnen. Hun voortbestaan is echter niet meer vereist voor correctness wanneer alle workflow stores zijn geactiveerd.

## Topologie

De ondersteunde productiegrens is:

- één Gunicorn-worker standaard, of twee Gunicorn-workers wanneer alle durable authorities actief zijn;
- one instance;
- sequential writes.

Twee workers vereisen canonical/publication plus alle vier workflowstores in PostgreSQL en immutable bronbytes in Azure Blob. Iedere commit ververst de gedeelde PostgreSQL-state nadat de procesoverschrijdende `/home/data`-storelock is verkregen; objectrevisies blokkeren een stale write. Lokale envelopes, bindings, ledger en projectie blijven mirrors. Startupmigratie en reconciliation gebruiken dezelfde lock.

Dit ondersteunt gelijktijdige multi-reviewer toegang via twee processen, maar
verandert de bestaande review-, autorisatie- en four-eyesregels niet.

Meer dan twee workers, meerdere instances, ontbrekende durable authorities, tegenstrijdige workerinstellingen of een andere write-mode blijven **buiten de topologie** en falen bij startup. Schaal dus niet horizontaal: de procesoverschrijdende lock is alleen gegarandeerd op dezelfde App Service-instance.

## Herstelbewijs en resterende productiegrens

De CI bevat nu echte PostgreSQL backup/restore-roundtriptests voor zowel canonical/publication als de volledige workflowstate. Die tests wissen de database na backup, herstellen uit het archive en vergelijken de herstelde authority opnieuw met de oorspronkelijke state. Ook workflow-tampering wordt getest.

Dit is herstelbewijs op CI/PostgreSQL 16, maar nog **geen echte production recovery drill**. Voor volledige production readiness blijft daarom nog vereist:

1. dezelfde recoveryprocedure uitvoeren tegen de echte Azure PostgreSQL-omgeving;
2. Blob restore/read-back tegen de echte Azure Storage authority bewijzen;
3. pas daarna de volledige Azure workflow-cut-over operationeel activeren.
