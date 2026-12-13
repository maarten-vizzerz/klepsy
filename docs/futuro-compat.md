# Futuro-compatibiliteit

De gedeelde stamdata in Klepsy is bit-compatibel met Futuro (`../futuro`, `backend/app/models.py`).
Dit document houdt bij wat er gedeeld is en waar Klepsy afwijkt of uitbreidt. **Elke wijziging
aan een gedeelde tabel of enum hoort hier**, en wordt afgestemd met Futuro.

## Gedeelde tabellen (21)

`organization`, `app_user`, `user_scope`, `audit_log`, `org_unit`, `rekeningschema`,
`systematiek_schema`, `account_group`, `account`, `dimension`, `dimension_value`,
`budget_version`, `budget_line`, `budget_amount`, `balance_entry`, `investment_category`,
`investment`, `explanation`, `attachment`, `import_batch`, `import_mapping`.

De klassen zijn letterlijk uit Futuro's `models.py` gekopieerd (stand: Futuro-commit `7c8431c`).

**Geverifieerd op 9 december 2026:** `information_schema.columns` (174 kolommen: naam, type,
lengte, precisie/schaal, nullable) en alle PK/FK/UNIQUE-constraints van deze tabellen zijn
identiek tussen de Futuro-database en de Klepsy-database (na `alembic upgrade head`).

Bewust niet overgenomen (Futuro-domein): `booking`, formatie (`employee`, `personeelslid`,
`contract`, `betrekking`, …), salaristabellen, looncomponenten, loonparameters, bekostiging en
regelingen, allocatie, key drivers. Klepsy krijgt de *uitkomst* daarvan als begrotingsregels.

## Afwijkingen in de Python-code (geen schemawijziging)

| Wat | Futuro | Klepsy | Waarom |
|---|---|---|---|
| Plek van de enums | in `models.py` | in `app/enums.py`, opnieuw geëxporteerd door `models.py` | engines importeren enums zonder SQLAlchemy |
| Annotatie van `Numeric`-kolommen | `Mapped[float]` | `Mapped[Decimal]` | conventie "geen float voor geld"; het kolomtype `Numeric(p,s)` is ongewijzigd |

## Klepsy-eigen tabellen naast gedeelde tabellen

| Tabel | Hoort bij | Waarom niet in de gedeelde tabel |
|---|---|---|
| `gebruiker_beveiliging` | `app_user` (1-op-1, `user_id` = PK) | tijdelijk wachtwoord, sessieversie en deactivatiegegevens; `app_user` blijft bit-compatibel met Futuro |

Let op: Klepsy gebruikt `app_user.last_login_at` (bestaande kolom) en zet bij het uitzetten of resetten
van 2FA ook `totp_secret` op NULL.

## Uitbreidingen op gedeelde enums (af te stemmen met Futuro)

Enums worden als varchar opgeslagen (`native_enum=False`, lengte 40), dus nieuwe waarden vragen
geen migratie. Futuro kan Klepsy-data met deze waarden pas lezen als het de waarden ook kent.

| Enum | Nieuwe waarden | Reden |
|---|---|---|
| `Role` | `CONTROLLER`, `TOEZICHTHOUDER` | ONTWERP §7 (rollen) |
| `ImportBron` | `BANK`, `GROOTBOEK`, `OPEN_POSTEN`, `BEGROTING`, `FUTURO`, `AFAS` | ONTWERP §3.1; `AFAS` = synchronisatie via de AFAS-koppeling (fase 4) |

## Gebruik van gedeelde tabellen door de AFAS-koppeling

- `balance_entry`: de koppeling schrijft de beginbalans (AFAS periode 0) als `is_beginbalans = true`,
  `maand = 1`, en vervangt de beginbalans van dat jaar — dezelfde semantiek als de handmatige
  balansimport. Futuro ziet deze regels dus ook.
- `import_batch`: één batch per synchronisatie met `bron = AFAS`.
- De tabel `koppeling` is Klepsy-eigen (niet gedeeld).

## Klepsy-eigen aanvullingen op gedeelde tabellen

Gedeelde tabellen krijgen géén extra kolommen. Wat Klepsy extra nodig heeft staat in een eigen
1:1-tabel:

| Tabel | Hoort bij | Waarom |
|---|---|---|
| `budget_line_kenmerk` (`budget_line_id`, `looncomponent_code`) | `budget_line` | ONTWERP §5.2 route 2: de looncomponent (BRUTO/VAK/EJU/PENS/SOC) per begrotingsregel, zodat vakantiegeld naar mei en premies naar m+1 kunnen. |

**Af te stemmen met Futuro:** Futuro aggregeert de loonkosten in `formatie.py` per
(eenheid, rekening, dimensies, maand) en verliest daarbij de componentcode. Voor route 2 moet de
Futuro-export de kolom `looncomponent` meegeven (componentcodes zoals in Futuro's
`Looncomponent.code`: VAK, EJU, PENS, SOC, plus BRUTO). In het gebruikte EFJ-rekeningschema staan alle
loonkosten op 4110x, dus zonder die kolom valt alles onder het brutoloonpatroon.

## Tekenconventie

Klepsy volgt Futuro: in `budget_amount.bedrag` staan baten positief en lasten negatief
(zie Futuro `routers/dashboard.py`: "lasten staan negatief in de begroting"). De
kasstroomgenerator neemt dat teken ongewijzigd over (+ = ontvangst, − = uitgave).
