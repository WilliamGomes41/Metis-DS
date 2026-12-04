# Mijn werk tijdens een storing

- Change class: B
- Rewrite risk: none
- Touches lifecycle invariants: no

## Belofte

De kaart Vraagt jouw aandacht blijft staan als er geen taken zijn. Een werkplek waarvan gegevens ontbreken toont een eigen herstelactie. Bij een mislukte statusaanvraag blijft de laatst getoonde stand zichtbaar, ook tijdens hervatten na de terugknop. Naast Mijn werk staat sinds wanneer de laatste geslaagde verversing dateert en de knop Opnieuw proberen.

## Besluiten (GO projectlead, datum)

De projectlead gaf op 4 december 2026 GO voor implementatie van [GitHub #1272](https://github.com/WilliamGomes41/Metis-DS/issues/1272). Het issue kreeg het label `ready-for-agent` en is gekoppeld aan MET-188.

## Bewijs

Chromium toetst een lege kaart, een deels geladen dashboard, een mislukte statusaanvraag, hervatten met een wachtende aanvraag en herstel via de knop. De bestaande sessiecontrole toont dat een bevestigde verlopen sessie de tellers en taken wist.
