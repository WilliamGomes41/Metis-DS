# Annoteren tijdens voorbereiding van een andere bron

Change class: B
Rewrite risk: none
Touches lifecycle invariants: no
Promise: de annotatiepagina van een tweede gebruiker wordt eerder bedienbaar tijdens de voorbereiding van een lange tekstbron.
Proof: dezelfde twee gebruikers in Chromium en PostgreSQL openen twee verschillende documenten. De eerste laat de worker een HTML-bron met 6.000 alinea’s voorbereiden, de tweede heropent een document met 24 annotaties en 25 gevormde objecten. Meet klik tot bedienbare editor bij rust en bij aantoonbare overlap.

## Uitvoering

De bestaande worker roept bij bronvoorbereiding de reconstructie van bronblokken aan. Deze reconstructie beslist of tekst aan een volgend fragment gekoppeld mag worden. Een afsluitend leesteken volgens de bestaande zinsgrensfunctie beslist al dat een koppeling onmogelijk is en de zin gesloten is. De reconstructie toetst die voorwaarde eerst. Bij een open zin blijven de controles op onder meer koppen en sectiegrenzen van toepassing.

De bestaande bronweergave bepaalt de exacte posities in de ruwe tekst. Voor een niet-lege tekst die gewone, enkelvoudige spaties gebruikt, waarvan de witruimte al genormaliseerd is en die geen zachte afbreektekens of uitsluitingen bevat, beslaat de afbeelding precies één interval. De posities gebruiken dezelfde Unicode-codepunten als de bestaande weergave.

## Toets en terugval

Vergelijk de complete reconstructie inclusief bron-ID’s, geselecteerde tekst en ruwe posities op dezelfde invoer. Controleer afzonderlijk open en gesloten zinnen, fragmentovergangen, meervoudige en bijzondere witruimte, afbreking en uitsluitingen. De regressieproef telt onnodige classificatie voor afgesloten zinnen. Meet de interactieve tijd afzonderlijk van deze deterministische controles. De wijziging gebruikt de bestaande opslag, claims en versiecontracten. De vorige applicatieversie kan bestaande en nieuwe bronrecords blijven gebruiken.
