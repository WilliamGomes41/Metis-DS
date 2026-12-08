# Nieuwe circulaire imports blokkeren

Change class: C
Rewrite risk: none
Promise: De bestaande testsuite signaleert nieuwe en vervallen gerichte moduleparen op importcycli in src. Een PR kan de uitzonderingslijst uitsluitend verkleinen.
Proof: Kleine Python-pakketten toetsen imports op module-, klasse- en functieniveau, typen, dynamische laders en onleesbare broncode. De suite toetst de werkelijke bronboom en vergelijkt de lijst met de Git-basis uit het PR- of push-event. Bij de eerste invoering berekent ze de uitgangssituatie uit de bronbestanden op die basis.
Touches lifecycle invariants: no

De sleutel is het gerichte paar modules. Letterlijke imports in functies tellen mee. Een import van buiten een pakket telt ook de initialisatie van het bovenliggende pakket mee. Het uitsluitend voor typecontrole uitgevoerde pad van een herkende typing.TYPE_CHECKING-voorwaarde valt buiten de meting. Bij onzekere naamgeving telt de controle de import mee. Dynamisch berekende modulenamen vallen buiten deze statische meting.

De lokale controle is `python scripts/check_import_cycles.py --base origin/main`. Met `--print-allowlist` schrijft het script de gesorteerde actuele inventaris naar stdout. De PR die een kring doorbreekt verwijdert de vervallen paren uit het manifest.
