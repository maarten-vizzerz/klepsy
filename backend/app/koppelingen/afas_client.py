"""AFAS Profit REST-client (alleen lezen: GetConnectors en metainfo).

- Host: https://{omgeving}.rest.afas.online (test: resttest, accept: restaccept), pad /ProfitRestServices.
- Autorisatie: header `Authorization: AfasToken <base64 van het token-XML>`; een kaal token
  (alleen de data) wordt eerst in `<token><version>1</version><data>…</data></token>` gezet.
- Ophalen: /connectors/{GetConnector}?skip=&take=&filterfieldids=&filtervalues=&operatortypes=
  (meerdere filters komma-gescheiden = EN) en &orderbyfieldids=. Antwoord: {"skip", "take", "rows": [...]}.
- Getallen worden als Decimal ingelezen (nooit float voor geld).

Omgevingsnummer en connectornamen worden streng gevalideerd: ze komen in host en pad terecht.
"""
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterator, Sequence

import httpx

from ..enums import AfasOmgeving

HOSTS = {AfasOmgeving.PRODUCTIE: "rest", AfasOmgeving.TEST: "resttest", AfasOmgeving.ACCEPT: "restaccept"}
OPERATOREN = {"=": 1, ">=": 2, "<=": 3, ">": 4, "<": 5, "bevat": 6, "!=": 7, "leeg": 8, "niet_leeg": 9, "begint": 10}
MAX_PAGINAS = 2000

_OMGEVING = re.compile(r"^\d{4,8}$")
_NAAM = re.compile(r"^[A-Za-z0-9_]{1,100}$")


class AfasFout(Exception):
    """AFAS niet bereikbaar, token ongeldig, connector onbekend, of onverwacht antwoord."""


@dataclass(frozen=True)
class Filter:
    veld: str
    operator: str      # sleutel uit OPERATOREN
    waarde: str = ""


def controleer_omgeving(omgeving_id: str) -> str:
    if not _OMGEVING.fullmatch(omgeving_id or ""):
        raise AfasFout("Het AFAS-omgevingsnummer bestaat uit 4 à 8 cijfers (bv. 12345).")
    return omgeving_id


def controleer_naam(naam: str, wat: str = "connectornaam") -> str:
    if not _NAAM.fullmatch(naam or ""):
        raise AfasFout(f"Ongeldige {wat} '{naam}': alleen letters, cijfers en _.")
    return naam


def basis_url(omgeving_id: str, omgevingstype: AfasOmgeving) -> str:
    return f"https://{controleer_omgeving(omgeving_id)}.{HOSTS[omgevingstype]}.afas.online/ProfitRestServices"


def autorisatie(token: str) -> str:
    t = (token or "").strip()
    if not t:
        raise AfasFout("Er is geen AFAS-token ingesteld.")
    if not t.startswith("<token>"):
        t = f"<token><version>1</version><data>{t}</data></token>"
    return "AfasToken " + base64.b64encode(t.encode()).decode()


def filter_params(filters: Sequence[Filter]) -> dict[str, str]:
    if not filters:
        return {}
    for f in filters:
        controleer_naam(f.veld, "veldnaam")
        if f.operator not in OPERATOREN:
            raise AfasFout(f"Onbekende filteroperator '{f.operator}'")
        if "," in f.waarde:
            raise AfasFout("Een filterwaarde mag geen komma bevatten")
    return {"filterfieldids": ",".join(f.veld for f in filters),
            "filtervalues": ",".join(f.waarde for f in filters),
            "operatortypes": ",".join(str(OPERATOREN[f.operator]) for f in filters)}


class AfasClient:
    def __init__(self, omgeving_id: str, omgevingstype: AfasOmgeving, token: str, *,
                 transport: httpx.BaseTransport | None = None, timeout: float = 60.0, take: int = 1000):
        self.basis = basis_url(omgeving_id, omgevingstype)
        self.take = take
        self._http = httpx.Client(headers={"Authorization": autorisatie(token), "Accept": "application/json"},
                                  timeout=timeout, transport=transport)

    def __enter__(self) -> AfasClient:
        return self

    def __exit__(self, *exc) -> None:
        self._http.close()

    # ------------------------------------------------------------------ #
    def _get(self, pad: str, params: dict[str, Any] | None = None) -> Any:
        try:
            r = self._http.get(self.basis + pad, params=params)
        except httpx.HTTPError as e:
            raise AfasFout(f"AFAS is niet bereikbaar ({type(e).__name__}). Controleer omgevingsnummer en -type.") from None
        if r.status_code == 401:
            raise AfasFout("AFAS weigert het token (401): ongeldig, ingetrokken of voor een andere omgeving.")
        if r.status_code == 403:
            raise AfasFout("Geen toegang (403): de connector zit niet in de app connector of de gebruiker mist rechten.")
        if r.status_code == 404:
            raise AfasFout(f"Niet gevonden (404): {pad}. Bestaat de GetConnector en zit hij in de app connector?")
        if r.status_code >= 400:
            raise AfasFout(f"AFAS-fout {r.status_code}: {_melding(r)}")
        try:
            return json.loads(r.text, parse_float=Decimal)
        except ValueError:
            raise AfasFout("AFAS gaf geen geldig JSON-antwoord") from None

    def metainfo(self) -> dict:
        """{'getConnectors': [{'id', 'description'}], 'updateConnectors': [...]} — wat het token mag."""
        return self._get("/metainfo")

    def velden(self, connector: str) -> list[dict]:
        """Velden van een GetConnector: [{'id', 'label', 'dataType', ...}]."""
        res = self._get(f"/metainfo/get/{controleer_naam(connector)}")
        return list(res.get("fields") or [])

    def rijen(self, connector: str, filters: Sequence[Filter] = (), sortering: Sequence[str] = ()) -> Iterator[dict]:
        """Alle rijen, per pagina van `take` opgehaald (skip/take) tot een onvolle pagina."""
        controleer_naam(connector)
        params: dict[str, Any] = filter_params(filters)
        if sortering:
            params["orderbyfieldids"] = ",".join(controleer_naam(s, "sorteerveld") for s in sortering)
        skip = 0
        for _ in range(MAX_PAGINAS):
            res = self._get(f"/connectors/{connector}", {**params, "skip": skip, "take": self.take})
            rows = res.get("rows") if isinstance(res, dict) else None
            if rows is None:
                raise AfasFout(f"Onverwacht antwoord van GetConnector {connector} (geen 'rows')")
            yield from rows
            if len(rows) < self.take:
                return
            skip += self.take
        raise AfasFout(f"GetConnector {connector} levert meer dan {MAX_PAGINAS * self.take} rijen; beperk de periode")


def _melding(r: httpx.Response) -> str:
    try:
        d = r.json()
        return str(d.get("externalMessage") or d.get("message") or d)[:500]
    except ValueError:
        return r.text[:300]
