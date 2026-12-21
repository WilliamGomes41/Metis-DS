# MET-365 · Behoud de fout bij verlies van een sessieslot

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no
Promise: Bij verlies van de verbinding blijft de oorspronkelijke bewerkingsfout zichtbaar. Een afzonderlijke ontgrendelfout bereikt de aanroeper.
Proof: [PostgreSQL-proeven](../../tests/test_postgres_session_locks.py) · [registratie #1643](https://github.com/WilliamGomes41/Metis-DS/issues/1643) · [MET-365](https://linear.app/metis-phoenix/issue/MET-365)

## Eigenaarschap en herstel

Bij een gesloten verbinding overschreef de SQL-opdracht in beide finally-blokken de fout van de bewerking. Beide paden krijgen een eigen PostgreSQL-sessie. Bij succes ontgrendelt de sessie expliciet. Bij een fout sluit de sessie en geeft PostgreSQL het slot vrij zonder een tweede opdracht van de applicatie.

* Het kwaliteitsrapport gebruikt de eerste vijftien hexadecimale tekens van het berekenings-ID. De bestaande korte statustransacties blijven intact. Na een onderbreking herkent de volgende aanroep een lopende poging als onderbroken. Een beschikbaar rapport wordt hergebruikt.
* De navigatie van een bestaande bron gebruikt dezelfde afleiding op het navigatie-ID van de extractie. De index en het bronvenster blijven één transactie. Na terugdraaien mag een volgende aanroep dezelfde bron opnieuw indexeren. De oorspronkelijke extractie blijft ongewijzigd.
* Beide sleutels houden hun bestaande waarde voor gelijktijdige versies. Entra en accountbeëindiging delen bewust transactieslot 734821095. Dat slot valt buiten deze wijziging.

De proeven controleren de primaire fout met open en verbroken verbinding, een zelfstandige ontgrendelfout, de zichtbaarheid van de bestaande sleutels vanuit een tweede sessie en herhaling zonder dubbele berekening of beschadigd bronvenster.
