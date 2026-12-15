# MET-302 · Bewijs voor verplaatste Python-code

De ontwikkelaar voert vóór elke push de selectie uit volgens AGENTS.md.
De verplichte CI-job `test` verifieert onafhankelijk de uitvoering van de
selectie in GitHub. CI kan niet aantonen dat iemand het lokale commando draaide.

## Reikwijdte

CI controleert de beide ouders van de geteste mergecommit tegen de basis en
head uit het PR-event. De bestandsboom moet gelijk zijn aan de head. Verschilt
die, werk dan de branch bij en controleer de nieuwe commit.

De vergelijking omvat gewijzigde Python-bestanden. Verwijderde of verplaatste
functies en klassen, vervallen bindingen uit `src` en verschillen in statische
imports tellen mee. De volgorde en omsluitende tak van imports tellen ook mee.
Een wijziging in alleen documentatie valt erbuiten. De scan bewijst geen
gedrag van dynamische imports of gegenereerde namen. Test die routes apart.

De selectie gebruikt `check_move_tests.select` van de PR-basis, met dezelfde
invoer als lokaal. De controle zelf komt eveneens van de basis zodra die
haar bevat. Een import zonder geselecteerd testbestand vereist een gerichte
regressietest in de PR, ook als het lokale commando daarvoor nog nul teruggeeft.

## Bewijs en kosten

De bestaande suitevergelijking valideert de verzameling, identiteiten en
JUnit-uitkomsten op de geteste mergecommit. Ieder geselecteerd bestand moet
voorkomen en alle geselecteerde gevallen moeten slagen. Een skip telt alleen
als uitgevoerd als exact dezelfde klasse en testnaam inclusief parameters
slagen in de aparte Chromium-job van dezelfde run. Een ontbrekend of mislukt
resultaat blokkeert de verplichte testchecks.

Bij de lokale proef op 8ee2dfcf tegen 131685bb gebruikten we een tijdelijke
mergecommit en een synthetisch rapport met tien groepen, 9.572 unieke
testnamen uit run 49610291009 en de 17 nieuwe controles. Drie uitvoeringen
van de controle duurden 5,197, 8,394 en 12,269 seconden. De mediaan bedraagt
0,140 lokale procesminuten verstreken tijd. Dit is een kostenproef, geen
uitvoeringsbewijs voor die 9.589 tests of meting op een GitHub-runner.

Voor de nameting bij MET-273 geeft de regel `Move proof elapsed` de duur
in de afsluitende job. Deel de seconden door 60 voor de extra runnerminuten
van die controle. Vermeld afzonderlijk de totale tijd van push tot groen.
De controle start geen nieuwe job of tweede testsuite.
