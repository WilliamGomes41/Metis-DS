# Schrijfslot bij broncontext bevestigen in Review

Bij het bevestigen van broncontext moet Review weten welke kennisobjecten op dit moment naar de bron verwijzen. Een verwijzing uit een oudere revisie telt alleen mee als de actuele revisie de verwijzing ook bevat. De bestaande schaalproef staat maximaal 250 ms toe binnen het schrijfslot en 3 seconden voor de hele opdracht. Change class B. Rewrite risk: none. [Opdracht #1241](https://github.com/WilliamGomes41/Metis-DS/issues/1241)

## Incident en herstel

Op `e29c3c8a` hield bronbevestiging het schrijfslot 407,3 ms vast bij 1.500 revisies, 24 andere documenten, 1.000 auditregels en 1.000 koppelingen. De volledige opdracht duurde 432,4 ms. De CI-log bevat geen uitsplitsing binnen het slot. [Oorspronkelijke CI-run](https://github.com/WilliamGomes41/Metis-DS/actions/runs/46838063196/job/143311831281)

Een lokaal PostgreSQL-uitvoeringsplan op dezelfde schaalproef liet 1.494 bepalingen van de actuele positie zien voor één kennisobject. De opvraag groepeert nu de treffers op document en object en vergelijkt de hoogste passende positie eenmaal met de actuele positie. In de tweede zoekronde laat Review de al onderzochte objectidentiteiten weg. De bestaande transactie en de afgeleide verwijssleutels blijven de actuele gegevens leveren. De hoeveelheid indexgegevens voor overeenkomende oude verwijzingen kan nog groeien.

## Bewijs

De regressieproef bewaart 1.500 passende revisies voor twee objecten en verwijdert de koppeling uit de nieuwste revisie van één object. De echte opvraag vindt uitsluitend het andere object. PostgreSQL telde vóór de wijziging 1.501 gestarte scans en daarna 3 in dezelfde proef. De aanvullende proef controleert dat een naburige voorwaarde zonder expliciete koppeling nog steeds meetelt bij de toelating.

De bestaande tijdproef meet de echte bevestiging na het openen van de Reviewpagina. Ze controleert dat herextractie en het inlezen van de volledige objectgeschiedenis uitblijven, de andere documenten hun koppelingen behouden en de oude beoordeling van het gewijzigde object vervalt. De tijd op de GitHub-runner en de responstijd in productie zijn afzonderlijke metingen.

Een aanvullende lokale proef verhoogde alleen het aantal revisies naar 15.000. Vóór de wijziging brak PostgreSQL dezelfde zoekopdracht tijdens het openen van de Reviewpagina af wegens een statement-time-out. De pagina gaf HTTP 400. Na de wijziging opende de pagina en slaagde de hele proef. Het schrijfslot bleef 97,6 ms bezet bij 15.000 revisies en 85,3 ms bij dezelfde revisies plus de onafhankelijke documenten, auditregels en koppelingen. Dit is één voor- en nameting op PostgreSQL 17.11.

## Databaseverbindingen tijdens bevestiging

Bij tien herhalingen op de eerste reparatie (`cd404878`) was de slotduur één keer 271,8 ms voor 1.500 revisies. Bij die uitvoering had de voorafgaande Reviewpagina 1.494 ms nodig, waarvan 508 ms voor zes databaseverbindingen. Een afzonderlijke meting liet zien dat de bevestiging zelf drie verbindingen opende met het schrijfslot bezet. Eén was voor de workflowtransactie en twee waren voor de actuele publicatiestatus. De timing van elke verbinding tijdens de overschrijding is onbekend.

Voor bronopdrachten met een opdracht-ID en herhaalcontrole opent de workflowverbinding vóór het schrijfslot. De transactie begint na het verkrijgen van het slot en commit voordat het vrijkomt. De publicatiecontrole bij broncontext bevestigen gebruikt de eigen verbinding van de canonieke opslag opnieuw. Iedere controle leest de publicatie opnieuw in een eigen transactie. Een wachtende bevestiging kan beide databasesessies open hebben. Beide worden bij het verlaten van de opdracht gesloten.

De regressieproef controleert op de echte bronbevestiging dat geen nieuwe databaseverbinding opent terwijl het slot bezet is. Een tweede proef publiceert via een onafhankelijke sessie tussen twee controles, verifieert dat de tweede controle de publicatie ziet en dat een afgebroken opdracht de verbinding sluit.

De bestaande concurrentieproef volgt een individuele beoordeling en een groepsbeoordeling tot in PostgreSQL. Hij controleert welke sessie op het slot wacht en dat één beoordeling wint. Deze opdrachten gebruiken hun oorspronkelijke transactie-ingang. [Concurrentieproef die de te brede toepassing signaleerde](https://github.com/WilliamGomes41/Metis-DS/actions/runs/46865389991/job/143405994020)
