# AFAS-koppeling — wat er in AFAS Profit moet worden ingericht

Voor: de functioneel beheerder van AFAS Profit bij het schoolbestuur, en de controller die de
koppeling in Klepsy instelt.

Klepsy haalt drie dingen uit AFAS: **grootboekmutaties** (inclusief de bankdagboeken, de bron
voor recente bankmutaties), **open posten debiteuren** en **open posten crediteuren**.
Klepsy **leest alleen**. Het schrijft niets terug naar AFAS en heeft geen UpdateConnectors nodig.

## 1. Toegang (eenmalig)

| # | Wat | Toelichting |
|---|-----|-------------|
| 1 | **Eigen gebruikersgroep en systeemgebruiker "Klepsy"** | Geen persoonlijk account. AFAS adviseert per externe applicatie een eigen gebruikersgroep met systeemgebruiker. |
| 2 | **Rechten: alleen lezen** in Financieel, voor de administratie(s) van het bestuur | De filterautorisatie bepaalt welke regels terugkomen. Zet die dus op precies de juiste administratie(s). |
| 3 | **App connector "Klepsy"** met alléén de drie GetConnectors uit §2 | Geen UpdateConnectors. Komt er later ook een koppeling met Futuro, maak dan een aparte app connector. |
| 4 | **Gebruikerstoken** voor de app connector | Geef het token door via een wachtwoordkluis, niet per e-mail of chat. De controller vult het zelf in Klepsy in. Klepsy slaat het versleuteld op en toont het nooit meer. |
| 5 | **Omgevingsnummer en omgevingstype** | Het nummer uit de AFAS-URL (bv. `12345`). Begin bij voorkeur op de **test- of acceptatieomgeving**, daarna productie. |
| 6 | **Netwerk** | De Klepsy-server maakt een uitgaande HTTPS-verbinding (poort 443) naar `{omgevingsnummer}.rest.afas.online` (test: `resttest`, accept: `restaccept`). Een inkomende verbinding is niet nodig. Gebruikt jullie omgeving een IP-beperking, sta dan het uitgaande IP-adres van de Klepsy-server toe. |

Geen toegang meer geven? Trek het token in AFAS in. Klepsy meldt dan bij de volgende synchronisatie "AFAS weigert het token (401)".

## 2. GetConnectors

De veld-id's mogen afwijken van de voorbeelden hieronder: in Klepsy koppel je ze per veld.
Na **Verbinding testen** stelt Klepsy een koppeling voor op basis van de velden die AFAS levert.

### `Klepsy_Grootboekmutaties` — financiële mutaties

- **Alle dagboeken**, inclusief de bankdagboeken en de **beginbalans (periode 0)**.
- **Geen** ingebouwd filter op boekjaar. Klepsy filtert zelf op `Boekdatum ≥ <vanaf>`, dus het veld boekdatum moet filterbaar zijn.

| Klepsy-veld | Voorbeeld AFAS-veld | Nodig |
|---|---|---|
| Dagboek (code) | `Dagboek` | ja |
| Boekstuknummer | `Boekstuknummer` | ja |
| Boekdatum | `Boekdatum` | ja |
| Grootboekrekening (nummer) | `Rekeningnummer` | ja |
| Bedrag debet + Bedrag credit (of één bedrag, debet positief) | `Bedrag_debet`, `Bedrag_credit` | ja |
| Boekjaar | `Boekjaar` | sterk aanbevolen |
| Periode (0 = beginbalans) | `Periode` | sterk aanbevolen: zonder dit veld geen banksaldo en geen beginbalans |
| Volgnummer/regelnummer binnen het boekstuk | `Volgnummer` | sterk aanbevolen: geeft een stabiele sleutel per bankregel |
| Kostenplaats (code) | `Kostenplaats` | ja, als er op kostenplaatsen wordt geboekt |
| Kostendrager (code) | `Kostendrager` | als in gebruik |
| Omschrijving boeking | `Omschrijving` | aanbevolen |
| Naam relatie | `Naam_relatie` | aanbevolen (matching) |
| Factuurnummer | `Factuurnummer` | aanbevolen (matching met open posten) |
| IBAN tegenrekening (bankregel) | — | optioneel, als beschikbaar |

### `Klepsy_OpenPostenDebiteuren` en `Klepsy_OpenPostenCrediteuren`

Klepsy haalt de **actuele stand** op; de peildatum is de dag van ophalen.

| Klepsy-veld | Voorbeeld AFAS-veld | Nodig |
|---|---|---|
| Factuurnummer | `Factuurnummer` | ja |
| Openstaand bedrag (positief; creditnota negatief) | `Openstaand` | ja |
| Vervaldatum | `Vervaldatum` | sterk aanbevolen: bepaalt de verwachte betaaldatum |
| Factuurdatum | `Factuurdatum` | aanbevolen |
| Relatienummer | `Debiteurnummer` / `Crediteurnummer` | aanbevolen |
| Naam relatie | `Naam` | aanbevolen (zie §4) |
| Grootboekrekening van de factuur | — | optioneel: maakt de juiste begrotingsregel op |
| Kostenplaats / kostendrager | — | optioneel |

Levert AFAS crediteurbedragen negatief, zet dan in Klepsy **teken omkeren** aan voor die connector.

## 3. Afspraken over codes en de administratie

- **Grootboekrekeningnummers** in AFAS zijn dezelfde als in het rekeningschema in Futuro/Klepsy.
  **Kostenplaats- en kostendragercodes** zijn dezelfde als in de organisatiestructuur.
  Wat Klepsy niet kent, wordt per regel gemeld en niet overgenomen.
- **Bankafschriften dagelijks verwerken** in AFAS (bij voorkeur via de automatische bankkoppeling
  van AFAS). Klepsy is zo actueel als de bankdagboeken. Nog niet gerubriceerde regels op een
  tussenrekening zijn geen probleem: Klepsy deelt ze in via open posten en eigen regels.
- Lever voor de instelling in Klepsy aan:
  - de **dagboekcodes van de bankdagboeken**, met per dagboek het IBAN;
  - de **rekeningnummers van de doorgeefrekeningen**: te rubriceren, kruisposten, debiteuren en crediteuren.
- Gebruik per bankrekening **óf** de AFAS-koppeling **óf** bankafschriften (CAMT.053/CSV) in Klepsy, niet allebei. Anders worden mutaties dubbel geteld.

## 4. Privacy (AVG)

- Open posten debiteuren bevatten in het onderwijs vaak **namen van ouders** (ouderbijdragen).
  Klepsy gebruikt de relatienaam alleen als extra bewijs bij het matchen van betalingen. Laat
  het veld weg als dat niet nodig is; de matching gaat dan alleen op factuurnummer.
- Boek de **loonjournaalpost** geaggregeerd, niet per medewerker. Anders komen er namen of
  bedragen per persoon in de grootboekmutaties. Klepsy heeft alleen totalen per rekening ×
  kostenplaats nodig.
- Leg de koppeling vast in de verwerkersovereenkomst en het verwerkingsregister.

## 5. Klepsy instellen en testen

1. In Klepsy onder **Inrichting → Koppelingen**: nieuwe koppeling met omgevingsnummer, omgevingstype en token.
2. **Verbinding testen**: toont welke GetConnectors het token mag gebruiken en of de veldkoppeling klopt (met een voorstel).
3. Vul de bankdagboeken en doorgeefrekeningen in. Zet *ophalen vanaf* op 1 januari van het lopende jaar.
4. **Nu synchroniseren**. Controleer het banksaldo in Klepsy tegen AFAS en bekijk de meldingen.
5. Geplande synchronisatie, bijvoorbeeld elke nacht:
   `cd backend && .venv/bin/python -m app.koppelingen.afas_sync`. Dit synchroniseert alle actieve koppelingen.

Bronnen: AFAS Help, [REST API voor ontwikkelaars](https://help.afas.nl/help/NL/SE/App_Cnr_Rest_Api.htm),
[Connector aanroepen via Profit Rest Service](https://help.afas.nl/help/NL/SE/App_Cnr_Rest_Call.htm),
[App connector](https://help.afas.nl/help/NL/SE/App_Cnr_App.htm).
