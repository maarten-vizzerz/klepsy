"""
Datamodel van Klepsy.

DEEL 1 — gedeelde stamdata, één-op-één overgenomen uit Futuro (`backend/app/models.py`):
         zelfde tabelnamen, kolommen, typen en semantiek. Wijzigingen hieraan eerst afstemmen
         met Futuro en vastleggen in docs/futuro-compat.md. Bewust NIET overgenomen: formatie,
         contracten/betrekkingen, salaristabellen, looncomponenten, bekostiging (Futuro-domein).
DEEL 2 — kasstroomlaag (nieuw in Klepsy, ONTWERP §3.2).

Enums staan in app/enums.py (zodat engines ze zonder SQLAlchemy kunnen gebruiken) en worden hier
opnieuw geëxporteerd, zodat `from app.models import Role` blijft werken zoals in Futuro.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import JSON as SA_JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .enums import (  # noqa: F401  (her-export)
    DC,
    AccountSoort,
    AccountType,
    AfasOmgeving,
    Bekostigingssystematiek,
    ClassificatieBron,
    DimensionKind,
    Frequentie,
    Granulariteit,
    GroupLevel,
    Herkomst,
    ImportBron,
    InvestmentStatus,
    KoppelingSoort,
    OpenPostSoort,
    OrgLevel,
    PatroonSoort,
    PrognoseStatus,
    Role,
    SaldoBron,
    ScenarioMutatieSoort,
    SchoolType,
    Sector,
    VersionStatus,
    VersionType,
)


def _enum(py_enum, name):
    """Sla enums op als varchar (native_enum=False) -> geen Postgres-enum-migraties nodig."""
    return Enum(py_enum, native_enum=False, length=40, name=name, validate_strings=True)


# =========================================================================== #
# =========================================================================== #
#  DEEL 1 — GEDEELDE STAMDATA (kopie Futuro)
# =========================================================================== #
# =========================================================================== #

# --------------------------------------------------------------------------- #
# Tenancy & auth
# --------------------------------------------------------------------------- #
class Organization(Base):
    __tablename__ = "organization"
    id: Mapped[int] = mapped_column(primary_key=True)
    naam: Mapped[str] = mapped_column(String(200))
    sector: Mapped[Sector] = mapped_column(_enum(Sector, "sector"), default=Sector.ONDERWIJS)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    naam: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(_enum(Role, "role"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    recovery_codes: Mapped[list | None] = mapped_column(SA_JSON, nullable=True)  # gehashte codes
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    scopes: Mapped[list[UserScope]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserScope(Base):
    """Rechten op een org-subtree en/of een tak van het rekeningschema."""
    __tablename__ = "user_scope"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    account_group_id: Mapped[int | None] = mapped_column(ForeignKey("account_group.id"), nullable=True)
    can_write: Mapped[bool] = mapped_column(Boolean, default=False)

    user: Mapped[User] = relationship(back_populates="scopes")


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[dict | None] = mapped_column(SA_JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --------------------------------------------------------------------------- #
# Organisatiestructuur
# --------------------------------------------------------------------------- #
class OrgUnit(Base):
    __tablename__ = "org_unit"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    naam: Mapped[str] = mapped_column(String(250))
    code: Mapped[str | None] = mapped_column(String(60), nullable=True)      # kostenplaats-code
    level: Mapped[OrgLevel] = mapped_column(_enum(OrgLevel, "org_level"))
    brin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    school_type: Mapped[SchoolType | None] = mapped_column(_enum(SchoolType, "school_type"), nullable=True)
    # None = erft van de bovenliggende eenheid; gevuld = geldt voor deze eenheid en alles eronder
    bekostigingssystematiek: Mapped[Bekostigingssystematiek | None] = mapped_column(
        _enum(Bekostigingssystematiek, "bekostigingssystematiek"), nullable=True)
    begrootbaar: Mapped[bool] = mapped_column(Boolean, default=True)         # 'rode tekst' = False
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    parent: Mapped[OrgUnit | None] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list[OrgUnit]] = relationship(back_populates="parent", order_by="OrgUnit.sort_order")


# --------------------------------------------------------------------------- #
# Rekeningschema
# --------------------------------------------------------------------------- #
class Rekeningschema(Base):
    """Een rekeningschema binnen de organisatie (bv. EFJ voor onderwijs, RGS voor een andere sector).
    Elke verdichting en grootboekrekening hoort bij precies één schema; welke eenheid in welk schema
    begroot volgt uit haar bekostigingssystematiek (zie SystematiekSchema)."""
    __tablename__ = "rekeningschema"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_rekeningschema_code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    code: Mapped[str] = mapped_column(String(20))                 # korte naam, bv. "EFJ"
    naam: Mapped[str] = mapped_column(String(120))
    stelsel: Mapped[str] = mapped_column(String(20), default="EIGEN")   # EFJ | RGS | EIGEN
    standaard: Mapped[bool] = mapped_column(Boolean, default=False)     # voor eenheden zonder gekoppeld schema
    # verdichtingscodes voor de dashboard-kengetallen (personele lasten / afschrijvingen)
    personeel_code: Mapped[str | None] = mapped_column(String(30), nullable=True)
    afschrijving_code: Mapped[str | None] = mapped_column(String(30), nullable=True)


class SystematiekSchema(Base):
    """Per organisatie: welke bekostigingssystematiek (sector) in welk rekeningschema begroot."""
    __tablename__ = "systematiek_schema"
    __table_args__ = (UniqueConstraint("organization_id", "systematiek", name="uq_systematiek_schema"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    systematiek: Mapped[Bekostigingssystematiek] = mapped_column(
        _enum(Bekostigingssystematiek, "bekostigingssystematiek"))
    schema_id: Mapped[int] = mapped_column(ForeignKey("rekeningschema.id"))


class AccountGroup(Base):
    """Verdichtingsboom (Hoofd -> Sub -> Verdichting -> Specificatie). Volledig bewerkbaar."""
    __tablename__ = "account_group"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    schema_id: Mapped[int] = mapped_column(ForeignKey("rekeningschema.id"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("account_group.id"), nullable=True)
    naam: Mapped[str] = mapped_column(String(250))
    code: Mapped[str | None] = mapped_column(String(60), nullable=True)      # eigen code
    efj_code: Mapped[str | None] = mapped_column(String(30), nullable=True)  # bv. 3.1.1
    level: Mapped[GroupLevel] = mapped_column(_enum(GroupLevel, "group_level"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    parent: Mapped[AccountGroup | None] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list[AccountGroup]] = relationship(back_populates="parent", order_by="AccountGroup.efj_code")


class Account(Base):
    __tablename__ = "account"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    schema_id: Mapped[int] = mapped_column(ForeignKey("rekeningschema.id"), index=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("account_group.id"), nullable=True)
    nummer: Mapped[str] = mapped_column(String(20), index=True)
    omschrijving: Mapped[str] = mapped_column(String(250))
    type: Mapped[AccountType] = mapped_column(_enum(AccountType, "account_type"))
    soort: Mapped[AccountSoort] = mapped_column(_enum(AccountSoort, "account_soort"), default=AccountSoort.OVERIGE)
    dc: Mapped[DC] = mapped_column(_enum(DC, "dc"), default=DC.D)
    btw_toestaan: Mapped[bool] = mapped_column(Boolean, default=False)
    actief: Mapped[bool] = mapped_column(Boolean, default=True)


class Dimension(Base):
    __tablename__ = "dimension"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    naam: Mapped[str] = mapped_column(String(120))
    kind: Mapped[DimensionKind] = mapped_column(_enum(DimensionKind, "dimension_kind"))

    values: Mapped[list[DimensionValue]] = relationship(back_populates="dimension", cascade="all, delete-orphan")


class DimensionValue(Base):
    __tablename__ = "dimension_value"
    id: Mapped[int] = mapped_column(primary_key=True)
    dimension_id: Mapped[int] = mapped_column(ForeignKey("dimension.id"))
    code: Mapped[str] = mapped_column(String(40))
    naam: Mapped[str] = mapped_column(String(200))
    actief: Mapped[bool] = mapped_column(Boolean, default=True)

    dimension: Mapped[Dimension] = relationship(back_populates="values")


# --------------------------------------------------------------------------- #
# Begroting
# --------------------------------------------------------------------------- #
class BudgetVersion(Base):
    __tablename__ = "budget_version"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    naam: Mapped[str] = mapped_column(String(200))
    type: Mapped[VersionType] = mapped_column(_enum(VersionType, "version_type"), default=VersionType.BEGROTING)
    basisjaar: Mapped[int] = mapped_column(Integer)                       # eerste begrotingsjaar
    horizon_jaren: Mapped[int] = mapped_column(Integer, default=4)        # meerjaren
    status: Mapped[VersionStatus] = mapped_column(_enum(VersionStatus, "version_status"), default=VersionStatus.CONCEPT)
    granulariteit: Mapped[Granulariteit] = mapped_column(_enum(Granulariteit, "granulariteit"), default=Granulariteit.HOOGOVER)
    # aparte switches: begroot deze versie de formatie resp. de investeringen op DETAIL of HOOGOVER?
    formatie_granulariteit: Mapped[Granulariteit] = mapped_column(
        _enum(Granulariteit, "formatie_granulariteit"), default=Granulariteit.DETAIL)
    investeringen_granulariteit: Mapped[Granulariteit] = mapped_column(
        _enum(Granulariteit, "investeringen_granulariteit"), default=Granulariteit.DETAIL)
    ingediend_op: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ingediend_door_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)
    # Loonkosten-doorrekening: staat de geboekte loonkostenregels achter op de huidige formatie/parameters?
    loonkosten_stale: Mapped[bool] = mapped_column(Boolean, default=True)
    loonkosten_gegenereerd_op: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    lines: Mapped[list[BudgetLine]] = relationship(back_populates="version", cascade="all, delete-orphan")

    @property
    def vergrendeld(self) -> bool:
        return self.status in (VersionStatus.INGEDIEND, VersionStatus.VASTGESTELD, VersionStatus.VERGRENDELD)


class BudgetLine(Base):
    """Laagste invoerniveau: boeking op een begrotingscijfer per org-eenheid x grootboek x dimensies."""
    __tablename__ = "budget_line"
    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("budget_version.id"))
    org_unit_id: Mapped[int] = mapped_column(ForeignKey("org_unit.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id"))
    kostendrager_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    subsidie_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    bron: Mapped[str] = mapped_column(String(30), default="handmatig")  # handmatig|loonkosten|afschrijving|bekostiging|allocatie
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    version: Mapped[BudgetVersion] = relationship(back_populates="lines")
    amounts: Mapped[list[BudgetAmount]] = relationship(back_populates="line", cascade="all, delete-orphan")


class BudgetAmount(Base):
    __tablename__ = "budget_amount"
    __table_args__ = (UniqueConstraint("line_id", "jaar", "maand", name="uq_amount_line_period"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("budget_line.id"))
    jaar: Mapped[int] = mapped_column(Integer)
    maand: Mapped[int] = mapped_column(Integer)  # 1..12
    bedrag: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)

    line: Mapped[BudgetLine] = relationship(back_populates="amounts")


# --------------------------------------------------------------------------- #
# Onderbouwing
# --------------------------------------------------------------------------- #
class Explanation(Base):
    """Onderbouwing — koppelbaar aan wat dan ook (polymorf). DE differentiator."""
    __tablename__ = "explanation"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    entity_type: Mapped[str] = mapped_column(String(40))   # budget_line|budget_version|org_unit|account|investment|...
    entity_id: Mapped[int] = mapped_column(Integer)
    tekst: Mapped[str] = mapped_column(Text)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    attachments: Mapped[list[Attachment]] = relationship(back_populates="explanation", cascade="all, delete-orphan")


class Attachment(Base):
    __tablename__ = "attachment"
    id: Mapped[int] = mapped_column(primary_key=True)
    explanation_id: Mapped[int] = mapped_column(ForeignKey("explanation.id"))
    bestandsnaam: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str] = mapped_column(String(120))
    grootte: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    explanation: Mapped[Explanation] = relationship(back_populates="attachments")


# --------------------------------------------------------------------------- #
# Investeringen & balans
# --------------------------------------------------------------------------- #
class InvestmentCategory(Base):
    """Activagroep: soort investering (gebouwen, meubilair, ICT …) met eigen balans- en
    exploitatierekeningen, indicatieve afschrijvingstermijn en indexatie voor herinvesteringen."""
    __tablename__ = "investment_category"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    code: Mapped[str | None] = mapped_column(String(20), nullable=True)   # bv. 1220 — koppelvlak import
    naam: Mapped[str] = mapped_column(String(160))
    afschrijvingstermijn_maanden: Mapped[int] = mapped_column(Integer, default=60)
    restwaarde_pct: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=0)
    indexatie_pct: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=0)   # jaarlijkse indexatie herinvestering
    activa_account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    cum_afschrijving_account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    afschrijvingslast_account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)


class Investment(Base):
    """Investering/activum. is_realisatie=True = activa-register (uit de administratie, versie-
    onafhankelijk); anders begroot in de versie `version_id`."""
    __tablename__ = "investment"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    org_unit_id: Mapped[int] = mapped_column(ForeignKey("org_unit.id"))
    category_id: Mapped[int] = mapped_column(ForeignKey("investment_category.id"))
    version_id: Mapped[int | None] = mapped_column(ForeignKey("budget_version.id"), nullable=True)  # None = register
    is_realisatie: Mapped[bool] = mapped_column(Boolean, default=False)
    activacode: Mapped[str | None] = mapped_column(String(40), nullable=True)
    omschrijving: Mapped[str] = mapped_column(String(250))
    bedrag: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    aanschaf_jaar: Mapped[int] = mapped_column(Integer)
    aanschaf_maand: Mapped[int] = mapped_column(Integer)
    termijn_maanden: Mapped[int | None] = mapped_column(Integer, nullable=True)   # override activagroep
    restwaarde: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    status: Mapped[InvestmentStatus] = mapped_column(_enum(InvestmentStatus, "investment_status"), default=InvestmentStatus.CONCEPT)
    herinvestering_van_id: Mapped[int | None] = mapped_column(ForeignKey("investment.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BalanceEntry(Base):
    """Doorlopende balans — geen jaarafsluiting. Beginbalans + mutaties."""
    __tablename__ = "balance_entry"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id"))
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    jaar: Mapped[int] = mapped_column(Integer)
    maand: Mapped[int] = mapped_column(Integer, default=1)
    bedrag: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    is_beginbalans: Mapped[bool] = mapped_column(Boolean, default=False)
    toelichting: Mapped[str | None] = mapped_column(String(250), nullable=True)


# --------------------------------------------------------------------------- #
# Import
# --------------------------------------------------------------------------- #
class ImportBatch(Base):
    __tablename__ = "import_batch"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    bron: Mapped[ImportBron] = mapped_column(_enum(ImportBron, "import_bron"))
    bestandsnaam: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="nieuw")
    verwerkt: Mapped[bool] = mapped_column(Boolean, default=False)
    aantal_regels: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportMapping(Base):
    __tablename__ = "import_mapping"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    bron: Mapped[ImportBron] = mapped_column(_enum(ImportBron, "mapping_bron"))
    extern_veld: Mapped[str] = mapped_column(String(120))
    intern_veld: Mapped[str] = mapped_column(String(120))
    transform: Mapped[dict | None] = mapped_column(SA_JSON, nullable=True)


# =========================================================================== #
# =========================================================================== #
#  DEEL 2 — KASSTROOMLAAG (nieuw in Klepsy, ONTWERP §3.2)
# =========================================================================== #
# =========================================================================== #
def _exact_een(a: str, b: str, name: str) -> CheckConstraint:
    """Precies één van twee kolommen gevuld (verdichting óf rekening)."""
    return CheckConstraint(f"({a} IS NULL) <> ({b} IS NULL)", name=name)


# --------------------------------------------------------------------------- #
# Aanvulling op de gedeelde begroting
# --------------------------------------------------------------------------- #
class BudgetLineKenmerk(Base):
    """Klepsy-eigen aanvulling (1:1) op `budget_line`, zodat de gedeelde tabel ongewijzigd blijft.
    `looncomponent_code` (BRUTO, VAK, EJU, PENS, SOC, …) uit de kolom `looncomponent` van het
    uitwisselformaat (ONTWERP §5.2, route 2)."""
    __tablename__ = "budget_line_kenmerk"
    budget_line_id: Mapped[int] = mapped_column(ForeignKey("budget_line.id", ondelete="CASCADE"), primary_key=True)
    looncomponent_code: Mapped[str | None] = mapped_column(String(40), nullable=True)


# --------------------------------------------------------------------------- #
# Bank
# --------------------------------------------------------------------------- #
class Bankrekening(Base):
    __tablename__ = "bankrekening"
    __table_args__ = (UniqueConstraint("organization_id", "iban", name="uq_bankrekening_iban"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    iban: Mapped[str] = mapped_column(String(34))
    naam: Mapped[str] = mapped_column(String(200))                  # bv. "Betaalrekening BNG"
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)  # eigenaar
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id"))  # grootboekrekening liquide middelen
    kredietlimiet: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)  # rekening-courant (positief)
    minimum_saldo: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)  # eigen signaalgrens
    is_spaarrekening: Mapped[bool] = mapped_column(Boolean, default=False)  # niet 'direct beschikbaar'
    actief: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class BankSaldo(Base):
    __tablename__ = "bank_saldo"
    __table_args__ = (UniqueConstraint("bankrekening_id", "datum", name="uq_bank_saldo_datum"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    bankrekening_id: Mapped[int] = mapped_column(ForeignKey("bankrekening.id"))
    datum: Mapped[date] = mapped_column(Date)
    saldo: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    bron: Mapped[SaldoBron] = mapped_column(_enum(SaldoBron, "saldo_bron"), default=SaldoBron.HANDMATIG)
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batch.id"), nullable=True)


class BankMutatie(Base):
    """Bankmutatie (+ = ontvangst). Classificatie is nullable tot ze gematcht/geclassificeerd is.
    Dedup op (bankrekening, boekdatum, bedrag, referentie, hash omschrijving); `referentie` is
    daarom '' i.p.v. NULL (NULL's zijn in Postgres onderling verschillend)."""
    __tablename__ = "bank_mutatie"
    __table_args__ = (UniqueConstraint("bankrekening_id", "boekdatum", "bedrag", "referentie", "omschrijving_hash",
                                       name="uq_bank_mutatie_dedup"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    bankrekening_id: Mapped[int] = mapped_column(ForeignKey("bankrekening.id"), index=True)
    boekdatum: Mapped[date] = mapped_column(Date, index=True)
    valutadatum: Mapped[date | None] = mapped_column(Date, nullable=True)
    bedrag: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    tegenrekening_iban: Mapped[str | None] = mapped_column(String(34), nullable=True)
    tegenpartij_naam: Mapped[str | None] = mapped_column(String(200), nullable=True)
    omschrijving: Mapped[str | None] = mapped_column(Text, nullable=True)
    referentie: Mapped[str] = mapped_column(String(140), default="")        # end-to-end-id
    omschrijving_hash: Mapped[str] = mapped_column(String(64), default="")  # sha256-hex van omschrijving
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batch.id"), nullable=True)
    # classificatie
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    kostendrager_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    subsidie_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    open_post_id: Mapped[int | None] = mapped_column(ForeignKey("open_post.id"), nullable=True)
    verplichting_id: Mapped[int | None] = mapped_column(ForeignKey("verplichting.id"), nullable=True)
    classificatieregel_id: Mapped[int | None] = mapped_column(ForeignKey("classificatieregel.id"), nullable=True)
    classificatie_bron: Mapped[ClassificatieBron] = mapped_column(
        _enum(ClassificatieBron, "classificatie_bron"), default=ClassificatieBron.ONBEKEND)


class GrootboekMutatie(Base):
    """Realisatie op dagniveau (Futuro kent realisatie alleen per maand). Bedrag: D = +."""
    __tablename__ = "grootboek_mutatie"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    boekdatum: Mapped[date] = mapped_column(Date, index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id"), index=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    kostendrager_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    subsidie_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    bedrag: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    dagboek: Mapped[str | None] = mapped_column(String(20), nullable=True)
    boekstuk: Mapped[str | None] = mapped_column(String(40), nullable=True)
    omschrijving: Mapped[str | None] = mapped_column(String(300), nullable=True)
    relatie: Mapped[str | None] = mapped_column(String(120), nullable=True)
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batch.id"), nullable=True)


class Classificatieregel(Base):
    """Automatische toewijzing van bankmutaties aan rekening/kostenplaats. Laagste `prioriteit`
    wordt eerst geprobeerd; eerste match wint. Lege criteria matchen alles."""
    __tablename__ = "classificatieregel"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    naam: Mapped[str] = mapped_column(String(200))
    prioriteit: Mapped[int] = mapped_column(Integer, default=100)
    actief: Mapped[bool] = mapped_column(Boolean, default=True)
    # criteria
    bankrekening_id: Mapped[int | None] = mapped_column(ForeignKey("bankrekening.id"), nullable=True)
    tegenrekening_iban: Mapped[str | None] = mapped_column(String(34), nullable=True)
    tegenpartij_bevat: Mapped[str | None] = mapped_column(String(200), nullable=True)
    omschrijving_regex: Mapped[str | None] = mapped_column(String(300), nullable=True)
    bedrag_min: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    bedrag_max: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    # uitkomst
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    kostendrager_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    subsidie_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)


# --------------------------------------------------------------------------- #
# Vastliggend: open posten en verplichtingen
# --------------------------------------------------------------------------- #
class OpenPost(Base):
    """Openstaande post (momentopname op `peildatum`). `bedrag_open` is positief; het teken
    van de kasstroom volgt uit `soort` (DEBITEUR = ontvangst, CREDITEUR = uitgave)."""
    __tablename__ = "open_post"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    soort: Mapped[OpenPostSoort] = mapped_column(_enum(OpenPostSoort, "open_post_soort"))
    relatie_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    relatie_naam: Mapped[str | None] = mapped_column(String(200), nullable=True)
    factuurnummer: Mapped[str | None] = mapped_column(String(60), nullable=True)
    factuurdatum: Mapped[date | None] = mapped_column(Date, nullable=True)
    vervaldatum: Mapped[date | None] = mapped_column(Date, nullable=True)
    bedrag_open: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    kostendrager_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    subsidie_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    verwachte_betaaldatum: Mapped[date | None] = mapped_column(Date, nullable=True)  # override
    peildatum: Mapped[date] = mapped_column(Date)
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batch.id"), nullable=True)


class Verplichting(Base):
    """Concreet, bekend contract dat de begroting voor zijn deel vervangt."""
    __tablename__ = "verplichting"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    naam: Mapped[str] = mapped_column(String(200))                  # "Energiecontract Vattenfall 2026–2028"
    relatie_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    relatie_naam: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tegenrekening_iban: Mapped[str | None] = mapped_column(String(34), nullable=True)  # voor matching
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id"))
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    kostendrager_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    subsidie_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    patroon_id: Mapped[int | None] = mapped_column(ForeignKey("kasstroompatroon.id"), nullable=True)
    termijnbedrag: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    startdatum: Mapped[date] = mapped_column(Date)
    einddatum: Mapped[date | None] = mapped_column(Date, nullable=True)
    verwacht_jaarbedrag: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    indexatie_pct: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=0)
    indexatiemaand: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vervangt_begroting: Mapped[bool] = mapped_column(Boolean, default=True)
    actief: Mapped[bool] = mapped_column(Boolean, default=True)


# --------------------------------------------------------------------------- #
# Patronen
# --------------------------------------------------------------------------- #
class Kasstroompatroon(Base):
    """Herbruikbaar template dat begrote bedragen naar kasstromen vertaalt. Velden die voor een
    `soort` niet relevant zijn blijven leeg. Zie app/engines/typen.py:Patroon voor de semantiek."""
    __tablename__ = "kasstroompatroon"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_kasstroompatroon_code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    code: Mapped[str] = mapped_column(String(40))                   # bv. ENERGIE_VOORSCHOT
    naam: Mapped[str] = mapped_column(String(200))
    soort: Mapped[PatroonSoort] = mapped_column(_enum(PatroonSoort, "patroon_soort"))
    frequentie: Mapped[Frequentie | None] = mapped_column(_enum(Frequentie, "frequentie"), nullable=True)
    betaalmaanden: Mapped[list | None] = mapped_column(SA_JSON, nullable=True)     # [5] / [1,4,7,10]
    betaaldag: Mapped[int | None] = mapped_column(Integer, nullable=True)          # 1..31; None = maandeinde
    vertraging_dagen: Mapped[int] = mapped_column(Integer, default=0)
    vertraging_maanden: Mapped[int] = mapped_column(Integer, default=0)
    maandprofiel: Mapped[dict | None] = mapped_column(SA_JSON, nullable=True)      # {"1": "0.08", ...}, som = 1
    afrekenmaand: Mapped[int | None] = mapped_column(Integer, nullable=True)
    afreken_vertraging_maanden: Mapped[int | None] = mapped_column(Integer, nullable=True)
    btw_pct: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=0)
    btw_afdracht: Mapped[bool] = mapped_column(Boolean, default=False)
    basis_account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    basis_group_id: Mapped[int | None] = mapped_column(ForeignKey("account_group.id"), nullable=True)
    basis_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    systeem: Mapped[bool] = mapped_column(Boolean, default=False)   # meegeleverd, niet verwijderbaar
    actief: Mapped[bool] = mapped_column(Boolean, default=True)


class PatroonToewijzing(Base):
    """Koppelt een patroon aan een stuk van de begroting. De meest specifieke toewijzing wint
    (app/engines/patroon_resolver.py). org_unit_id geldt voor de eenheid én alles eronder."""
    __tablename__ = "patroon_toewijzing"
    __table_args__ = (_exact_een("account_group_id", "account_id", "ck_patroon_toewijzing_doel"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    patroon_id: Mapped[int] = mapped_column(ForeignKey("kasstroompatroon.id"))
    schema_id: Mapped[int] = mapped_column(ForeignKey("rekeningschema.id"))
    account_group_id: Mapped[int | None] = mapped_column(ForeignKey("account_group.id"), nullable=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    kostendrager_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    subsidie_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    looncomponent_code: Mapped[str | None] = mapped_column(String(40), nullable=True)  # ONTWERP §5.2
    vanaf_jaar: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vanaf_maand: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tot_jaar: Mapped[int | None] = mapped_column(Integer, nullable=True)       # t/m
    tot_maand: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overrides: Mapped[dict | None] = mapped_column(SA_JSON, nullable=True)     # afwijkingen van het template


# --------------------------------------------------------------------------- #
# Indeling kasstroomoverzicht
# --------------------------------------------------------------------------- #
class Kasstroomcategorie(Base):
    """Boom: Operationeel (Rijksbijdragen, …), Investeringen, Financiering."""
    __tablename__ = "kasstroomcategorie"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_kasstroomcategorie_code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("kasstroomcategorie.id"), nullable=True)
    code: Mapped[str] = mapped_column(String(40))
    naam: Mapped[str] = mapped_column(String(200))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class KasstroomcategorieToewijzing(Base):
    """Verdichting of rekening → categorie; meest specifieke wint (zonder org-dimensie)."""
    __tablename__ = "kasstroomcategorie_toewijzing"
    __table_args__ = (_exact_een("account_group_id", "account_id", "ck_kasstroomcat_toewijzing_doel"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    categorie_id: Mapped[int] = mapped_column(ForeignKey("kasstroomcategorie.id"))
    schema_id: Mapped[int] = mapped_column(ForeignKey("rekeningschema.id"))
    account_group_id: Mapped[int | None] = mapped_column(ForeignKey("account_group.id"), nullable=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)


# --------------------------------------------------------------------------- #
# Scenario's en correcties
# --------------------------------------------------------------------------- #
class Scenario(Base):
    __tablename__ = "scenario"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    naam: Mapped[str] = mapped_column(String(200))
    omschrijving: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ScenarioMutatie(Base):
    """Mutatie op de basisprognose, bv. −3 % op Rijksbijdragen vanaf 2027-08."""
    __tablename__ = "scenario_mutatie"
    __table_args__ = (_exact_een("account_group_id", "account_id", "ck_scenario_mutatie_doel"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenario.id"))
    soort: Mapped[ScenarioMutatieSoort] = mapped_column(_enum(ScenarioMutatieSoort, "scenario_mutatie_soort"))
    account_group_id: Mapped[int | None] = mapped_column(ForeignKey("account_group.id"), nullable=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    vanaf_jaar: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vanaf_maand: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tot_jaar: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tot_maand: Mapped[int | None] = mapped_column(Integer, nullable=True)
    percentage: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)   # -0.03 = −3 %
    bedrag: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    patroon_id: Mapped[int | None] = mapped_column(ForeignKey("kasstroompatroon.id"), nullable=True)


class HandmatigeCorrectie(Base):
    """Losse kasstroom op datum (bv. verwachte nabetaling). Toelichting is verplicht."""
    __tablename__ = "handmatige_correctie"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    scenario_id: Mapped[int | None] = mapped_column(ForeignKey("scenario.id"), nullable=True)  # None = basis
    datum: Mapped[date] = mapped_column(Date)
    bedrag: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    omschrijving: Mapped[str] = mapped_column(String(300))
    toelichting: Mapped[str] = mapped_column(Text)
    bankrekening_id: Mapped[int | None] = mapped_column(ForeignKey("bankrekening.id"), nullable=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    kasstroomcategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kasstroomcategorie.id"), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class KengetalParameter(Base):
    """Instelbare parameter voor kengetallen en signaleringswaarden (ONTWERP §6: als parameters,
    niet hardcoded). Ontbreekt een rij, dan geldt de standaard uit app/engines/kengetallen.py."""
    __tablename__ = "kengetal_parameter"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_kengetal_parameter"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    code: Mapped[str] = mapped_column(String(60))
    waarde: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    toelichting: Mapped[str | None] = mapped_column(Text, nullable=True)


class GebruikerBeveiliging(Base):
    """Klepsy-eigen 1-op-1-aanvulling op `app_user` (die tabel blijft bit-compatibel met Futuro):
    tijdelijk wachtwoord, sessieversie (intrekken van sessies) en deactivatie."""
    __tablename__ = "gebruiker_beveiliging"
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"), primary_key=True)
    moet_wachtwoord_wijzigen: Mapped[bool] = mapped_column(Boolean, default=False)
    sessie_versie: Mapped[int] = mapped_column(Integer, default=0)   # ophogen = alle sessies ongeldig
    wachtwoord_gewijzigd_op: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gedeactiveerd_op: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gedeactiveerd_door_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)


class Koppeling(Base):
    """Koppeling met een boekhoudpakket (fase 4). Het token staat versleuteld in de database
    (app.koppelingen.geheim) en gaat nooit terug naar de client. `instellingen` bevat de
    connectornamen, veldtoewijzingen, bankdagboeken en doorgeefrekeningen (zie
    app.koppelingen.afas_sync.STANDAARD_INSTELLINGEN)."""
    __tablename__ = "koppeling"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    soort: Mapped[KoppelingSoort] = mapped_column(_enum(KoppelingSoort, "koppeling_soort"))
    naam: Mapped[str] = mapped_column(String(200))
    omgeving_id: Mapped[str] = mapped_column(String(20))            # AFAS: omgevingsnummer, bv. 12345
    omgevingstype: Mapped[AfasOmgeving] = mapped_column(_enum(AfasOmgeving, "afas_omgeving"),
                                                         default=AfasOmgeving.PRODUCTIE)
    token_versleuteld: Mapped[str | None] = mapped_column(Text, nullable=True)
    instellingen: Mapped[dict | None] = mapped_column(SA_JSON, nullable=True)
    actief: Mapped[bool] = mapped_column(Boolean, default=True)
    laatste_sync_op: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    laatste_sync_status: Mapped[dict | None] = mapped_column(SA_JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --------------------------------------------------------------------------- #
# Prognose (uitkomst)
# --------------------------------------------------------------------------- #
class Liquiditeitsprognose(Base):
    __tablename__ = "liquiditeitsprognose"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"))
    naam: Mapped[str] = mapped_column(String(200))                  # "Prognose december 2026"
    budget_version_id: Mapped[int] = mapped_column(ForeignKey("budget_version.id"))
    peildatum: Mapped[date] = mapped_column(Date)                   # grens realisatie ↔ prognose
    horizon_maanden: Mapped[int] = mapped_column(Integer, default=18)
    weken_detail: Mapped[int] = mapped_column(Integer, default=13)
    scenario_id: Mapped[int | None] = mapped_column(ForeignKey("scenario.id"), nullable=True)
    status: Mapped[PrognoseStatus] = mapped_column(_enum(PrognoseStatus, "prognose_status"),
                                                   default=PrognoseStatus.CONCEPT)
    berekend_op: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    meldingen: Mapped[list | None] = mapped_column(SA_JSON, nullable=True)   # signalering bij de berekening
    # netting (ONTWERP §4.3)
    inhaal: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # verstreken begroting doorschuiven
    vervallen_open_post_dagen: Mapped[int] = mapped_column(Integer, default=14, server_default="14")
    netting: Mapped[dict | None] = mapped_column(SA_JSON, nullable=True)    # samenvatting laatste berekening
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    regels: Mapped[list[KasstroomRegel]] = relationship(back_populates="prognose", cascade="all, delete-orphan")


class KasstroomRegel(Base):
    """Gematerialiseerde uitkomst van een prognose; bevroren zodra de prognose DEFINITIEF is.
    `periode_jaar/maand` = de begrotingsperiode waar de stroom uit voortkomt (herleidbaarheid)."""
    __tablename__ = "kasstroom_regel"
    id: Mapped[int] = mapped_column(primary_key=True)
    prognose_id: Mapped[int] = mapped_column(ForeignKey("liquiditeitsprognose.id"), index=True)
    datum: Mapped[date] = mapped_column(Date)
    bankrekening_id: Mapped[int | None] = mapped_column(ForeignKey("bankrekening.id"), nullable=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id"), nullable=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_unit.id"), nullable=True)
    kostendrager_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    subsidie_value_id: Mapped[int | None] = mapped_column(ForeignKey("dimension_value.id"), nullable=True)
    kasstroomcategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kasstroomcategorie.id"), nullable=True)
    bedrag: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    herkomst: Mapped[Herkomst] = mapped_column(_enum(Herkomst, "herkomst"))
    herkomst_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # id in de herkomsttabel
    patroon_id: Mapped[int | None] = mapped_column(ForeignKey("kasstroompatroon.id"), nullable=True)
    toewijzing_id: Mapped[int | None] = mapped_column(ForeignKey("patroon_toewijzing.id"), nullable=True)
    periode_jaar: Mapped[int | None] = mapped_column(Integer, nullable=True)
    periode_maand: Mapped[int | None] = mapped_column(Integer, nullable=True)

    prognose: Mapped[Liquiditeitsprognose] = relationship(back_populates="regels")
