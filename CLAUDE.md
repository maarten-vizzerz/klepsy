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
- `backend/app/engines/` — `typen.py` (dataclasses), `geld.py` (Decimal, `verdeel`),
  `kalender.py` (betaaldatum, TARGET2-werkdagen), `patroon_resolver.py`, `kasstroom_generator.py`.
  Nog te bouwen: `netting.py`, `afgeleid.py` (nu als pas 2 in de generator), `saldo.py`, `matching.py`.
- `backend/app/seed.py` — demo-organisatie, gebruikers, kasstroomcategorieën, systeempatronen.

## Ontwikkelen

```bash
./dev.sh                                   # Postgres (5545) + backend (8065) + frontend (5174)
cd backend && .venv/bin/pytest -q          # tests (engines hebben geen database nodig)
cd backend && PYTHONPATH=. .venv/bin/alembic revision --autogenerate -m "..."
```

Poorten wijken af van Futuro (5544/8055/5173), zodat beide tegelijk kunnen draaien.
