# Klepsy — ontwerpdocument liquiditeitsbegroting

> **Klepsy** (naar *klepsydra*, de Griekse waterklok: stroming in de tijd) is een webapplicatie
> voor het opstellen en bijhouden van een **liquiditeitsbegroting**. Eerste doelgroep: het
> onderwijs (schoolbesturen PO/VO, later MBO/HBO/WO). De kern is sector-neutraal, zodat ook
> zorg, kinderopvang en het MKB bediend kunnen worden.
>
> Status: ontwerp v0.1 — 9 december 2026. Dit document is de bron voor de bouw met Claude Code.

---

## 1. Doel en uitgangspunten

1. **Directe methode.** De liquiditeitsbegroting rekent met kasstromen (ontvangsten en
   uitgaven op datum), niet via de indirecte methode (resultaat ± niet-kasposten ± werkkapitaal).
   De exploitatiebegroting is *invoer*; patronen vertalen die naar kasstromen.
2. **Drie lagen in de tijd**, gestapeld van zeker naar verwacht:
   1. **Realisatie** — banksaldi en bankmutaties, grootboekmutaties.
   2. **Vastliggend** — openstaande posten (debiteuren/crediteuren) en verplichtingen (contracten).
   3. **Verwacht** — begroting × kasstroompatronen, minus wat al gerealiseerd of vastgelegd is.
3. **Patronen per grootboekrekening én per kostenplaats.** Een patroon kan op een verdichting,
   een rekening, een kostenplaats (org-eenheid, erft naar beneden) en optioneel een
   dimensiewaarde (kostendrager/subsidie/project) worden gezet. **De meest specifieke regel wint.**
4. **Standalone, maar Futuro-compatibel.** Klepsy werkt zonder Futuro. Het datamodel van de
   stamdata en de begroting is identiek aan Futuro (`maarten-vizzerz/futuro`,
   `backend/app/models.py`), zodat uitwisseling triviaal is. Uitwisseling gaat op
   **natuurlijke sleutels**, nooit op database-id's.
5. **Overal onderbouwing.** Net als in Futuro kan bij elk patroon, elke verplichting en elke
   prognose een toelichting met bijlagen worden vastgelegd (polymorfe `Explanation`/`Attachment`).
6. **Herleidbaarheid.** Elke euro in de prognose is terug te leiden naar zijn herkomst
   (realisatie, open post, verplichting of begrotingsregel + patroon).

---

## 2. Stack (gelijk aan Futuro)

| Laag | Keuze |
|---|---|
| Backend | Python 3.12 · FastAPI · SQLAlchemy 2.0 · Alembic · Pydantic v2 |
| Database | PostgreSQL (docker-compose lokaal) |
| Auth | Argon2id · TOTP-2FA (pyotp) · sessiecookies · RBAC met scope op org-subtree én rekeningschema-tak |
| Reken-engines | pure Python-modules in `app/engines/`, unit-getest met pytest; **geen DB-toegang in engines** |
| Frontend | React 18 · Vite · TypeScript · Tailwind v4 · TanStack Query · D3 (grafieken) |
| Bedragen | `Numeric(16,2)` in de DB, `Decimal` in Python — nooit `float` rekenen |
| Enums | als varchar (`native_enum=False`), zoals Futuro's `_enum()`-helper |
| Hosting (later) | EU-cloud, multi-tenant, AVG-proof |

Projectstructuur (spiegelt Futuro):

```
klepsy/
├── backend/
│   ├── app/
│   │   ├── models.py          # gedeelde stamdata (kopie Futuro) + kasstroomlaag
│   │   ├── engines/           # patroonmotor, prognosemotor, matching
│   │   ├── importers/         # bank (CAMT.053), grootboek, open posten, begroting, Futuro
│   │   ├── routers/
│   │   └── seed.py
│   ├── alembic/
│   └── tests/
├── frontend/
├── docs/ONTWERP.md
└── docker-compose.yml
```

---

## 3. Datamodel

### 3.1 Gedeelde stamdata — één-op-één uit Futuro

Deze tabellen worden **met dezelfde namen, kolommen en semantiek** overgenomen. Wijzigingen
hierin eerst afstemmen met Futuro.

| Tabel | Belangrijkste velden | Rol in Klepsy |
|---|---|---|
| `organization` | naam, sector | Tenant |
| `app_user`, `user_scope`, `audit_log` | rol, 2FA; scope op `org_unit_id` / `account_group_id`, `can_write` | Auth, rechten, audittrail |
| `org_unit` | parent_id, naam, **code** (kostenplaats-code), level (BESTUUR/SECTOR/GROEP/SCHOOL/KOSTENPLAATS), brin, school_type, bekostigingssystematiek (erft door), begrootbaar | Kostenplaatsboom |
| `rekeningschema` | code (EFJ/RGS/EIGEN), stelsel, standaard | Meerdere schema's per organisatie |
| `systematiek_schema` | systematiek → schema | Welke sector in welk schema |
| `account_group` | schema_id, parent_id, code, efj_code, level | Verdichtingsboom |
| `account` | schema_id, group_id, **nummer**, type (ACTIVA/PASSIVA/KOSTEN/OPBRENGSTEN), soort, dc, btw_toestaan | Grootboek |
| `dimension`, `dimension_value` | kind (KOSTENDRAGER/SUBSIDIE/PROJECT), **code** | Optionele verfijning |
| `budget_version` | naam, type (BEGROTING/PROGNOSE/REALISATIE), basisjaar, horizon_jaren, status | Ingelezen begroting |
| `budget_line` | version × org_unit × account × kostendrager × subsidie, bron | Begrotingsregel |
| `budget_amount` | line × jaar × maand → bedrag | Maandbedrag (lastenbenadering) |
| `balance_entry` | account × org_unit × jaar × maand, is_beginbalans | Beginbalans/openingsstanden |
| `investment_category`, `investment` | aanschaf_jaar/maand, bedrag, status; activa-/afschrijvingsrekeningen | Investeringen = kasuitgave; afschrijving = niet-kas |
| `explanation`, `attachment` | entity_type + entity_id (polymorf) | Onderbouwing |
| `import_batch`, `import_mapping` | bron, status, mapping extern → intern | Importframework |

Uitbreidingen op gedeelde enums (afstemmen met Futuro):
- `ImportBron` + `BANK`, `GROOTBOEK`, `OPEN_POSTEN`, `BEGROTING`, `FUTURO`.

Bewust **niet** overgenomen (Futuro-domein): formatie, contracten/betrekkingen, salaristabellen,
looncomponenten, loonmotor, bekostigingsberekening. Klepsy krijgt de *uitkomst* daarvan als
begrotingsregels.

### 3.2 Nieuw: kasstroomlaag

#### `bankrekening`
| veld | type | toelichting |
|---|---|---|
| id, organization_id | | |
| iban | str(34), uniek per organisatie | |
| naam | str | bv. "Betaalrekening BNG" |
| org_unit_id | FK, nullable | eigenaar (bestuur of school) |
| account_id | FK account | grootboekrekening liquide middelen |
| kredietlimiet | Numeric | rekening-courantfaciliteit (positief bedrag) |
| minimum_saldo | Numeric, nullable | eigen signaalgrens |
| is_spaarrekening | bool | telt mee in totale liquiditeit, niet in direct beschikbaar |
| actief | bool | |

#### `bank_saldo`
bankrekening_id, datum, saldo, bron (IMPORT/HANDMATIG). Uniek op (bankrekening, datum).

#### `bank_mutatie`
| veld | toelichting |
|---|---|
| bankrekening_id, boekdatum, valutadatum, bedrag (+ = ontvangst) | |
| tegenrekening_iban, tegenpartij_naam, omschrijving, referentie (end-to-end-id) | |
| import_batch_id | herkomst |
| account_id, org_unit_id, kostendrager/subsidie_value_id | **classificatie** (nullable tot gematcht) |
| open_post_id, verplichting_id | nullable: waaraan gematcht |
| classificatie_bron | REGEL / GROOTBOEK / HANDMATIG / ONBEKEND |

Uniciteit/dedup op (bankrekening, boekdatum, bedrag, referentie, hash omschrijving).

#### `grootboek_mutatie`
Realisatie op dagniveau (Futuro kent realisatie alleen per maand via `budget_version` type
REALISATIE; Klepsy heeft de datum nodig).
boekdatum, account_id, org_unit_id, kostendrager/subsidie_value_id, bedrag (D = +), dagboek,
boekstuk, omschrijving, relatie, import_batch_id.

#### `classificatieregel`
Automatische toewijzing van bankmutaties aan rekening/kostenplaats als er geen koppeling met
de boekhouding is: match op tegenrekening_iban, tegenpartij (bevat), omschrijving (regex),
bedragsbereik → account_id, org_unit_id, dimensies. Prioriteit-veld; eerste match wint.

#### `open_post`
| veld | toelichting |
|---|---|
| soort | DEBITEUR / CREDITEUR |
| relatie_code, relatie_naam, factuurnummer | |
| factuurdatum, vervaldatum | |
| bedrag_open | positief; teken volgt uit soort |
| account_id, org_unit_id, dimensies | nullable; standaard de debiteuren-/crediteurenrekening |
| verwachte_betaaldatum | nullable override (bv. bekende wanbetaler) |
| peildatum, import_batch_id | open posten zijn een momentopname |

#### `kasstroompatroon` (template, herbruikbaar)
| veld | type | toelichting |
|---|---|---|
| code, naam | | bv. `ENERGIE_VOORSCHOT` |
| soort | enum `PatroonSoort` | zie hieronder |
| frequentie | MAAND / KWARTAAL / HALFJAAR / JAAR | voor VAST_TERMIJN en VOORSCHOT |
| betaalmaanden | JSON list[int], nullable | expliciete maanden (bv. `[5]` vakantiegeld, `[1,4,7,10]`) |
| betaaldag | int 1–31, nullable | dag in de maand; `null` = einde maand |
| vertraging_dagen | int, default 0 | verschuiving t.o.v. lastenmoment (bv. 30 = crediteur 30 dagen) |
| vertraging_maanden | int, default 0 | bv. 1 = loonheffing maand erna |
| maandprofiel | JSON {1..12: fractie}, nullable | voor PROFIEL; som = 1 |
| afrekenmaand | int, nullable | voor VOORSCHOT_MET_AFREKENING |
| afreken_vertraging_maanden | int, nullable | afrekening valt n maanden ná het boekjaar/contractjaar |
| btw_pct | Numeric, default 0 | opslag op het begrote bedrag (0 in het onderwijs) |
| btw_afdracht | bool | btw als aparte kasstroom naar de Belastingdienst (MKB) |
| basis_account_id / basis_group_id | nullable | voor AFGELEID |
| basis_pct | Numeric, nullable | voor AFGELEID |
| systeem | bool | meegeleverd standaardpatroon (niet verwijderbaar) |

`PatroonSoort`:
- `GELIJK_MAAND` — kasstroom volgt het maandbedrag van de begroting (default).
- `VAST_TERMIJN` — jaarbedrag gelijk verdeeld over de termijnen van `frequentie`/`betaalmaanden`.
- `VOORSCHOT_MET_AFREKENING` — vaste voorschotten + verschil (begroot − voorschotten) in `afrekenmaand`.
- `WERKELIJK` — afrekening per periode op werkelijk verbruik: kasstroom = lasten van periode *t*,
  betaald in *t + vertraging*.
- `PROFIEL` — jaarbedrag verdeeld volgens `maandprofiel` (bv. DUO-betaalritme).
- `AFGELEID` — `basis_pct` × kasstroom van de basisrekening/-verdichting, met eigen vertraging
  (sociale lasten, loonheffing, btw).
- `EENMALIG` — jaarbedrag in één maand (`betaalmaanden[0]`).
- `NIET_KAS` — geen kasstroom (afschrijvingen, dotaties voorzieningen, interne doorbelastingen).

#### `patroon_toewijzing`
Koppelt een patroon aan een stuk van de begroting.

| veld | toelichting |
|---|---|
| patroon_id | |
| schema_id | rekeningschema |
| account_group_id **of** account_id | verdichting of rekening (precies één gevuld) |
| org_unit_id | nullable = hele organisatie; gevuld = deze eenheid **en alles eronder** |
| kostendrager_value_id, subsidie_value_id | nullable |
| geldig_vanaf, geldig_tot | jaar/maand; nullable = onbegrensd |
| overrides | JSON, nullable: per-toewijzing afwijkingen van het template (bv. andere `betaaldag`) |

**Resolutie (meest specifieke regel wint)** — per (budget_line, periode) worden alle geldige
toewijzingen verzameld en gescoord, hoogste score wint:

| criterium | punten |
|---|---|
| op `account` (i.p.v. verdichting) | +1000 |
| verdichting: per niveau dieper in de boom | +10 per niveau |
| `org_unit` gevuld | +100, plus +1 per niveau diepte van de eenheid |
| kostendrager gevuld | +50 |
| subsidie gevuld | +50 |

Gelijke score = configuratiefout → validatiemelding (geen stille keuze).
Geen enkele toewijzing → systeemdefault `GELIJK_MAAND`, met signalering "geen patroon".
Dit spiegelt Futuro's `LoonDoorvertaling` ("de meest specifieke regel wint") en de overerving
van `bekostigingssystematiek` in de org-boom.

#### `verplichting` (contract)
Een concreet, bekend contract dat de begroting voor zijn deel vervangt.

| veld | toelichting |
|---|---|
| naam, leverancier/relatie | bv. "Energiecontract Vattenfall 2026–2028" |
| account_id, org_unit_id, dimensies | waar het contract op drukt |
| patroon_id | meestal VAST_TERMIJN of VOORSCHOT_MET_AFREKENING |
| termijnbedrag | per termijn |
| startdatum, einddatum | |
| verwacht_jaarbedrag | voor de afrekening (verschil = afrekening) |
| indexatie_pct, indexatiemaand | |
| vervangt_begroting | bool, default true: het begrote bedrag op dezelfde rekening × eenheid wordt tot het contractbedrag "opgemaakt" |

#### `kasstroomcategorie`
Eigen indeling van het kasstroomoverzicht (boom), standaard:
Operationeel (Rijksbijdragen, Overige overheidsbijdragen, Overige baten, Personeel, Huisvesting,
Overige lasten), Investeringen, Financiering.
Koppeling via `kasstroomcategorie_toewijzing` (account_group_id of account_id → categorie),
met dezelfde specifiekste-wint-regel (zonder org-dimensie).

#### `liquiditeitsprognose`
| veld | toelichting |
|---|---|
| naam | bv. "Prognose december 2026" |
| budget_version_id | basisbegroting |
| peildatum | grens realisatie ↔ prognose |
| horizon_maanden | default 18; meerjarig tot `horizon_jaren` van de begroting |
| weken_detail | default 13: eerste n weken op weekniveau |
| scenario_id | nullable |
| status | CONCEPT / DEFINITIEF (definitief = bevroren snapshot) |
| berekend_op | |

#### `kasstroom_regel` (uitkomst, gematerialiseerd)
prognose_id, datum, bankrekening_id (nullable = niet toegewezen), account_id, org_unit_id,
dimensies, kasstroomcategorie_id, bedrag, **herkomst** (REALISATIE / OPEN_POST / VERPLICHTING /
BEGROTING / AFGELEID / HANDMATIG), herkomst_id, patroon_id.
Bij status DEFINITIEF worden de regels bevroren → snapshots vergelijken ("hoe dachten we er in maart over?").

#### `scenario` en `scenario_mutatie`
Scenario = set mutaties op de basisprognose: % op een verdichting/rekening × eenheid × periode
(bv. leerlingendaling −3 % op Rijksbijdragen vanaf 2027-08), vast bedrag, of patroonwissel.

#### `handmatige_correctie`
Losse kasstroom op datum (bv. verwachte grote nabetaling), met verplichte toelichting.

---

## 4. Rekenmotoren (`app/engines/`)

Alle engines zijn pure functies op dataclasses; de routers laden data en schrijven resultaten.

### 4.1 `patroon_resolver.py`
Input: budget_lines (met account, groepspad, org-pad, dimensies), toewijzingen.
Output: per (line, jaar, maand) het effectieve patroon + gemergde overrides.
Tests: overerving door de org-boom, account wint van verdichting, conflict-detectie, geldigheid in de tijd.

### 4.2 `kasstroom_generator.py`
Vertaalt begrote maandbedragen (lasten/baten) naar kasstromen per patroon:
- teken: baten (OPBRENGSTEN, credit) = ontvangst (+), lasten (KOSTEN, debet) = uitgave (−);
- ACTIVA-rekeningen met `soort = INVESTERINGEN` en `investment`-records → uitgave in aanschafmaand;
- `NIET_KAS` → niets; afschrijvingsrekeningen van `investment_category` krijgen automatisch `NIET_KAS`;
- btw-opslag en optioneel btw-afdracht als aparte AFGELEID-stroom;
- datumbepaling: periode + vertraging_maanden → betaaldag (of maandeinde) + vertraging_dagen,
  doorgeschoven naar de eerstvolgende werkdag.

### 4.3 `netting.py` — opmaken van de begroting (geen dubbeltelling)
Per sleutel (account × org_unit × dimensies × periode):
`prognose_rest = max(0, begrote kasstroom − gerealiseerd − open posten − verplichtingen)` (met teken).
- Vóór de peildatum telt alleen realisatie; begroting van verstreken perioden vervalt
  (instelbaar: *inhaal* — niet-gerealiseerd begroot bedrag doorschuiven naar de volgende periode).
- Open posten verschijnen op (verwachte) vervaldatum; vervallen open posten op peildatum + n dagen (instelling).
- Verplichtingen met `vervangt_begroting` maken de begroting op dezelfde sleutel op.

### 4.4 `afgeleid.py`
Na de primaire stromen: AFGELEID-patronen (sociale lasten, loonheffing, btw) berekenen op de
kasstromen van hun basis, met eigen vertraging. Cyclusdetectie op basis-verwijzingen.

### 4.5 `saldo.py`
Beginsaldo per bankrekening op peildatum + cumulatieve kasstromen → saldoverloop per dag/week/maand;
signalering t.o.v. minimum_saldo en kredietlimiet; kengetallen (zie §7).

### 4.6 `matching.py` (realisatie)
Bankmutaties ↔ open posten (bedrag + referentie/factuurnummer + relatie) en ↔ verplichtingen
(tegenrekening + bedrag ± tolerantie); daarna classificatieregels; rest = ONBEKEND (werklijst).

---

## 5. Imports en uitwisseling

| Import | Formaat (v1) | Later |
|---|---|---|
| Bank | CAMT.053 (XML), MT940, CSV | PSD2-koppeling |
| Grootboekmutaties | CSV/Excel met mapping (`import_mapping`); XAF-auditfile | API's AFAS, Exact, Visma, Quinkslag |
| Open posten | CSV/Excel | API's |
| Begroting | **Excel/CSV in Futuro-vorm** (zie hieronder) | — |
| Futuro | export-JSON van een `budget_version` | directe API |

### 5.1 Uitwisselformaat begroting (natuurlijke sleutels)
Eén rij per begrotingsbedrag:

| kolom | voorbeeld | sleutel naar |
|---|---|---|
| schema | EFJ | `rekeningschema.code` |
| grootboek | 4110 | `account.nummer` |
| kostenplaats | 01AB-100 | `org_unit.code` |
| kostendrager | (leeg) | `dimension_value.code` (kind KOSTENDRAGER) |
| subsidie | NPO | `dimension_value.code` (kind SUBSIDIE) |
| jaar | 2027 | |
| maand | 1..12 (leeg = jaarbedrag → gelijk verdeeld) | |
| bedrag | 12500.00 | |
| looncomponent | VAK | optioneel, zie §5.2 |

Dezelfde vorm voor standalone-klanten (Excel-sjabloon) en voor de Futuro-export.
Onbekende sleutels → importfout per regel met voorstel (aanmaken / koppelen / overslaan).
Stamdata (org-boom, rekeningschema, dimensies) is apart importeerbaar in hetzelfde Excel-formaat
als Futuro (`Organisatiestructuur.xlsx`, `Rekeningschema met EFJ coderingen.xlsx`, RGS-import).

### 5.2 Loonkosten
Futuro rekent vakantiegeld en eindejaarsuitkering als lasten per maand. Voor de kasstroom moet
vakantiegeld naar **mei**, de eindejaarsuitkering naar **december**, en loonheffing/premies
(ABP, sociale fondsen) naar de **maand erna**. Twee routes, beide ondersteunen:
1. componenten staan in Futuro (via `LoonDoorvertaling`) op **eigen grootboekrekeningen** →
   gewone patroontoewijzing per rekening;
2. de export bevat de kolom `looncomponent` (BRUTO, VAK, EJU, …) → `patroon_toewijzing` krijgt
   een optioneel veld `looncomponent_code`.

---

## 6. Onderwijs-standaardinrichting (seed)

Meegeleverd als systeempatronen + standaardtoewijzingen op EFJ-verdichtingen
(bedragen/percentages **instelbaar**, standaarden te verifiëren met de klant):

| EFJ-gebied | Standaardpatroon |
|---|---|
| 3.1 Rijksbijdragen OCW | PROFIEL volgens DUO-betaalritme (maandprofiel als parameter per jaar) |
| 3.2 Overige overheidsbijdragen | VAST_TERMIJN / per beschikking |
| 3.5 Overige baten (ouderbijdragen) | PROFIEL (piek sept/okt) |
| 4.1 Personeelslasten – brutoloon | GELIJK_MAAND, betaaldag ~25e |
| vakantiegeld | EENMALIG mei |
| eindejaarsuitkering | EENMALIG december |
| loonheffing / sociale premies / ABP | AFGELEID, vertraging 1 maand |
| 4.2 Afschrijvingen | NIET_KAS |
| 4.3 Huisvesting – energie | VOORSCHOT_MET_AFREKENING |
| 4.3 dotatie onderhoudsvoorziening | NIET_KAS (uitgaven via MJOP-verplichtingen/investeringen) |
| 4.4 Overige lasten | GELIJK_MAAND, vertraging 30 dagen |
| btw | onderwijs: `btw_pct` = 0 (begroting is incl. btw, geen afdracht) |

Overige onderwijs-specifieke functies:
- consolidatie per bestuur met drill-down naar school/BRIN en kostenplaats;
- subsidies: vooruit ontvangen, risico op terugbetaling als aparte (scenario)stroom;
- kengetallen met signaleringswaarden (liquiditeit/current ratio, signaleringswaarde bovenmatig
  eigen vermogen van de Inspectie) — waarden als **parameters**, niet hardcoded;
- meerjarige horizon (aansluitend op `horizon_jaren`) voor de continuïteitsparagraaf.

---

## 7. Functionaliteit en schermen

1. **Dashboard** — saldoverloop (D3, lijn met band minimum_saldo/kredietlimiet), laagste punt
   en datum, kengetallen, signaleringen ("geen patroon", ongeclassificeerde mutaties, conflicten).
2. **Liquiditeitsbegroting** — matrix: kasstroomcategorie → verdichting → rekening × perioden
   (13 weken, dan maanden, dan jaren); filter op kostenplaats (locatiebalk zoals Futuro);
   per cel drill-down naar herkomst (realisatie / open post / verplichting / begroting+patroon).
3. **Patronen** — templatebeheer + toewijzingsboom (rekeningschema links, org-boom rechts);
   bij elke rekening zichtbaar welk patroon effectief geldt en *waarom* (welke toewijzing won).
   Voorbeeldweergave: begroot maandbedrag vs. resulterende kasstroom.
4. **Verplichtingen** — contractenlijst met looptijd-tijdlijn.
5. **Bank & realisatie** — import, saldi, werklijst ongeclassificeerde mutaties, classificatieregels.
6. **Open posten** — import, ouderdomsanalyse, verwachte betaaldatum aanpassen.
7. **Begrotingen** — import (Excel/Futuro), versies, vergelijking.
8. **Scenario's** — mutaties beheren, scenario naast basis tonen.
9. **Prognoses** — berekenen, definitief maken (snapshot), twee snapshots vergelijken met
   afwijkingsanalyse per categorie/herkomst.
10. **Rapportage/export** — kasstroomoverzicht in jaarverslag-indeling, PDF voor bestuur/RvT, Excel.
11. **Beheer** — organisatie, gebruikers/rollen/2FA, rekeningschema, org-boom, dimensies, parameters.

Rollen (subset Futuro): BESTUURDER (alles lezen, prognose definitief maken), CONTROLLER
(alles inrichten en berekenen — nieuw), DIRECTEUR (eigen org-subtree lezen), TOEZICHTHOUDER
(alleen-lezen definitieve prognoses — nieuw), BEHEERDER.

---

## 8. Fasering

**Fase 1 — kern (MVP)**
- Scaffold (backend/frontend/docker-compose) gelijk aan Futuro; auth met 2FA.
- Gedeelde stamdata-modellen + import van org-boom en rekeningschema (EFJ-seed).
- Begrotingsimport (Excel in uitwisselformaat).
- Bankrekeningen + handmatig beginsaldo.
- Patronen (alle soorten) + toewijzing + resolver met tests.
- Kasstroomgenerator + saldo-engine; prognose per maand; dashboard + matrix.

**Fase 2 — realisatie**
- CAMT.053-import, grootboekmutatie-import, open posten, netting, matching, classificatieregels.
- Weekniveau voor de eerste 13 weken. Verplichtingen.

**Fase 3 — sturing**
- Scenario's, snapshots + vergelijking, kengetallen/signalering, PDF/Excel-rapportage.

**Fase 4 — koppelingen**
- Futuro-API, PSD2, boekhoudpakketten (AFAS/Exact/Visma/Quinkslag), RGS-sectorprofielen voor MKB/zorg.

---

## 9. Conventies voor de bouw

- Nederlandse domeinnamen in models en UI (zoals Futuro); Engelse technische termen mogen.
- Elke engine heeft pytest-tests met handgerekende voorbeelden (o.a. energievoorschot met
  jaarafrekening, vakantiegeld in mei, loonheffing m+1, conflicterende toewijzingen).
- Geen `float` voor geld. Afronding pas bij presentatie; som van verdeelde termijnen moet exact
  gelijk zijn aan het jaarbedrag (restcent in laatste termijn).
- Gedeelde tabellen zijn bit-compatibel met Futuro; wijzigingen eraan documenteren in
  `docs/futuro-compat.md`.
- Alle mutaties via de API worden gelogd in `audit_log`.

---

## 10. Open vragen

1. Precies DUO-betaalritme per sector/jaar: als parameter onderhouden of importeren?
2. Wordt Klepsy multi-tenant SaaS vanaf dag 1, of eerst lokaal zoals Futuro?
3. Gedeelde stamdata: op termijn één gedeelde database/service met Futuro, of blijvend kopieën + sync?
4. Welke boekhoudpakketten eerst (AFAS en Exact zijn gangbaar in het onderwijs)?
5. Rente op saldi/krediet meerekenen (schatkistbankieren / BNG)?
6. Toezichthoudersportaal als aparte rol of als gedeelde link per definitieve prognose?
