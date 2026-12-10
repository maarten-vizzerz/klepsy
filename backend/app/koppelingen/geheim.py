"""Versleuteling van koppelingsgeheimen (tokens) in rust. Fernet = AES-128-CBC + HMAC-SHA256.

De sleutel komt uit KLEPSY_KOPPELING_SLEUTEL; zonder die instelling wordt hij afgeleid van
KLEPSY_SECRET_KEY (alleen voor ontwikkeling: wie de sessiesleutel roteert, moet tokens opnieuw
invoeren). Ontsleutelde tokens verlaten de server nooit: de API meldt alleen óf er een token is.
"""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from ..config import settings


class GeheimFout(ValueError):
    pass


def _fernet() -> Fernet:
    sleutel = settings.koppeling_sleutel
    if not sleutel:
        sleutel = base64.urlsafe_b64encode(hashlib.sha256(
            b"klepsy-koppeling:" + settings.secret_key.encode()).digest()).decode()
    return Fernet(sleutel.encode())


def versleutel(tekst: str) -> str:
    return _fernet().encrypt(tekst.encode()).decode()


def ontsleutel(versleuteld: str) -> str:
    try:
        return _fernet().decrypt(versleuteld.encode()).decode()
    except InvalidToken:
        raise GeheimFout("Het opgeslagen token kan niet worden ontsleuteld (sleutel gewijzigd?); "
                         "voer het token opnieuw in.") from None
