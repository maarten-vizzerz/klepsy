"""Klepsy API — FastAPI-app: middleware + routerregistratie."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .routers import (
    auth, bank, begrotingen, gebruikers, kengetallen, koppelingen, patronen, prognoses, realisatie, scenarios, stamdata, verplichtingen,
)

if settings.session_https_only and (settings.secret_key.startswith("dev-only") or not settings.koppeling_sleutel):
    # productie (HTTPS) nooit met de ontwikkelsleutel of een afgeleide koppelingssleutel
    raise RuntimeError("Zet KLEPSY_SECRET_KEY en KLEPSY_KOPPELING_SLEUTEL in productie")

app = FastAPI(title="Klepsy — liquiditeitsbegroting", version="0.1.0")

app.add_middleware(
    SessionMiddleware, secret_key=settings.secret_key, session_cookie=settings.session_cookie,
    max_age=settings.session_max_age, same_site="lax", https_only=settings.session_https_only,
)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

for r in (auth, gebruikers, stamdata, begrotingen, bank, patronen, prognoses, realisatie, verplichtingen, scenarios, kengetallen,
          koppelingen):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "klepsy"}
