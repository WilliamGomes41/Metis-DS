# Actuele documentgegevens en expliciete verwerkingsinputs

De bestaande documentaggregate houdt identiteit, scalars, revisie, objectgeneratie,
bron- en proofpins en de documentlock. De compacte zijrij is dezelfde aggregate,
geen aparte workflow- of afsluitautoriteit.

```mermaid
flowchart TD
    START[Start na aanmelden] -->|researcher| V[Vorming]
    START -->|reviewer| R[Review]
    START -->|alleen publisher| PUB[Publicatie]
    V -->|richtlijn| A[Inhoudsopgave en annotaties]
    A -->|Zoeken op verzoek per leeg veld| DC[Doelpopulatie, setting of uitsluitingen]
    SOURCE -->|Letterlijke vindplaatsen| DC
    DC -->|Handmatig gekozen of bevestigd| DV[Versies in annotation_document_context]
    DV -->|Voorstel op kaart| A
    A --> B[Documentcontrole en bouwen]
    B -->|Geslaagde bouw| R
    B -->|Definitieve inhoudelijke stop| STOP[Bestaande bouwpoging met hersteldoel]
    STOP --> HREF[Bouwopdrachten en Mijn werk]
    B -->|Technische stop| OPS[Bestaande poging met technische herstelactie]
    OPS --> HREF
    HREF -->|Aangewezen beheerder of achtervang| MAN[Technische herstelmetadata en overdracht]
    MAN -->|Bevoegde behandelaar| A
    PROBE[Externe bewaking van bouwherstel] -->|PostgreSQL onbereikbaar| ALERT[Ingericht incidentkanaal]
    HREF -->|Bevoegde behandelaar, zelfde kaart of sectie| A
    HREF -->|Hervatten of opnieuw proberen| RETRY[Herverwerkingstransactie]
    RETRY --> STORECOMMAND[StoreCommand met autorisatie- en documentlock]
    STORECOMMAND --> ROW
    V -->|beslisboom| G[Beslisstructuur vastleggen]
    G -->|beslisroutes beoordelen| R
    V -->|Eerdere vormingsuitvoer per bronversie| SS[Compacte Vormingssamenvatting]
    ROW -->|Opslagvorm 0 bij schrijven| SS
    INPUTS -->|Opslagvorm 1 bij schrijven| SS
    V --> UI
    R --> UI
    PUB --> UI
    UI[Documentgegevens per werkplek] --> D[Documentstore: actuele header]
    D --> ROW[workflow.documents: scalars, pins, revision, lock]
    D --> INPUTS[document_inputs: overige metadata, vaste refs, extractieheader]
    UI --> P[Passieve voortgang voor actieve kaarten in Vorming]
    P --> SUMMARY[Geautoriseerde compacte status van opgevraagde snapshots]
    P -->|Afgeronde geselecteerde poging| F
    UI --> F[Expliciete vormingscontrole]
    UI --> Q[Gerichte kwaliteitsinput]
    UI --> S[Expliciete bronlezing]
    UI --> T[Expliciet beslisboombewijs]
    INS[Inzicht: Documentdiagnose] --> H[Geautoriseerde diagnose / export]
    F --> OWNER[FormationTaskStore: immutable archive en verzegelde leden]
    Q --> OWNER
    T --> OWNER
    S --> SOURCE[prepared_extraction_versions / bestaande bronviews]
    H --> OWNER
    H --> ORIGINAL[Behouden oorspronkelijke envelope en volledige historie]
    UI --> CMD[Bestaande review- en publicatiecommando's]
    R -->|Koppenbatch beslisboom| HB[Expliciete Review-opdracht]
    HB --> CMD
    R -->|Losse review| SINGLE[Review-opdracht voor één beslissing]
    SINGLE --> CMD
    SINGLE --> STEPS[Mutabiliteit, herstelcontrole, uitkomst en besliskern]
    CMD -->|review met voorbereide invoer en bronselectiecorrectie| PREP[Voorbereiden zonder schrijflock]
    PREP --> GUARD[Actuele rechten, bron en revisie controleren onder opslaglock]
    GUARD --> COMMIT[Correctie, bindings, feiten en audit in één workflowtransactie]
    STEPS --> MUTATION[Expliciete transactiegrens voor Review-mutaties]
    MUTATION -->|Voorbereid of genest| SAVEPOINT[Savepoint bij de bestaande eigenaar]
    MUTATION -->|Zelfstandige mutatie| STORECOMMAND
    CMD --> ROW
    CMD --> INPUTS
    R -->|Correctie| CORR[Wijzigbare werkversie en brongebonden correctie]
    CORR --> REV[Bestaande objectrevisieoperatie]
    REV --> COMMIT
    MUTATION --> SAVE[Opslagkeuze voor voorbereide Review-wijzigingen]
    SAVE -->|Actieve Review-opdracht| STAGE[Objecthistorie, bindings en audit voorbereiden]
    SAVE -->|Directe opslag| DOCWRITE[Bestaande documentwriter]
    STAGE --> COMMIT
    DOCWRITE -->|Document of objecthistorie| BUNDLE[Documentbundel en eventuele bindings en audit]
    DOCWRITE -->|Bindings of audit| EVIDENCE[Bindings en audit]
    BUNDLE --> COMMIT
    EVIDENCE --> COMMIT
    PRODUCER[Producer: voorbereiden buiten transactielock] --> OWNER
    PRODUCER --> SOURCE
    PRODUCER --> CAS[Commit: actuele claim, bron, proof en revisie toetsen]
    CAS --> OBJECTS[Bestaande objectwriter: nieuwe rijen in begrensde groepen]
    OBJECTS --> CHECK[Exacte identiteit, positie, inhoud en mutatie-epochs toetsen]
    OBJECTS --> GENERATION[Database: objectgeneratie ophogen met het aantal geraakte rijen]
    GENERATION --> ROW
    CHECK --> ACTIVATION[Volledige activatie in één transactie]
    CAS --> ROW
    CAS --> INPUTS
```

De koppenbatch voor een beslisboom geeft de selectie en formulierrevisie door
aan de Review-opdracht. De gedeelde Review-executor neemt eerst de
autorisatievergrendeling en dan de documentrijlock. Binnen die grens controleert
hij de actuele reviewerrechten en de revisie. PostgreSQL slaat de besluiten,
bindings en auditsporen van de hele selectie samen op of draait ze samen terug.

Vorming en bronherstel in Review gebruiken één herverwerkingsgrens. In
PostgreSQL neemt de bestaande StoreCommand de autorisatielock en daarna de
documentrijlock. Binnen een voorbereide Review-opdracht gebruikt herverwerking
het savepoint van die opdracht. De eigenaar bepaalt commit en rollback.

Bij een losse Review-beslissing roept de bestaande uitvoerder de toepassing
van de inzending rechtstreeks aan. Die controleert de mutabiliteit, handelt
een vereiste gestructureerde correctie af en gebruikt de besliskern met de
bestaande vervolgacties en audit. Een gevalideerde correctie komt bij dezelfde
afhandeling van de uitkomst binnen.

Voor nieuwe ontvangst kiest expliciete configuratie de opslagvorm. Voor bestaande
gegevens bereidt een afzonderlijke operatie de oorspronkelijke inputs voor; een
CAS op dezelfde documentrij activeert de representatie. Reads migreren niets.
Een geactiveerde compacte representatie blijft actief als nieuwe admission wordt
uitgezet; oudere writers worden geweigerd.

Een correctie controleert de wijzigbaarheid van de werkversie en de
bronbinding van de invoer voordat zij de bestaande revisieoperatie aanroept.
Bronaanvulling controleert binnen haar transactie de verwachte revisie en de
letterlijke aansluiting op de bron. Zij gebruikt daarna hetzelfde correctiepad.

Review-mutaties gebruiken een expliciete transactiegrens. Een actieve
Review-opdracht gebruikt haar bestaande savepoint en auditbuffer. Een
zelfstandige mutatie gebruikt de StoreCommand en een koppenbatch gebruikt
haar eigen transactie. Na rollback van een bestaande PostgreSQL-transactie
wordt alleen de afgeleide state uit de database ververst.

De Review-opdracht zet voorbereide wijzigingen aan objecthistorie, bindings
en audit klaar voor haar eigen commit. Voor directe opslag roept de
console de bestaande documentwriter expliciet aan binnen de eigenaar van
de PostgreSQL-transactie.

De documentwriter kiest een documentbundel bij wijzigingen aan een document
of objecthistorie. Een opdracht met alleen bindings of audit gebruikt haar
eigen schrijfpad. Beide controleren de wijzigbaarheid van de werkversie en
gebruiken de transactie van de aanroepende opdracht.

Bij vorming blijven afgeronde taken afzonderlijk opgeslagen. De uiteindelijke
activatie groepeert alleen aangrenzende nieuwe objectrijen. Per SQL-statement
verhoogt de database de bestaande objectgeneratie met het exacte aantal geraakte
rijen; alle oorspronkelijke document- en objectcontroles blijven gelden. Een
mislukte activatie draait in haar geheel terug, terwijl eerder afgeronde taken
beschikbaar blijven voor hervatten. Ook bestaande schrijvers gebruiken dezelfde
generatieteller. Zie [W4](../change-contracts/729-w4-formation-database-work.md).

De beslisgraaf, reviewbesluiten en deelnameafspraken blijven actuele mutable
gegevens. Broninventory, vormingsherkomst en constructiebewijs blijven exact
bewaard. De kleine kaartprojectie is uitsluitend een weergave en levert geen
bewijs voor commando's of publicatie. De bestaande publicatieregistratie blijft
bepalen wat geleverd wordt.

Backupversie 9 neemt de compacte gegevens, refs en verzegelde archiefleden op in
de bestaande atomische workflowbackup. Productiecutover van bestaande gegevens
valt onder MET-44; dit diagram beschrijft de code en geen gedeployde omgeving.
