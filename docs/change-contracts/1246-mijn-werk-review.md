# Review en Vorming op Mijn werk

Change class: B  
Rewrite risk: none  
Touches lifecycle invariants: no

## Belofte

Mijn werk toont voor reviewers het aantal kennisobjecten met een open reviewplicht binnen hun persoonlijke Review-werkvoorraad. De tegel opent Review. Vraagt jouw aandacht toont alleen de eerstvolgende beschikbare actie per zichtbare bron en werkplek, inclusief titel en bronversie.

## Compositie

```mermaid
flowchart LR
  Page["Mijn werk en verversingsroute"] --> Review["Persoonlijke Review-werkvoorraad"]
  Page --> Formation["Geautoriseerde Vorming-documentlijst"]
  Review --> Duties["Open reviewplicht en bestaande persoonsroute"]
  Formation --> Source["Bestaande annotatie- en hervatvoorwaarden"]
```

De Review-werkvoorraad begrenst de zichtbaarheid op toegewezen werkrevisies. De plichtprojectie telt één actueel kennisobject per werkrevisie, ook als na de eerste beoordeling een tweede opent. De bestaande persoonsroute bepaalt wie kan handelen. De teller sluit gesloten revisies uit. Beslisroutes kunnen een persoonlijke actie opleveren als de bestaande Review-werkplek die aanbiedt.

Vorming gebruikt de bestaande geautoriseerde documentlijst. Relevante taken omvatten het openen van een ontvangen bron, annoteren, afronden van een opgeslagen aanpassing en beschikbaar herstel. De doelroute ontvangt de vastgelegde bronrevisie als `document`. De werkplekken controleren daar de actuele bevoegdheid en werktoestand opnieuw. De bestaande mutatieroutes binden handelingen aan de actuele revisie of objectversie.

De weergave en de achtergrondverversing van slice 1 gebruiken dezelfde leesbewerking. Een leesfout wordt zichtbaar bij het geraakte onderdeel. Vraagt jouw aandacht verdwijnt als er geen taken zijn. Sessie- of toegangsverlies wist eerder getoonde gegevens bij de volgende controle.

## Bewijs

De native PostgreSQL-proef voert eerste en tweede review uit met twee toegewezen accounts, toont het gelijke totaal tijdens de overdracht en controleert de persoonlijke actie, afgesloten plicht, oude link en herbouw na correctie. Een tweede proef opent een beslisboom via Vorming en controleert de afscherming voor een niet-toegewezen reviewer. In Chromium blijft één Mijn werk-pagina open terwijl een tweede sessie een kennisobject goedkeurt. De teller en de takenlijst volgen die beoordeling.
