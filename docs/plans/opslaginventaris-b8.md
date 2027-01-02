# B8 · Controle van document- en taakopslag op 1/1

Sinds [schema 052](../../db/migrations/052_operational_document_triggers.sql) is 1/1
de enige ondersteunde combinatie. De eerste versie hoort bij het document en
de tweede bij de verwerking. De inventaris telt alle snapshots, inclusief
historische versies. Afwijkende versies blijven zichtbaar en blokkeren de
controle. Voor zulke documenten worden geen oude pogingen uitgelezen.
Een waarde `null` in de matrix voor lopende pogingen betekent dat de stand
onbekend is. Dat is geen bewijs dat alle taken zijn gestopt.

## Alleen-lezen meting door de beheerder

Gebruik een reeds goedgekeurde PostgreSQL-verbinding met uitsluitend leesrechten
en zicht op alle rijen. Controleer de bestemming onafhankelijk. De parameter
is een omgevingslabel en selecteert geen database. Gebruik een lokaal
ingerichte libpq-service en deel geen verbindingsgegevens.

```sh
python scripts/storage_inventory.py --environment production
```

Herhaal op een geïsoleerd hersteld exemplaar met `--environment restore`.
De [meting](../../scripts/storage_inventory.py) gebruikt één alleen-lezen
transactie met een vaste momentopname en een limiet van 60 seconden per query.
Bij rijfilters moet de telling falen. Leg omgeving, meettijd met tijdzone,
scriptcommit, totaal, beide verdelingen en de twee matrices vast in het
beveiligde beheerbewijs. Rijen zijn documentversies, kolommen verwerkingsversies.
Vergelijk het onafhankelijke totaal met beide verdelingen en de som van alle
documentcellen. De tweede matrix telt lopende pogingen, ook zonder vervaldatum,
en sluit verlopen pogingen uit. Eén document kan meerdere pogingen hebben.
Gebruik bij ontbrekende invoer of onbekende combinaties geen taakstand als bewijs.

Exit 1 betekent dat de meting is mislukt. Exit 2 meldt blokkades, waaronder
een lege populatie, afwijkende totalen, ontbrekende invoer, actieve pogingen
of rijen buiten de doellayout. Exit 0 bevestigt alleen de geteste voorwaarden
in deze momentopname. Ook dan blijven onderstaande controles verplicht.

## Herstel controleren

1. Controleer of alle actieve instanties 1/1 ondersteunen.
2. Vergelijk op een geïsoleerde kopie de aantallen en de herstelde invoer,
   inclusief bronbestanden, archieven, annotaties en publicatiehistorie.
3. Controleer dat een hervatte verwerking geen werk dubbel uitvoert.
   Een verlopen lease telt niet als actief in de inventaris. De afzonderlijke
   rollbackcontrole blokkeert elke opgeslagen status `running`, ook na verloop.
4. Stop bij ontbrekende invoer of afwijkende versies. Gebruik voor herstel
   een compatibele 1/1-kopie. Opnieuw uploaden van vervangbare testdata
   herstelt geen reviewhistorie.
