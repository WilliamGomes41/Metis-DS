# Actieve publicaties op Mijn werk

Change class: B  
Rewrite risk: none  
Touches lifecycle invariants: no

## Belofte

Iedere aangemelde gebruiker ziet het aantal kennisobjecten dat nu actief gepubliceerd is. De tegel opent het bijbehorende leesoverzicht per release. Publiceerders krijgen een taak voor elke open werkrevisie die door de bestaande gereedheidscontrole komt.

## Compositie

```mermaid
flowchart LR
  Dashboard["Mijn werk en verversingsroute"] --> Catalogus["Actief publicatieoverzicht"]
  Overzicht["Actieve publicaties"] --> Catalogus
  Catalogus --> Register["Bestaande actieve versies uit het publicatieregister"]
  Dashboard -->|Publisher| Taken["Gereedheidscontrole voor open werkrevisies"]
  Taken --> Publiceren["Bestaande publicatiepagina en bevestiging"]
```

Het overzicht groepeert de bestaande PostgreSQL-view `published_knowledge_objects` via de exact gekoppelde bronversie en release. De teller telt dezelfde groepen op. De query bevat alleen metadata. De koppeling met Documenten voegt een titel en bronversie toe wanneer die beschikbaar zijn. Bij opvolging verdwijnt de oude release uit dezelfde actieve set. Een mislukte transactie voegt niets toe. Intrekking verwijdert de release uit de telling en het overzicht.

Publicatietaken gebruiken de bestaande compacte documentkaarten en canonieke releasehistorie. Revisies die nog voor review geblokkeerd zijn of al een release hebben, vallen af vóór de gereedheidscontrole. De overige open revisies doorlopen `consider_publish` voor de aangemelde publiceerder. De taak opent de exacte revisie met `/publish?document=…`. De bestaande opdracht controleert op dat moment alle rechten, actuele voorwaarden en expliciete bevestiging. Het bestaande Publicatieoverzicht behoudt zijn compacte leesgedrag.

De teller en taken worden op dezelfde manier ververst als de vorige dashboardonderdelen. Een onbeschikbaar register levert een melding op. Het dashboard toont dan geen lege telling. Leesfouten bij gereedheid onderdrukken de betreffende actie en worden vermeld in het takenblok. De dashboardlezers schrijven geen toestand.

## Bewijs

De native PostgreSQL-proef voert review, publicatie, opvolging en intrekking uit. De proef controleert taaktoegang, verplichte bevestiging, een mislukte registerwrite, een onbeschikbaar register en de actieve set na elke overgang. Chromium houdt Mijn werk open in een lezerssessie terwijl een tweede sessie dezelfde werkrevisie via de reguliere route publiceert. De vernieuwde teller komt overeen met het actieve overzicht.
