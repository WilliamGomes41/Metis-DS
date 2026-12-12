# Permanente GitHub–Linear-bewaking bedienen

Eigendom: repository `WilliamGomes41/Metis-DS`, team MET. Opdracht:
[GitHub #963](https://github.com/WilliamGomes41/Metis-DS/issues/963), MET-47.
Deze bestanden blijven in GitHub wanneer een chat wordt verwijderd. **Een open
PR is nog geen actieve workflow.**

## Wat werkelijk automatisch gaat

Na activering leest GitHub Actions alle pagina's van de repository-PR's en de
expliciet gekoppelde GitHub-issues/comments. Per binding leest hij het bestaande
MET-issue en alle commentpagina's. Hij maakt of wijzigt één comment met marker
`metis-github-linear-sync-v1`. Bij gelijke betekenisvolle feiten schrijft hij
niets. Bij een gedeeltelijk mislukte run blijft de al geschreven projectie
staan; een volgende run leest eerst terug en maakt geen blinde duplicate.

De bronnen tonen GitHub-open/closed, PR-open/closed/merged, exacte head en de
laatste expliciete overdracht van een OWNER/MEMBER/COLLABORATOR. CI-, deployment-
en gebruikersacceptatie worden niet verzonnen of zelfstandig goedgekeurd.
De aanwezigheid van JSON of een digest bewijst geen inhoudelijke correctheid.

De werkkeuze en alle bestuurlijke issue-/projectvelden blijven menselijk
eigendom. Een expliciet resterend werkpakket op de head van een nog open PR naast
Done geeft een falende run. Uit een al gemergde PR geeft het alleen een
waarschuwing in de projectiecomment; een open GitHub-issue op zichzelf is geen bewijs van een
onterechte Linear-status. Handmatig beoordeling en eventuele correctie blijven
nodig. De worker bevat geen issueUpdate-/projectmutaties.

## Activeren — eenmalig door repositorybeheerder

1. Review en merge de implementatie-PR via de bestaande menselijke mergepoort.
   Het ontwerp alleen is geen activering.
2. Maak een beperkte Linear-API-sleutel voor de integratie-identiteit: leesrecht
   op MET en schrijfrecht voor de noodzakelijke comments. Geef die identiteit
   geen onnodige toegang tot andere teams. Sla de waarde uitsluitend op als
   repositorysecret `LINEAR_API_KEY` in GitHub **Settings → Secrets and variables
   → Actions**. Niet in chat, issues, bestanden of workflowlogs plakken.
3. Controleer GitHub Actions-toegang. Het ingebouwde `GITHUB_TOKEN` heeft alleen
   `contents: read`, `issues: read` en `pull-requests: read`. Twee jobs mogen een Actions-run starten. `request-sync` gebruikt `actions: write` om de sync op main te starten zonder checkout. `recheck-handoff` gebruikt dit recht uitsluitend voor de handoff-run van betrokken open PR’s en leest de uitvoering van main. Andere GitHub-write of
   productiesleutels zijn niet nodig. Het token voor ChatGPT's connector is niet
   beschikbaar in GitHub Actions en wordt niet geëxporteerd.
4. Open **Actions → GitHub Linear sync → Run workflow**, op main. Bij ontbrekende
   sleutel of API-fout moet de job rood worden; groen zonder verbinding is niet
   toegestaan. Bekijk elke afwijking vóór verdergaan. De workflow moet al op main
   staan voordat events of de periodieke controle een blijvende voorziening zijn.
5. Lees de gemaakte comments in Linear terug. Noteer de echte run-URL en main-SHA
   op #963/MET-47; controleer minstens één open werkpakket en één gemergde
   deelslice. Een tweede ongewijzigde run moet nul changes tonen en exact één
   eigen comment behouden. Controleer dat status/werkkeuze/eigenaar behouden zijn.
6. Maak **handoff-contract** (workflow **PR handoff**) een vereiste PR-check in de
   bestaande branch ruleset, als menselijke review dat passend vindt. Zonder
   vereiste branchcheck is een rode check zichtbaar, maar geen bewezen
   onomzeilbare mergeblokkade. Bestaande vereiste checks niet vervangen.
7. Schakel pas na deze geverifieerde live run de tijdelijke ChatGPT-taak
   **Bewaak GitHub en Linear** uit. Dit voorkomt dubbele primaire bewaking en
   afhankelijkheid van een chat. Publiceer geen geheime sleutel als bewijs.

De workflow reageert op PR-/issue-/commentgebeurtenissen en heeft een herstelrun
op minuut 17 van ieder uur. Een gebeurtenis start via job `request-sync` een
handmatige run (`workflow_dispatch`) op main; alleen die run en de uurrun
voeren `reconcile` uit, één tegelijk. Een wachtende run die door een nieuwere
wordt vervangen, mist niets, want elke run synchroniseert alle koppelingen. Zo'n
vervanging en een Linear-storing staan daardoor niet meer als falende check op
een PR. Bekijk ze in de Actions-runhistorie. GitHub bepaalt uitvoering en wachtrijen; dit is geen
realtime- of ononderbroken-servicegarantie. Bekijk Actions-notificaties en
runhistorie voor falen of uitgeschakelde schedules.

## Nieuwe koppeling en overdracht

Maak de opdracht eerst aan in Linear-team `MET` en vul het Project-veld in. De huidige PR-check gebruikt nog een GitHub-registratie. Bij de eerste PR kent de repository-eigenaar of een GitHub-beheerder dat gekoppelde issue precies één label toe, bijvoorbeeld `linear:MET-212` op #1337. Maak het label eenmaal aan als het ontbreekt. De PR noemt hetzelfde werkpakket. Het label hoort bij één GitHub-issue, ook als dat issue gesloten is. De PR-controle leest de huidige registratie en controleert de auteur van de labelhandeling. De synchronisatie controleert of het doel bestaat in team MET voordat zij in Linear schrijft.

Bij een correctie verwijdert de beheerder het oude label en kent het juiste label toe. De bestaande sync-workflow vraagt voor de betrokken open PR's de korte handoff-run op hun huidige commit opnieuw aan. De controle leest de actuele PR-tekst en de issuegegevens. Ontbrekende, onbevoegde of dubbele registraties blokkeren de controle. Een beheerder kan een onbevoegd gezet label verwijderen en opnieuw toekennen. Een repositorybrede hernoeming of verwijdering van een registratielabel hercontroleert alle open PR's met een werkpakket.

De eerdere koppelingen in `config/linear_github_sync.v1.json` blijven bij de overgang leesbaar. De PR leest de historische lijst op de basiscommit. Na invoering van een label op een bestaande opdracht bepaalt de registratie op het issue de koppeling. Verwijderen van het label laat de opdracht ongekoppeld. De synchronisatie leest de registratie nogmaals vlak vóór een gewijzigde Linear-comment.

De hercontrole slaat kleur- en beschrijvingswijzigingen aan labels over. Ze wacht maximaal zes minuten op een herstartbare run, met tussenpozen van 10, 20 en daarna 30 seconden. Een geslaagde handoff die aantoonbaar ná het aanmaken van de sync-run begon, volstaat ook bij herhaalde levering. Bij gelijke tijdstempels volgt uit voorzorg een herstart. Een nieuwere mislukte controle, ontbrekend bewijs of een API-fout vraagt om controle van de registratie en een bewerking van de PR-beschrijving.

Een herstart gebruikt de workflowversie van de oorspronkelijke run. Voor een PR die vóór invoering openstond, of als GitHub de run niet meer kan herstarten, bewerkt de beheerder uitsluitend de PR-beschrijving. GitHub maakt dan via `pull_request.edited` een nieuwe handoff-run op dezelfde head. De volledige suite volgt de eigen triggers in `ci.yml`. Het uitvoeren van Actions en het publiceren van de nieuwe uitslag zijn asynchroon.

Gebruik het compacte PR-blok uit de canonieke
[handoff-afspraken](linear-github-handoff.md). Een repositorycollaborator kan een
nieuwe expliciete overdracht ook als GitHub-issuecomment vastleggen; de nieuwste
geldige collaboratorcomment gaat vóór een oudere PR-overdracht. Losse comments
van onbekende publieke deelnemers bepalen geen volgende stap. Historische
machineblokken met een oude head zijn geen actuele voltooiingsbeslissing.

De [geplande directe koppeling](linear-github-handoff.md#overgang-naar-een-directe-pr-koppeling) valideert straks het Linear-werkitem en project. Die route vereist eerst een aparte, getoetste wijziging van de automatische controle.

## Veiligheid en herstel

De privileged job checkt **uitsluitend main** uit en voert geen code van een PR
uit. PR-gebeurtenissen gebruiken `pull_request`, omdat GitHub
`pull_request_target` op publieke repo's standaard blokkeert. Alleen PR's uit
deze repository vragen de sync aan; die job checkt niets uit. Eventtekst wordt niet in shellcommando's
geïnterpoleerd. De PR-testjob krijgt geen Linear-secret. De integratie volgt geen
HTTP-redirects met autorisatieheaders en toont geen ruwe API-foutbody's.

Eén Actions-concurrencygroep serialiseert eigen runs. Externe schrijvers kunnen
nog tegelijk werken; de worker herleest vóór iedere wijziging en stopt bij
zichtbaar conflict. Er is geen atomische compare-and-swap of cross-service
transactie. Een wissel van Linear-integratie-identiteit vereist beoordeling van
het eigendom van bestaande synchronisatiecomments; die worden niet stil gekaapt.

Bij falen: bekijk het veilige foutbericht en het bron-/doelissue, herstel
toegang of mapping, en voer opnieuw uit. Bij meerdere eigen markers: bepaal
handmatig de geldige comment, verwijder alleen het bewezen duplicaat en herhaal.
Nooit productiesleutels resetten of werkpakketten sluiten om een job groen te maken.

Terugdraaien: schakel deze workflow uit in Actions of revert de implementatie
via normale review. Een revert wijzigt geen productiedata of werkpakketstatus.
Bestaande comments zijn historische projecties en kunnen zichtbaar blijven;
verwijder geen menselijk werk of handoffs. Hervat alleen een tijdelijke controle
wanneer die toegang en werking opnieuw zijn aangetoond.

## Bewijsgrens bij oplevering

De lokale tests gebruiken gesimuleerde GitHub-/Linear-transporten en controleren
de werkelijke mutatiesurface, paginering, idempotentie en afwijzing. Zij bewijzen
geen live Linear-API-autorisatie of draaiende GitHub-scheduler. De uitvoering met
de echte sleutel, teruggelezen comments en tweede nulwijzigingsrun is nog vereist.
