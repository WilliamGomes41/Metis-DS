# Metis voor Windows

1. Pak de draagbare Windows x64-zip helemaal uit.
2. Open `Metis.exe` en vul het adres in dat je gewoonlijk in de browser gebruikt voor Metis.
3. Meld je aan. Gebruik **Bureaublad tonen** in de bovenste balk om de doorzichtige ruimte tussen de werkvlakken aan of uit te zetten. Sleep het venster bij de bovenste balk.

Het venster gebruikt een vaste grootte op basis van de beschikbare ruimte bij het openen. Werkpanelen, formulieren en tekst op de startpagina hebben een effen achtergrond. Metis respecteert de systeemvoorkeur voor minder transparantie wanneer Chromium die aanbiedt.

## Ontwikkeling

`npm install` en `npx --no-install electron .` vanuit deze map starten de desktopapp. Voor de draagbare uitgave gebruik je de officiële Electron Windows x64-distributie op de versie uit `package.json`. Controleer het archief met de SHA-256 uit de bijbehorende release, kopieer `package.json`, de scripts en de HTML- en CSS-bestanden uit deze map naar `resources/app` en hernoem `electron.exe` naar `Metis.exe`. Verpak vervolgens de volledige distributiemap als zip.

De Metis-server beheert aanmelding, rechten en werkgegevens. De desktopapp bewaart het gekozen adres lokaal. Het Metis-tabblad heeft een eigen browserprofiel en ontvangt geen toegang tot de desktopcommando's.

De desktopapp gebruikt een transparant Electron-venster met een ingebedde Metis-weergave. Een Windows-specifieke client met WebView2 zou kunnen aansluiten op een geïnstalleerde Edge-runtime en vraagt om een eigen Windows-build. De Electron-uitgave kan worden verpakt vanaf Linux en gebruikt dezelfde Metis-webinterface, met een kleine lokale stijlwijziging voor de transparante gebieden.
