# Productieconsole herstellen met Microsoft Entra

## Waar de console start

De container en de oude ZIP-installatie gebruiken `scripts/azure_console_startup.sh`
en Gunicorn met `src.console_asgi:app`. Elke worker controleert de configuratie in
`build_app` vóór het openen van de opslag en vóór bootstrap. De CLI gebruikt
dezelfde opstart voor `serve-console` en `console-account`. Rechtstreekse
route-installatie via `create_console_app` controleert de configuratie bij
`install_entra`. Alleen `compose_console` bouwt een kernel zonder HTTP-routes
of bootstrap voor interne hulpmiddelen.

App Service levert `WEBSITE_SITE_NAME`. De productiesite `vvn-metis-console`
vereist `METIS_CONSOLE_AUTH=entra`. De enige toegestane Azure-testsite is
`vvn-metis-console-test`. Eventuele `METIS_DEPLOY_ENVIRONMENT` en
`METIS_DEPLOY_IDENTITY` moeten overeenkomen met de site. De deploymentjob
gebruikt deze variabelen zelf. De runtime vereist geen kopie van de jobidentiteit.
Zonder site blokkeert het Azure-startscript. Ook directe aanroepen met een
Azure-instantie of hostnaam vereisen de site.

Kies uitsluitend in een goedgekeurde ontwikkel- of testomgeving buiten Azure
expliciet `METIS_DEPLOY_ENVIRONMENT=development` of `test` en
`METIS_CONSOLE_AUTH=local`. De Azure-testsite staat een expliciete lokale
modus toe. Een meegeleverde `WEBSITE_HOSTNAME` moet daarbij de standaard
App Service-hostnaam van de testsite zijn, eventueel met unieke regiosuffix. Gebruik daar een geïsoleerde testdatabase. Geef ontwikkelprocessen
geen productiegegevens, productierechten of productieverbindingsgegevens.

## Vóór iedere uitrol

1. Bevestig doelapp, actieve SHA, rollbackpunt en goedgekeurde versie van de
   werkende Entra-instellingen in het beveiligde beheersysteem. Gebruik
   [stap 1.2 van het releaserunbook](AZURE_RELEASE_RUNBOOK.md) met de actuele
   instellingen via stdin en shell tracing uit. De ZIP-workflow controleert
   bovendien de beoogde publieke origin tegen de huidige waarde vóór mutaties.
   Stop bij een leesfout, afwijking of `production_entra_settings_invalid`.
2. Controleer volgens [de aanmeldhandleiding](ENTRA_SIGN_IN.md) de HTTPS-origin
   en geregistreerde callback, tenant, client, geldigheid en resolutie van de
   secret, accountkoppelingen en blokkeringen. De offline controle ziet alleen
   de configuratievorm. Een Key Vault-verwijzing bewijst geen werkende resolutie.
   Leg tijdstip, doel, SHA, uitslag en eventuele vaste foutcode vast. Deel geen
   exports, cookies, tokens, sleutels, wachtwoorden, callback-URL's of koppelingen.
3. Vraag de afzonderlijke toestemming voor de betreffende wijziging volgens het
   [deploymentprotocol](agents/deployment-protocol.md).

## Bij uitval of een mislukte wissel

Houd de console gesloten bij configuratiefouten. Herstel Entra of PostgreSQL
bij een storing. Schakel geen lokale aanmelding in. Herstel na toestemming de
laatste gecontroleerde Entra-instellingen inclusief bijbehorende secretversie
en publieke origin. Controleer opnieuw vóór herstart. Gebruik zo nodig na
apart akkoord het vastgelegde rollbackpunt met Entra ingeschakeld. Laat geen
worker met lokale aanmelding naast een Entra-worker draaien.

Herstel voor een configuratiefout geen database. Gebruik bij noodzakelijk
gegevensherstel de [workflowherstelprocedure](RUNTIME_DATA_RECOVERY.md) offline.
Herstel documenten en kennisobjecten samen. Bewijs de integriteit van zowel
de publicaties als de workflow voordat de console weer opengaat. Controleer
koppelingen, blokkeringen, historische accounts en reviewer-ID's opnieuw.
Herstel geen aanmeldflows of sessiemarkers. Vereis na gegevensherstel een
verse Microsoft-aanmelding.

Controleer na herstart de verwachte SHA en test Microsoft-aanmelding met een
toegewezen en een geweigerde gebruiker. Controleer rollen, blokkeringen en
historische beoordelingen. Bevestig dat lokale wachtwoorden en oude lokale
cookies geen toegang geven. Houd bij afwijkingen de toegang gesloten en
registreer de mislukte stap zonder persoonsgegevens.
