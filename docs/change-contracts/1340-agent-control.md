# MET-211 · Controle van agentwerk

Change class: C
Rewrite risk: none
Touches lifecycle invariants: no
Promise: De gecontroleerde route weigert een andere revisie, onvolledig bewijs en een voortijdig GO.
Proof: Vier proeven in [de toetslijst](1340-agent-proof.json) en de weigeringen in [de gedragstests](../../tests/test_agent_control.py).

[Opdracht in Linear](https://linear.app/metis-phoenix/issue/MET-211) · [registratie #1340](https://github.com/WilliamGomes41/Metis-DS/issues/1340)

William koos op 18 december 2026 voor één gedeeld GitHub-account. De inhoud van de proeven is doorslaggevend. Het account maakt geen onderscheid tussen William en een agent. Onafhankelijkheid vergt een tweede sessie. Een agent mag nooit zelf zijn werk goedkeuren of mergen.

## Toetslijst

Schrijf een issuecode in een acceptatiecriterium als inline code, bijvoorbeeld `MET-339`. Linear kan losse tekst automatisch in een interactieve verwijzing veranderen. Zet de klikbare link in de inleiding, buiten de criteria. Meldt de controle een AC-nummer, herstel dan die regel in Linear en genereer de toetslijst opnieuw.

Controleer de [startvoorwaarden](../agents/execution-contract.md#start-condition). Leg in de beschrijving van het werkpakket per selectievakje in volgorde een concrete pytest-proef vast. Plaats de regels in één tekstblok. Gebruik alleen voor een expliciete observatie na uitrol de waarde `after-deploy`. Die observatie blijft open.

```text
AC1 = tests/test_agent_control.py::test_push_ref_must_match_tested_branch_and_commit
AC2 = after-deploy
```

**Hergebruik van tests**

Zoek eerst een bestaande proef die de verwachte uitkomst daadwerkelijk controleert. Gebruik één exacte pytest-ID voor meerdere criteria als dezelfde uitvoering voor elk criterium een afzonderlijke controle bevat. Sluit elk gedeeld criterium af met ` | bewijs: ` en de specifieke gecontroleerde uitkomst. Bijvoorbeeld

```text
- [ ] AC1 · De aanvraag wordt geweigerd | bewijs: de HTTP-status is 403
- [ ] AC2 · De bron blijft ongewijzigd | bewijs: de revisie na de aanvraag is gelijk aan de beginrevisie

AC1 = tests/test_example.py::test_refused_write
AC2 = tests/test_example.py::test_refused_write
```

De toetslijst bevat bij expliciet bewijs de criteriumhash en de hash van de genormaliseerde bewijsomschrijving, gescheiden door een dubbele punt. De selectie voert een gedeelde proef eenmaal uit en toetst het resultaat voor ieder criterium. Verschillende parameters blijven aparte gevallen. Geef vóór invoering van deze wijziging geen gedeelde koppelingen aan oudere controleversies.

Controleer vóór voorbereiding per uitkomst of de bijbehorende assertie de bedoelde fout vangt. Verschillende omschrijvingen bewijzen dit op zichzelf niet. Voor iedere gedeelde test-ID is een eigen onafhankelijke REVIEW op dezelfde commit vereist, ook bij laag risico. Benoem daarin de tegenproeven voor alle bijbehorende criteria. Na een afgekeurde review of bewerkt commentaar moeten de gedeelde proeven opnieuw beoordeeld worden. GO volgt na de laatste review en CI.

Voer de opdrachten voor de planning uit vanuit een vertrouwde installatie van de scripts op main. Houd de toegangsgegevens buiten de testomgeving. De regisseur heeft voor `prepare` ook schrijfrechten op het Linear-werkitem nodig. Controleer het gegenereerde bestand voordat het aan de commit wordt toegevoegd. Publiceer nooit de bronbeschrijving of ruwe testgegevens. De toetslijst bevat alleen verwijzingen, samenvattingen in de vorm van hashes en testnamen. De regisseur kan ook dezelfde geverifieerde velden via de bestaande koppelingen aan `assignment()` leveren.

Maak het bestand met `python -m scripts.agent_proof map MET-211`. Bewaar de JSON als `docs/change-contracts/1340-agent-proof.json`. Gebruik voor ander werk het bijbehorende Linear-ID en GitHub-nummer.

## Voorbereiden

Begin op een schone werkbranch vanaf de actuele main. Stel vóór de voorbereiding de [push-hook](#push-hook) in. Commit de toetslijst samen met het werk en haal de basis van de PR opnieuw op. Bekijk de selectie met `python scripts/check_move_tests.py --base origin/main --list`. Gebruik voor een ander doel de juiste remote basis. Draai de verplaatsingscontrole niet apart. Leg de opdrachtregel, commit en resultaten vast in de overdracht.

Laat de vertrouwde regisseur voor die werkbranch `python -m scripts.agent_proof prepare MET-211 /pad/naar/werkbranch` uitvoeren. Controleer vooraf of elke proef het bijbehorende criterium inhoudelijk bewijst. De regisseur controleert de actieve hook, draait de basiscontroles en de gecombineerde selectie zonder tracker-sleutels en leest de opdracht opnieuw. Pas na geslaagde proeven vinkt hij de bijbehorende criteria in Linear af. Rapporteer open observaties na uitrol afzonderlijk. Alleen na bevestiging door teruglezen schrijft hij de opdracht met de bevestigde criteria in de gitdirectory voor één branch, basis en commit.

Voor alle wijzigingsklassen volgt de hook [de lokale verificatieafspraken](../../AGENTS.md#verify). Na de basiscontroles vult de regisseur de verplaatsingsselectie aan met ontbrekende test-ID’s uit de gevalideerde toetslijst. Een test die beide doelen dient draait eenmaal. De regisseur controleert het rapport per exact test-ID. Een onvolledige controle stopt standaard na vijf minuten zonder pushbewijs. Meld welke stap te lang duurde en verhelp de oorzaak.

De inschatting gebruikt één seconde per gewone test en zestig seconden per browsergeval. Bij een te ruime selectie is vooraf een concrete risico-onderbouwing in `METIS_LOCAL_RISK` nodig. Noteer het risico in de overdracht. De tijdslimiet blijft gelijk. Een lege selectie blokkeert de push. Voer aanvullende gerichte proeven voor risico’s en foutgevallen apart uit.

Als in een bestaande GET- of POST-route uitsluitend de afhandeling van ConsoleError wijzigt, kan een gewijzigde gekoppelde test de losse URL-verwijzingen afdekken. De controle registreert per methode en pad de werkelijke 401- en 403-antwoorden tijdens de gekoppelde tests. Ontbreekt een antwoord, dan is het bewijs ongeldig. Zonder toepasselijke toetslijst of bij wijzigingen in het normale routeverloop blijft de ruimere selectie gelden. Ook bij deze uitzondering blijven gewijzigde scripts, aanroepers van browserscripts, fixtures, afhankelijkheden buiten de route en toepasselijke karakteriseringsproeven verplicht. De schatting reserveert ook 120 seconden voor de karakteriseringsproeven indien vereist. Splits losstaande wijzigingen aan de testomgeving af als de combinatie te groot is. Een losse voorvertoning zonder toetslijst toont de ruimere selectie.

### Gedeelde fixture

Een gewijzigde Python-helper kan via de ongewijzigde `tests/conftest.py` alle testbestanden selecteren. Alleen bij een gewijzigde aanroepsignatuur, een toetslijst en een expliciete `METIS_LOCAL_RISK` kan de voorbereiding dan gericht draaien. Controleer het plan met `--list --mapped` en de exacte test-ID’s uit de toetslijst. GitHub Actions controleert de volledige selectie.

De lokale proef behoudt de toetslijst, nieuwe testbestanden, gewijzigde testfuncties met alle parameters, aanroepen van de geraakte functies en minstens één gebruiker per gewijzigde lokale hulpfunctie. Bestanden met een directe verwijzing naar een gewijzigd productiecontract blijven volledig geselecteerd, ook bij lokale aliassen of ongewijzigde tests. Dat geldt ook voor tests van productiecode waarin de aanroep van dat contract ongewijzigd bleef. Bij variabele argumenten en nieuwe of gewijzigde hulpsignaturen blijven alle directe aanroepers geselecteerd. Bij testklassen en onduidelijke afhankelijkheden op moduleniveau blijft het hele testbestand geselecteerd. Gewijzigde helpers en aanroepsignaturen moeten vanuit de gewijzigde tests bereikbaar zijn zonder de algemene conftest mee te tellen. Wijzigingen aan conftest, browserbestanden of routes behouden de gewone selectie. De afzonderlijke karakteriseringsproef en de tijdslimiet blijven gelden.

Bij een ongewijzigde browsermatrix draait lokaal elk script dat de gewijzigde fixture letterlijk start. Een onbekende afhankelijkheid houdt het volledige bestand in de selectie.

Voor de combinatie van een gewijzigde browserfixture en indirecte selectie via de hoofdfixture van meer dan 300 testbestanden bestaat een afzonderlijke steekproef. Geef naast de toetslijst en `METIS_LOCAL_RISK` in `METIS_LOCAL_CONTRACT_CASES` extra testfuncties op, gescheiden door spaties, in de vorm `tests/test_bestand.py::test_functie`. Controleer met `--list --mapped` of alle contracten aan bod komen. De proef behoudt de gekoppelde criteria, nieuwe bestanden, directe contracttests, gebruikers van gewijzigde hulpfuncties en geraakte browserscenario’s. Overige gewijzigde tests draaien in CI. Zonder aantoonbare dekking vervalt de steekproef.

### Parallelle lokale controle

Bij ten minste drie onafhankelijke, volledige Python-testbestanden kun je voor voorbereiding en push `METIS_LOCAL_WORKERS=3` instellen. Gebruik de standaard seriële route als tests onderling afhankelijk zijn of dezelfde externe resources wijzigen. Met drie processen blijven losse test-ID’s serieel.

Stel voor voorbereiding en push expliciet `METIS_LOCAL_WORKERS=4` in voor één gezamenlijke limiet van tien minuten. Vanaf vier onafhankelijke bestanden verdeelt deze optie ook combinaties van bestanden en losse test-ID’s over vier processen. Tests uit hetzelfde bestand blijven bij elkaar. Browserproeven, routebewijs en de afzonderlijke overlapmeting blijven serieel.

De voorbereiding controleert eerst de volledige verzameling en de risico-onderbouwing. Alle groepen delen de resterende tijd. De lokale controle gebruikt de bestandsverdeling van CI en toetst elk rapport aan de vooraf verzamelde test-ID’s, commit, basis en testomgeving. Bij een tijdelijke PostgreSQL-server controleert de proef de door pytest ingestelde verbinding en vergelijkt ze de oorspronkelijke verbindingsinstelling tussen groepen. Een fout, ontbrekend of dubbel resultaat, ongeldige skip of time-out blokkeert het bewijs. Een strikte verwachte fout kan geen acceptatiecriterium afvinken.

## Push-hook

Activeer in de agentclone `git config --local core.hooksPath .githooks` als die geen andere hooks gebruikt. Bewaar bestaande hooks in installaties die er al hebben en laat die de controle mede uitvoeren.

Bij een bestaande hook moet de wrapper de argumenten, de volledige standaardinvoer en een weigering doorgeven. Eindig bijvoorbeeld met `exec .githooks/pre-push "$@"` als eerdere stappen de invoer ongemoeid laten. Bij `prepare` krijgt de door Git gekozen hook, ook de standaardhook, een lokale proef met een tijdelijke refnaam en `METIS_HOOK_PROBE=1`. De controle vereist zowel een weigering als het bij de proef horende kenmerk op de foutuitvoer. Laat de foutuitvoer door en voorkom bijwerkingen van eigen stappen tijdens deze proef.

Maak nooit zelf een opdrachtbestand. Stop bij ontbrekend bewijs, mislukte registratie of een gewijzigde opdracht. Herstel mislukte of overgeslagen vereiste proeven vóór de push. Push binnen vijftien minuten dezelfde commit zonder tracker-sleutels op één gelijknamige werkbranch naar origin met de normale repositoryomgeving, PostgreSQL en Chromium. De hook weigert opdrachten zonder bevestiging, controleert het bewaarde JUnit-rapport per criterium en vergelijkt de commit, basis, toetslijst en testomgeving met de voorbereiding. Bij een fout, een gewijzigde basis of gewijzigde bestanden stopt de push. Herhaal `prepare` bij elke wijziging in commit, basis, toetslijst, testomgeving of bewijs.

Alleen voor expliciete diagnose met `METIS_MEASURE_OVERLAP=1` bij voorbereiding en push vergelijkt de hook de tijdelijke JUnit-rapporten van de verplaatsingscontrole (`move`) en de toetslijst (`mapped`). De regel `Local push overlap` toont de volledige pytest-ID’s die beide fasen uitvoeren (`shared`), de overige ID’s per fase (`only`) en de gemeten pytest-duur per fase in seconden. `prepare` en CI blijven buiten de telling. Bij ontbrekende of onvolledige resultaten (`incomplete`) of een verschil in commit, basis of testomgeving (`incomparable`) vervalt de telling. De meting verandert geen selectie of beslissing en bewijst geen tijdwinst.

De lokale hook beschermt deze route. Een andere clone, een API-aanroep of het overslaan van de hook valt daarbuiten. Laat de agent in een beheerde omgeving alleen via de regisseur schrijven. Onder het gedeelde account blijft die scheiding een operationele afspraak.

## Beoordelen en besluiten

Neem in de PR naast de verplichte velden een link op naar `https://github.com/WilliamGomes41/Metis-DS/blob/<volledige-head-SHA>/docs/change-contracts/1340-agent-proof.json` met het juiste GitHub-nummer. Houd de deelkoppeling en de resterende scope zichtbaar zolang de live-proef openstaat.

De bestaande CI vergelijkt de toetslijst met de daadwerkelijk uitgevoerde tests voor de actuele PR. De controle op main leest de actuele Linear-opdracht en de GitHub-registratie opnieuw. Zij draait geen PR-code met toegang tot Linear. Een overgeslagen proef levert geen bewijs. Als de afzonderlijke browserjob die proef wel heeft uitgevoerd, telt alleen één geslaagde uitkomst op dezelfde mergecommit met de exacte testnaam, klasse en parameters. Een ontbrekende of mislukte proef kan hiermee niet worden vervangen.

- **Gewone wijziging** — Controleer de CI en los blokkerende reviewpunten op vóór het GO. De agentcontrole vereist hier geen afzonderlijke `REVIEW`. Een bestaande afkeuring blijft wel gelden.
- **Gevoelige wijziging** — Bij Class A, hoog herschrijfrisico, gewijzigde levenscyclusregels of een gevoelig bestand zoals `AGENTS.md` voert een tweede sessie een tegenproef uit en plaatst de reviewer een `REVIEW`. Controleer bij hernoemen ook het oude pad. De lijst met gevoelige paden staat in `SENSITIVE` in [agent_control.py](../../scripts/agent_control.py).

De reviewer legt in een nieuwe PR-reactie vier regels vast. Gebruik een werkelijk uitgevoerde proef uit de toetslijst. Meld bij een probleem FAIL in plaats van PASS. Een nieuwere afkeuring blokkeert ook een eerder GO.

```text
REVIEW <volledige-head-SHA>
PASS
<exacte pytest-node uit de toetslijst>
<getoetste foutconditie en waargenomen uitkomst>
```

Wacht tot de vereiste CI slaagt, blokkerende reviewpunten zijn afgehandeld en de tegenproef indien vereist is vastgelegd. Alleen William geeft daarna toestemming in één nieuwe PR-reactie met `GO <volledige-head-SHA>`. Gebruik `STOP <volledige-head-SHA>` voor intrekking. Laat eerdere reacties staan en plaats correcties in een nieuwe reactie. Na een bewerking door het gedeelde account vervallen eerdere besluiten omdat de oorspronkelijke tekst niet meer uit de actuele reactie valt af te leiden. Herhaal dan de vereiste tegenproef en geef daarna opnieuw een GO. Een nieuwe commit vraagt een nieuwe toetslijstcontrole, review waar vereist en GO. GitHub bewaakt opgeloste threads via G1. Er volgt geen automatische merge of uitrol.

## Invoering en herstel

De workflow werkt vanaf main op voltooide CI en overdracht, PR-reacties en handmatige uitvoering. Wijzigingen in Linear vereisen een nieuwe controle via de handmatige actie. De bestaande geheimen blijven buiten PR-code. De enige extra schrijfhandeling is de commitstatus `metis/agent-control`. De workflow gebruikt de bestaande GitHub Actions en Linear-koppeling.

Test eerst op een afzonderlijke PR. Laat een ontbrekende proef, verkeerde commit, mislukte tegenproef en voortijdig GO weigeren. Controleer ook een geldige route en een nieuwe commit na GO. Maak pas daarna in G1 de status verplicht met GitHub Actions als bron. Behoud alle bestaande tests, actuele branch, opgeloste threads en de bestaande uitzonderingslijst. Controleer de actieve regels opnieuw. Bij terugdraaien wordt alleen de nieuw toegevoegde status uit de verplichte lijst gehaald voordat de workflow wordt teruggedraaid. Herstel de vooraf vastgelegde hookinstelling in de betrokken clone. Samenvoegen, aanpassen van G1 en uitrollen blijven afzonderlijke acties.
