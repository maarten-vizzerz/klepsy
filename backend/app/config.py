"""Applicatie-instellingen. Alles lokaal, defaults werken out-of-the-box."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KLEPSY_", env_file=".env", extra="ignore")

    # Database — sluit aan op docker-compose (poort 5545 om lokale 5432 en Futuro (5544) niet te storen)
    database_url: str = "postgresql+psycopg://klepsy:klepsy@localhost:5545/klepsy"

    # Sessie-cookie ondertekening. In productie via env overschrijven.
    secret_key: str = "dev-only-change-me-please-0123456789abcdef"
    session_cookie: str = "klepsy_session"
    session_max_age: int = 60 * 60 * 8  # 8 uur
    # Secure-vlag op de sessiecookie (alleen over HTTPS). Lokaal False, in productie True.
    session_https_only: bool = False

    # 2FA
    totp_issuer: str = "Klepsy"
    # Tweestapsverificatie verplicht voor controller en beheerder. Alleen lokaal (dev.sh) uit.
    twee_factor_verplicht: bool = True
    # Tijdelijk wachtwoord bij de eerste keer inloggen verplicht wijzigen. Uit = het tijdelijke
    # wachtwoord blijft gewoon werken (bijv. op een demo-omgeving).
    wachtwoord_wijzigen_verplicht: bool = True
    # Minimale lengte van een zelfgekozen wachtwoord
    wachtwoord_min_lengte: int = 12

    # Uploads (onderbouwing-bijlagen) worden als bytes in de DB bewaard (lokaal, simpel).
    max_upload_mb: int = 25

    # Versleuteling van koppelingsgeheimen (AFAS-token): een Fernet-sleutel (32 bytes base64).
    # Leeg = afgeleid van secret_key (alleen voor ontwikkeling). Wijzigen = tokens opnieuw invoeren.
    koppeling_sleutel: str = ""

    # Time-out per aanroep naar externe koppelingen (seconden)
    koppeling_timeout: float = 60.0

    cors_origins: list[str] = ["http://localhost:5174", "http://127.0.0.1:5174"]


settings = Settings()
