# Metis-weergave en Windows-doorkijk

Change class: B
Promise: gebruikers kiezen een leesbaar Matglas-thema in de webconsole. In de optionele Windows-app kunnen ze het venster erachter door de open delen van Metis zien.
Proof: de Chromium-proef doorloopt de themakeuze op desktop en mobiel, herladen, toetsenbordbediening en het mobiele menu. De desktopproef vergelijkt de zichtbare achtergrond met de stand waarin doorkijk uit staat.
Touches lifecycle invariants: no
Rewrite risk: none

De webconsole bewaart Licht, Donker of Matglas in de bestaande browservoorkeur. Matglas gebruikt een eigen pagina-achtergrond. **Bureaublad tonen** in de desktopclient schakelt de transparante zones van het venster. Formulieren en leesvlakken behouden een effen achtergrond.

De Windows-client opent het ingestelde Metis-adres. Aanmelding, rechten en werkgegevens blijven bij de bestaande Metis-server. De client bewaart het adres lokaal en gebruikt een eigen browserprofiel.

## Verificatie

- De gerichte suite op de actuele basis doorloopt Chromium met realistische pagina's op 320, 390, 1360 en 1440 pixels en gebruikt een geïsoleerde PostgreSQL-testdatabase.
- De proef in een Linux-desktopsessie toont echte doorkijk naar een apart achtergrondvenster en controleert aanmelden, navigeren en een bewerkbaar formulier.
- Venstercompositie onder Windows en organisatorische aanmelding op het doelplatform vragen nog acceptatie.

De [instructies voor de Windows-client](../../desktop/windows/README.md) beschrijven het gebruik en de verpakking. Het werkpakket blijft open voor de acceptatie op het doelplatform.
