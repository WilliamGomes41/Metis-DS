# Review wacht op herbouw van geraakte kennisobjecten

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no

## Aanleiding en belofte

Na een opgeslagen annotatiecorrectie vervalt de beoordeling van geraakte
kennisobjecten. Mijn werk bood de oude objectversie opnieuw aan in Review,
terwijl PostgreSQL haar goedkeuring al weigerde. Tot de herbouw biedt Review
alleen kennisobjecten aan die buiten de open correctie vallen. De teller en de
persoonlijke taken gebruiken dezelfde selectie. De koppen en uitleg in Mijn
werk, Review en de hulppagina beschrijven de individuele en de groepsroute.

## Leespaden en bewijs

De bestaande PostgreSQL-functie `workflow.annotation_pending_objects` bepaalt
welke objecten op herbouw wachten. De Review-lezers halen die ID’s per groep
bronversies tegelijk op, samen met de actuele objecten en beoordelingen.
De ID’s begrenzen de persoonlijke taakprojectie, keuzelijst en navigatie.
De oude kaart blijft raadpleegbaar met de melding ‘Wacht op herbouw in Vorming’.
PostgreSQL bewaakt de goedkeuring onder de bestaande schrijfgrens.

De wijziging is alleen-lezen. De bestaande correctie, herbouw, objectversies,
bevoegdheden en publicatievoorwaarden blijven bij hun huidige eigenaren.
De PostgreSQL-proef gebruikt twee open kennisobjecten in dezelfde bronversie.
Na de correctie verdwijnt het geraakte object uit de teller en de Review-lijsten.
Na herbouw staat dezelfde identiteit met een nieuwe objectversie terug in Review.
Het andere kennisobject blijft gedurende de proef beoordeelbaar. De proef draait
met de gewone en de compacte Review-lezer.
