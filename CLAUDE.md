# Klepsy — werkafspraken voor Claude Code

Klepsy is een webapplicatie voor de **liquiditeitsbegroting** (directe methode), eerst voor het
onderwijs. Het ontwerp staat in [docs/ONTWERP.md](docs/ONTWERP.md) — dat document is leidend.
De stack en projectstructuur spiegelen Futuro (`../futuro`); bij twijfel: kijk hoe Futuro het doet.

## Conventies (ONTWERP §9)

- **Nederlandse domeinnamen** in models, engines en UI (zoals Futuro): `bankrekening`,
  `kasstroompatroon`, `verplichting`, `peildatum`. Engelse technische termen mogen
  (`router`, `engine`, `batch`, `id`).
- **Elke engine heeft pytest-tests met handgerekende voorbeelden.** Minimaal: energievoorschot met
  jaarafrekening, vakantiegeld in mei, loonheffing m+1, conflicterende toewijzingen. Zet de
  handberekening als commentaar bij de assert.
- **Geen `float` voor geld.** `Numeric(16,2)` in de DB, `Decimal` in Python. Percentages en
  fracties ook als `Decimal` (JSON-waarden via `Decimal(str(x))` inlezen).
- **Afronding pas bij presentatie** — behalve bij verdelen: de som van verdeelde termijnen moet
  exact gelijk zijn aan het te verdelen bedrag; de **restcent gaat naar de laatste termijn**.
  Gebruik hiervoor `app.engines.geld.verdeel()`.
- **Gedeelde tabellen zijn bit-compatibel met Futuro** (namen, kolommen, typen, semantiek).
  Elke afwijking of uitbreiding wordt vastgelegd in [docs/futuro-compat.md](docs/futuro-compat.md).
- **Alle mutaties via de API worden gelogd in `audit_log`** (`app.audit.log()`).

## Overige afspraken

- **Engines** (`backend/app/engines/`) zijn pure functies op dataclasses: geen DB-toegang, geen
  SQLAlchemy-sessies. Routers laden data, roepen engines aan en schrijven resultaten weg.
  Engines mogen enums uit `app.enums` importeren.
- **Enums** als varchar: `_enum()`-helper in `models.py` (`native_enum=False`) — geen
  Postgres-enums, geen enum-migraties.
- **Tekenconventie** (gelijk aan Futuro): in `budget_amount` staan baten positief en lasten
  negatief. In Klepsy is een kasstroom `+` = ontvangst, `−` = uitgave. Een begroot bedrag
  levert dus een kasstroom met hetzelfde teken op.
- **Uitwisseling via natuurlijke sleutels** (`rekeningschema.code`, `account.nummer`,
  `org_unit.code`, `dimension_value.code`), nooit via database-id's.
- **Herleidbaarheid**: elke gegenereerde kasstroom draagt zijn herkomst (`herkomst`,
  `herkomst_id`, `patroon_id`, toewijzing) mee.
- **Meest specifieke regel wint** bij patroontoewijzing; gelijke score is een configuratiefout
  en wordt gemeld, nooit stil opgelost.
- Datums zijn `datetime.date`; perioden zijn `(jaar, maand)`-tuples, zoals in Futuro.

## Waar staat wat

- `backend/app/models.py` — deel 1: gedeelde stamdata (kopie Futuro), deel 2: kasstroomlaag.
- `backend/app/enums.py` — alle enums (gedeeld + nieuw).
- `backend/app/engines/` — pure rekenlogica: `typen.py` (dataclasses), `geld.py` (Decimal,
  `verdeel`), `kalender.py` (betaaldatum, TARGET2-werkdagen), `patroon_resolver.py`,
  `kasstroom_generator.py` (incl. AFGELEID als pas 2), `categorie.py`, `saldo.py`,
  `verplichtingen.py` (contracttermijnen), `netting.py` (opmaken + open posten), `matching.py`,
  `scenario.py` (mutaties op begrotingsregels vóór de generator), `kengetallen.py`.
- `backend/app/prognose.py` — service: DB -> engine-dataclasses -> engines -> `kasstroom_regel`.
  Drie lagen: begroting × patronen, opgemaakt (netting) door realisatie (geclassificeerde
  bankmutaties t/m peildatum), open posten en verplichtingen; die laatste twee ook als eigen stroom.
- `backend/app/rapportage.py` — kasstroomoverzicht (jaarverslag-indeling), kengetallen per prognose,
  vergelijking van twee prognoses, Excel-export.
- `backend/app/realisatie.py` — bankimport wegschrijven (dedup), matching op de DB, laden van
  open posten (laatste momentopname, betaalde eruit) en contracten.
- `backend/app/importers/` — `tabel.py` (xlsx/csv, datums, kolomaliassen), `begroting.py`
  (uitwisselformaat §5.1, puur), `stamdata.py` (Futuro-formaat), `bank.py` (CAMT.053 via
  defusedxml + generieke CSV), `administratie.py` (open posten, grootboekmutaties), `afas.py`
  (AFAS-rijen -> canonieke kolommen via veldtoewijzing, bank uit bankdagboeken, saldi, beginbalans).
- `backend/app/koppelingen/` — `afas_client.py` (REST GetConnectors, AfasToken, skip/take, Decimal),
  `afas_sync.py` (synchronisatie in één transactie + CLI voor cron), `geheim.py` (Fernet, tokens in rust).
- `backend/app/inrichting.py` — onderwijs-standaardtoewijzingen op EFJ-verdichtingen (§6).
- `backend/app/routers/` — `stamdata`, `begrotingen`, `bank`, `patronen`, `prognoses`, `realisatie`,
  `verplichtingen`, `scenarios` (incl. handmatige correcties), `kengetallen`, `koppelingen`, `auth`,
  `gebruikers` (alleen BEHEERDER).
- `backend/app/seed.py` — organisatie, categorieën, systeempatronen en gebruikers (lokaal demo-accounts,
  in productie alleen de beheerder uit `SEED_ADMIN_*`), daarna `demo_vo.py`.
- `backend/app/demo_vo.py` — **fictieve** VO-demodataset (7 scholen, ≈ € 78 mln baten, saldo 6,05 → ≈ 2,7 mln
  eind 2028, krediet € 6 mln, current ratio 0,68, solvabiliteit 2 0,56); bouwt schema en org-boom zelf op.
  Houd hem fictief: geen namen of cijfers die één-op-één een echt bestuur zijn.
  **`seed_data/` (Futuro-xlsx, klantdata) staat in .gitignore en .dockerignore — de repo is publiek.**
- `frontend/src/pages/` — Dashboard, Liquiditeit (matrix weken/maanden + drill-down), Prognoses,
  Realisatie (werklijst, import, regels), OpenPosten, Verplichtingen, Scenarios, Vergelijken,
  Kengetallen, Rapport (printweergave = PDF), Begrotingen, Bank, Patronen, Stamdata, Koppelingen,
  Gebruikers, Beveiliging (wachtwoord + 2FA; zonder zijbalk zolang een verplichting openstaat).

## Ontwerpkeuzes fase 2 (niet letterlijk in ONTWERP.md)

- Netting werkt op cellen rekening × org × dimensies × **betaalmaand**; een org-eenheid op een
  opmaker geldt voor de eenheid en alles eronder; lege velden matchen alles (naar rato verdeeld).
- Realisatie = geclassificeerde **bankmutaties** (kasbasis), niet de grootboekmutaties; die
  laatste dienen voor classificatie (tegenboeking) van bankmutaties.
- Een open post waaraan een bankmutatie is gematcht, geldt als betaald — ook als de betaling
  vóór de peildatum van de momentopname lag.
- Matching op open posten vereist bewijs (factuurnummer of relatienaam), nooit bedrag alleen.

## Ontwerpkeuzes fase 3

- Scenario's grijpen in op de **begrotingsregels vóór de generator** (percentage schaalt bedragen,
  vast bedrag = synthetische regel met herkomst SCENARIO, patroonwissel = toewijzing met
  `extra_score`), zodat patronen en afgeleide stromen meebewegen. Realisatie blijft ongemoeid.
- Handmatige correcties zonder scenario tellen in elke prognose, mét scenario alleen daarin.
- Kengetallen: balanszijde volgt uit de EFJ-verdichting (1.x/2.x), niet uit het rekeningtype
  (een rekening-courant van type ACTIVA kan onder 2.4 staan). Geprojecteerde liquiditeit houdt
  vorderingen en kortlopende schulden op balansniveau; alleen liquide middelen bewegen.
  Signaleringswaarden zijn parameters (`kengetal_parameter`); standaarden te verifiëren.
- PDF = printweergave van de rapportpagina (browser: afdrukken → opslaan als PDF), geen
  server-side PDF-bibliotheek.

## Ontwerpkeuzes fase 4 (koppelingen)

- Eerste boekhoudpakket: **AFAS Profit**, alleen lezen via eigen GetConnectors van de klant
  (eisen: [docs/afas-koppeling.md](docs/afas-koppeling.md)). PSD2 is uitgesteld: recente bankdata
  komt uit de **bankdagboeken** van de administratie.
- Een regel in een bankdagboek die niet op de bankrekening zelf staat = tegenboeking van een
  bankmutatie (bedrag omgekeerd), meteen geclassificeerd (`ClassificatieBron.ADMINISTRATIE`, die
  de matching niet overschrijft). Tegenboeking op een **doorgeefrekening** (te rubriceren,
  kruisposten, debiteuren, crediteuren) -> ongeclassificeerd, de matching zoekt verder.
  Regels op een andere liquide rekening = interne overboeking (geen kasstroom).
- Bankmutaties: upsert op `referentie` = `afas:dagboek:jaar:boekstuk:regel`; handmatige
  classificaties blijven. Grootboekmutaties: venster vanaf `vanaf` wordt vervangen.
  Regels uit bankdagboeken en periode 0 gaan niet in `grootboek_mutatie`.
- Banksaldo = beginbalans (periode 0) + mutaties van dat boekjaar; alleen als `vanaf` ≤ 1 januari.
- Gebruik per bankrekening óf AFAS óf bankafschriften (CAMT/CSV), niet beide: anders dubbel.
- Tokens versleuteld in rust (`KLEPSY_KOPPELING_SLEUTEL`), alleen schrijfbaar via de API, nooit
  in de audittrail. Omgevingsnummer en connectornamen strikt gevalideerd (komen in host/pad).

## Gebruikers en beveiliging

- Gebruikersbeheer alleen voor BEHEERDER (`/api/gebruikers`): aanmaken met rol en scope (`user_scope`:
  org-eenheid óf rekeningschema-tak, lezen/schrijven), **deactiveren i.p.v. verwijderen**, resets.
- Nieuwe gebruiker en wachtwoord-reset: **tijdelijk wachtwoord**, eenmalig getoond, nooit gelogd; de beheerder
  geeft het zelf door (nog geen mailprovider). Bij de eerste keer inloggen verplicht wijzigen.
- **2FA verplicht voor CONTROLLER en BEHEERDER** (TOTP + 10 herstelcodes, Argon2-gehasht). Afgedwongen in
  `security.current_user` (403 met `code` WACHTWOORD_WIJZIGEN / TWEE_FACTOR_INSTELLEN); alleen `/auth/me`,
  `/auth/wachtwoord` en het instellen van 2FA gebruiken `current_user_basis`. Lokaal uit via
  `KLEPSY_TWEE_FACTOR_VERPLICHT=false` (dev.sh); tests zetten het per test aan. Het verplicht wijzigen van
  het tijdelijke wachtwoord kan uit met `KLEPSY_WACHTWOORD_WIJZIGEN_VERPLICHT=false`; op demo.klepsy.nl staan beide uit.
- Extra velden staan in de Klepsy-eigen tabel `gebruiker_beveiliging`, niet in `app_user` (Futuro-compat).
  `sessie_versie` ophogen (`trek_sessies_in`) beëindigt alle sessies van een gebruiker: bij reset,
  deactivatie, rol/scope-wijziging en eigen wachtwoordwijziging (behalve de huidige sessie).
- Audit: aanmaken, wijzigen (voor/na), (de)activeren, resets, 2FA aan/uit, herstelcodegebruik, in- en
  mislukte logins. Nooit wachtwoorden, codes of hashes in `detail`.

## Tests

- Engine- en importtests draaien zonder database.
- `tests/test_api.py` draait de hele keten tegen database `klepsy_test` in de docker-container
  (wordt automatisch aangemaakt; overgeslagen als Postgres niet draait).
- AFAS wordt nagebootst met `httpx.MockTransport` (`tests/test_api_afas.py`); tests maken nooit
  verbinding met een echte AFAS-omgeving.

## Ontwikkelen

```bash
./dev.sh                                   # Postgres (5545) + backend (8065) + frontend (5174)
cd backend && .venv/bin/pytest -q          # tests (pip install -r requirements-dev.txt)
cd backend && PYTHONPATH=. .venv/bin/alembic revision --autogenerate -m "..."
```

Poorten wijken af van Futuro (5544/8055/5173), zodat beide tegelijk kunnen draaien.

## Deploy (demo.klepsy.nl)

Zie [docs/Deployment.md](docs/Deployment.md). Zelfde opzet als Dividet: eigen stack op de Vizzer-VPS
(`ssh vizzer-db`, `~/klepsy`) achter de bestaande Caddy op netwerk `pinkasso_default`.

```bash
docker compose -p klepsy -f docker-compose.prod.yml up -d --build          # migraties draaien bij de start
docker compose -p klepsy -f docker-compose.prod.yml exec klepsy-backend python -m app.seed   # eenmalig
```

- `backend/Dockerfile` (python:3.12-slim, `alembic upgrade head && uvicorn`), `frontend/Dockerfile`
  (node:22 build → nginx met SPA-fallback, `frontend/nginx.conf`), `deploy/Caddyfile.klepsy`
  (toevoegen aan het bestaande Caddyfile), `.env.production.example` -> `.env` op de VPS.
- Productie: `KLEPSY_SESSION_HTTPS_ONLY=true` (Secure-cookie); de backend start dan niet zonder eigen
  `KLEPSY_SECRET_KEY` en `KLEPSY_KOPPELING_SLEUTEL`. Demo-accounts op het inlogscherm alleen met
  `VITE_TOON_DEMO_ACCOUNTS=true` (`frontend/.env.development`, dus alleen `vite dev`).
- `pytest` staat in `requirements-dev.txt`, niet in het productie-image.
