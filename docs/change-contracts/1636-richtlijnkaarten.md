# MET-314 · Eén ingang voor nieuwe richtlijnkaarten

Change class: B
Promise: Nieuwe richtlijnannotaties volgen uitsluitend de drie centrale vragen op de bestaande kaart, terwijl eerder vastgelegde kennis bruikbaar blijft.
Proof: Toon na verwijdering voor alle drie de typen dezelfde brongebonden uitkomst als na PR 6 en bewijs dat oude kaarten met hun oorspronkelijke betekenis heropenen.
Touches lifecycle invariants: no
Rewrite risk: none

## Besluit op basis van aec4917d

De annotator kiest de vraag vóór de uitspraak. De editor beheert de lokale selectie. De server leest het profiel van de bron en het type van de opgeslagen kaart. Alleen de bestaande opslagopdracht mag na autorisatie en controle van de bron een revisie toevoegen. De materialisatie, review en publicatie blijven ongewijzigd.

| Onderdeel | Aanroeper en eigenaar | Besluit en toets |
|---|---|---|
| Keuze na selectie | `QUESTION_ROW` en de editor laden de kaart. `human_annotation_v1.save` bewaart de selectie. | Verwijderd voor nieuwe richtlijnen. Test oude invoer tegen een leeg en bestaand dossier en open oude kaarten opnieuw. |
| Betekenis en toepassing | De editor vraagt suggesties via `read_card`. De server leest de vastgelegde bron en revisie. | Brede opdrachten verwijderd voor richtlijnen. Behouden voor andere profielen. Toets ontbrekende en verkeerde vragen, fouten en herhaling zonder brede modeloproep. |
| Onderbouwing | Het selectiemenu kiest functies. `checked_tasks` bewaakt rol en betekenis. | Onderscheid K08, K09 en K10 bij nieuwe onderbouwing. Heropen een bestaand bewijs zonder achteraf een functie te verzinnen. |
| Documentcontext en gedeelde passages | De versiecontroles in `validate_links` en `annotation_sharing_v1` controleren de gekozen bron en de geraakte kaarten. | Dubbele invoer al vervangen bij MET-308 en MET-313. Behoud plaatselijke specificatie, afwijzing en ontkoppeling. Herhaal de proef met A, B en C. |
| Typen en scoreduiding | De bronvelden, bouw, review en uitlevering lezen de bestaande taxonomie. | Behouden voor eerdere versies, andere profielen en beoordeling. MET-309–312 plaatsten de drie vragen en afzonderlijke taken op de kaart. De beperking bij een verkeerd ingelezen scorekop blijft bestaan. |

## Opslag en tegenproef

Dezelfde transactie vergelijkt de actuele kop, generatie en objectversie met de opdracht. Na een geldige wijziging horen de nieuwe versie, kop, generatie en ontvangstbevestiging bij elkaar. Herhaling van een geaccepteerde opdracht levert hetzelfde antwoord. Een verlopen of ongeldige invoer mag ook na herstart geen van deze gegevens veranderen. Controleer dat via het antwoord en de opgeslagen toestand. Bewaar eerdere bronbindingen, toegestane correcties en de controle op gelijktijdige wijzigingen. Geen migratie, nieuw opslagformaat of nieuwe publicatieregel.

Vergelijk de browserbediening en beelden met MET-313 en herhaal de bron-, bouw- en herhaalproeven voor de drie vragen. Het bewijs per criterium hoort bij de geteste commit in de PR.
