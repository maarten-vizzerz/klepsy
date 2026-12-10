"""Alle enums van Klepsy, los van de ORM zodat de engines ze kunnen importeren zonder SQLAlchemy.

Deel 1 zijn de gedeelde enums uit Futuro (`backend/app/models.py`), letterlijk overgenomen —
alleen `Role` en `ImportBron` zijn uitgebreid (zie docs/futuro-compat.md). Omdat enums als varchar
worden opgeslagen (`native_enum=False`) is uitbreiden met nieuwe waarden schema-compatibel.
Deel 2 zijn de nieuwe enums van de kasstroomlaag.
"""
from __future__ import annotations

import enum


# =========================================================================== #
# Deel 1 — gedeeld met Futuro
# =========================================================================== #
class Sector(str, enum.Enum):
    ONDERWIJS = "ONDERWIJS"
    ZORG = "ZORG"
    KINDEROPVANG = "KINDEROPVANG"


class Role(str, enum.Enum):
    BESTUURDER = "BESTUURDER"        # ziet alle begrotingen
    DIRECTEUR = "DIRECTEUR"          # stelt op en dient in voor eigen deel
    HR = "HR"                        # personele wijzigingen in de begroting
    ADMINISTRATEUR = "ADMINISTRATEUR"
    BEHEERDER = "BEHEERDER"          # systeembeheer, rechten uitdelen
    # --- Klepsy-uitbreidingen (afstemmen met Futuro) ---
    CONTROLLER = "CONTROLLER"        # alles inrichten en berekenen
    TOEZICHTHOUDER = "TOEZICHTHOUDER"  # alleen-lezen definitieve prognoses


class OrgLevel(str, enum.Enum):
    BESTUUR = "BESTUUR"
    SECTOR = "SECTOR"
    GROEP = "GROEP"
    SCHOOL = "SCHOOL"
    KOSTENPLAATS = "KOSTENPLAATS"


class SchoolType(str, enum.Enum):
    PO = "PO"
    SBAO = "SBAO"
    SO = "SO"
    VSO = "VSO"
    VO = "VO"
    MBO = "MBO"
    HBO = "HBO"
    WO = "WO"


class Bekostigingssystematiek(str, enum.Enum):
    """Welke inkomstensystematiek geldt voor een deel van de organisatie. Wordt op een
    org-eenheid gezet en erft door naar alles eronder (zie app/orgtree.py)."""
    ONDERWIJS = "ONDERWIJS"
    KINDEROPVANG = "KINDEROPVANG"
    JEUGDZORG = "JEUGDZORG"
    GEEN = "GEEN"                    # expliciet géén eigen bekostiging (bv. bestuursbureau)


class AccountType(str, enum.Enum):
    ACTIVA = "ACTIVA"
    PASSIVA = "PASSIVA"
    KOSTEN = "KOSTEN"
    OPBRENGSTEN = "OPBRENGSTEN"


class AccountSoort(str, enum.Enum):
    INVESTERINGEN = "INVESTERINGEN"
    OVERIGE = "OVERIGE"


class DC(str, enum.Enum):
    D = "D"
    C = "C"
    N = "N"


class GroupLevel(str, enum.Enum):
    HOOFDVERDICHTING = "HOOFDVERDICHTING"
    SUBVERDICHTING = "SUBVERDICHTING"
    VERDICHTING = "VERDICHTING"
    SPECIFICATIE = "SPECIFICATIE"


class DimensionKind(str, enum.Enum):
    KOSTENDRAGER = "KOSTENDRAGER"
    SUBSIDIE = "SUBSIDIE"
    PROJECT = "PROJECT"


class VersionType(str, enum.Enum):
    BEGROTING = "BEGROTING"
    PROGNOSE = "PROGNOSE"
    REALISATIE = "REALISATIE"


class VersionStatus(str, enum.Enum):
    CONCEPT = "CONCEPT"
    INGEDIEND = "INGEDIEND"
    VASTGESTELD = "VASTGESTELD"
    VERGRENDELD = "VERGRENDELD"


class Granulariteit(str, enum.Enum):
    HOOGOVER = "HOOGOVER"     # snelle begroting, jaarbedragen
    DETAIL = "DETAIL"         # per periode / grootboek / org-eenheid


class InvestmentStatus(str, enum.Enum):
    CONCEPT = "CONCEPT"          # telt mee in de begroting
    GOEDGEKEURD = "GOEDGEKEURD"  # telt mee in de begroting
    AFGEKEURD = "AFGEKEURD"      # telt NIET mee
    FRICTIE = "FRICTIE"          # nog niet in financiele administratie, telt wel mee (aparte markering)


class ImportBron(str, enum.Enum):
    FINANCIEEL = "FINANCIEEL"
    PERSONEEL = "PERSONEEL"
    # --- Klepsy-uitbreidingen (afstemmen met Futuro) ---
    BANK = "BANK"
    GROOTBOEK = "GROOTBOEK"
    OPEN_POSTEN = "OPEN_POSTEN"
    BEGROTING = "BEGROTING"
    FUTURO = "FUTURO"
    AFAS = "AFAS"


# =========================================================================== #
# Deel 2 — kasstroomlaag (nieuw in Klepsy)
# =========================================================================== #
class PatroonSoort(str, enum.Enum):
    """Hoe een begroot bedrag zich vertaalt naar kasstromen (ONTWERP §3.2)."""
    GELIJK_MAAND = "GELIJK_MAAND"                          # kasstroom volgt het maandbedrag (default)
    VAST_TERMIJN = "VAST_TERMIJN"                          # jaarbedrag gelijk over de termijnen
    VOORSCHOT_MET_AFREKENING = "VOORSCHOT_MET_AFREKENING"  # voorschotten + afrekening van het verschil
    WERKELIJK = "WERKELIJK"                                # lasten van periode t, betaald in t + vertraging
    PROFIEL = "PROFIEL"                                    # jaarbedrag volgens maandprofiel
    AFGELEID = "AFGELEID"                                  # % van de kasstroom van een basis
    EENMALIG = "EENMALIG"                                  # jaarbedrag in één maand
    NIET_KAS = "NIET_KAS"                                  # geen kasstroom


class Frequentie(str, enum.Enum):
    MAAND = "MAAND"
    KWARTAAL = "KWARTAAL"
    HALFJAAR = "HALFJAAR"
    JAAR = "JAAR"


class SaldoBron(str, enum.Enum):
    IMPORT = "IMPORT"
    HANDMATIG = "HANDMATIG"


class ClassificatieBron(str, enum.Enum):
    REGEL = "REGEL"
    GROOTBOEK = "GROOTBOEK"
    ADMINISTRATIE = "ADMINISTRATIE"   # geboekt in de administratie (koppeling); matching laat haar staan
    HANDMATIG = "HANDMATIG"
    ONBEKEND = "ONBEKEND"


class OpenPostSoort(str, enum.Enum):
    DEBITEUR = "DEBITEUR"
    CREDITEUR = "CREDITEUR"


class PrognoseStatus(str, enum.Enum):
    CONCEPT = "CONCEPT"
    DEFINITIEF = "DEFINITIEF"    # bevroren snapshot


class Herkomst(str, enum.Enum):
    """Waar een kasstroomregel vandaan komt (herleidbaarheid, ONTWERP §1.6)."""
    REALISATIE = "REALISATIE"
    OPEN_POST = "OPEN_POST"
    VERPLICHTING = "VERPLICHTING"
    BEGROTING = "BEGROTING"
    INVESTERING = "INVESTERING"
    AFGELEID = "AFGELEID"
    HANDMATIG = "HANDMATIG"
    SCENARIO = "SCENARIO"          # vast bedrag uit een scenariomutatie


class ScenarioMutatieSoort(str, enum.Enum):
    PERCENTAGE = "PERCENTAGE"        # % op verdichting/rekening × eenheid × periode
    BEDRAG = "BEDRAG"                # vast bedrag per periode
    PATROONWISSEL = "PATROONWISSEL"  # ander kasstroompatroon


class KoppelingSoort(str, enum.Enum):
    AFAS = "AFAS"


class AfasOmgeving(str, enum.Enum):
    """AFAS Profit-omgevingstype: bepaalt de host (rest / resttest / restaccept)."""
    PRODUCTIE = "PRODUCTIE"
    TEST = "TEST"
    ACCEPT = "ACCEPT"
