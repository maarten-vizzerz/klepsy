# Deployment — Klepsy op de Vizzer/Pinkasso-VPS

Klepsy draait als **eigen stack** naast Vizzer (en Dividet) op dezelfde TransIP-VPS, achter de
bestaande **Caddy** (reverse proxy) op het Docker-netwerk **`pinkasso_default`**.
Eigen database (`klepsy-db`), strikt gescheiden van de andere applicaties.

Domein: **demo.klepsy.nl** → `klepsy-frontend` (nginx met de Vite-bundle), `/api/*` → `klepsy-backend`.

| Container | Image | Poort |
|---|---|---|
| `klepsy-db` | postgres:16-alpine | alleen `127.0.0.1:5435` op de VPS (DBeaver via SSH-tunnel) |
| `klepsy-backend` | `backend/Dockerfile` (python:3.12-slim) | 8000, alleen intern |
| `klepsy-frontend` | `frontend/Dockerfile` (node:22 build → nginx:alpine) | 80, alleen intern |

## Vooraf (eenmalig)
1. **DNS**: A-record `demo.klepsy.nl` → IP van de VPS. Caddy regelt daarna automatisch het
   Let's Encrypt-certificaat.
2. **Repo op de VPS**:
   ```bash
   ssh vizzer-db
   git clone https://github.com/maarten-vizzerz/klepsy.git ~/klepsy
   ```
3. **Secrets**: `cd ~/klepsy && cp .env.production.example .env` en invullen:
   - `DB_PASSWORD` en `KLEPSY_SECRET_KEY` (`openssl rand -hex 32`)
   - `KLEPSY_KOPPELING_SLEUTEL` (Fernet; het commando staat in het voorbeeldbestand). Bewaar hem
     ook in de wachtwoordkluis: bij verlies moeten AFAS-tokens opnieuw worden ingevoerd.
   - `SEED_ADMIN_EMAIL` / `SEED_ADMIN_WACHTWOORD` (≥ 12 tekens) / `SEED_ADMIN_NAAM`
   - `KLEPSY_SESSION_HTTPS_ONLY=true` en `KLEPSY_CORS_ORIGINS=["https://demo.klepsy.nl"]` staan al goed.

   De backend weigert te starten met `KLEPSY_SESSION_HTTPS_ONLY=true` zonder eigen
   `KLEPSY_SECRET_KEY` en `KLEPSY_KOPPELING_SLEUTEL`.
4. **Netwerknaam controleren**: `docker network ls | grep default`. Bevestig dat de Vizzer-Caddy
   op `pinkasso_default` zit. Zo niet, pas de `name:` in `docker-compose.prod.yml` aan
   (onder `networks.default`).

## Uitrollen
```bash
ssh vizzer-db
cd ~/klepsy
git pull

# Bouwen + starten (DB, backend, frontend) op pinkasso_default
docker compose -p klepsy -f docker-compose.prod.yml up -d --build

# Migraties draaien automatisch bij het starten van de backend
# (CMD = alembic upgrade head && uvicorn). Controleer:
docker compose -p klepsy -f docker-compose.prod.yml logs --tail=30 klepsy-backend

# Eenmalig: organisatie, beheerder (uit SEED_ADMIN_*) en de fictieve VO-demodataset
docker compose -p klepsy -f docker-compose.prod.yml exec klepsy-backend python -m app.seed
```
De seed is idempotent: bestaat er al een organisatie, dan doet hij niets.
In productie maakt de seed **geen** demo-accounts met een vast wachtwoord aan, alleen de
beheerder uit `SEED_ADMIN_*`. Dat wachtwoord is tijdelijk: bij de eerste keer inloggen kiest de
beheerder een eigen wachtwoord en stelt hij tweestapsverificatie in (verplicht voor beheerder en
controller). Bewaar de herstelcodes in de wachtwoordkluis. Daarna kan `SEED_ADMIN_WACHTWOORD` uit
`.env`. Andere gebruikers maak je aan onder **Inrichting → Gebruikers**.

Zijn telefoon én herstelcodes van de enige beheerder kwijt, dan kan alleen iemand met toegang tot de
VPS 2FA loskoppelen:
```bash
docker compose -p klepsy -f docker-compose.prod.yml exec -T klepsy-db psql -U klepsy -d klepsy -c \
  "UPDATE app_user SET totp_enabled=false, totp_secret=NULL, recovery_codes=NULL WHERE email='<e-mail>'"
```

De demodataset (`backend/app/demo_vo.py`) is volledig fictief en heeft geen bronbestanden
nodig. `backend/seed_data/` (klantdata) komt nooit in het image (`backend/.dockerignore`).

### Alternatief: lokaal bouwen en overzetten (aanbevolen)
De VPS heeft geen swap en weinig vrij geheugen; een `npm run build` daar kan via de OOM-killer
andere sites raken. Bouw daarom op de Mac voor amd64 en zet de images over:
```bash
docker buildx build --platform linux/amd64 -t klepsy-backend:latest --load backend
docker buildx build --platform linux/amd64 -t klepsy-frontend:latest --load frontend
docker save klepsy-backend:latest klepsy-frontend:latest | gzip | ssh vizzer-db 'gunzip | docker load'
ssh vizzer-db 'cd ~/klepsy && git pull && docker compose -p klepsy -f docker-compose.prod.yml up -d --no-build'
```

## Caddy koppelen
Voeg het blok uit `deploy/Caddyfile.klepsy` toe aan het **bestaande** Vizzer-Caddyfile
(`/opt/pinkasso/Caddyfile`, container `pinkasso-caddy-1`; maak eerst een back-up), valideer en herlaad:
```bash
docker exec pinkasso-caddy-1 caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker exec pinkasso-caddy-1 caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
```
Het blok zet HSTS, `nosniff`, `X-Frame-Options DENY` en `Referrer-Policy`, en verwijdert de
`Server`-header.

## Verifiëren
```bash
curl -sS https://demo.klepsy.nl/api/health        # {"status":"ok","app":"klepsy"}
curl -sSI https://demo.klepsy.nl/liquiditeit       # 200 (SPA-fallback)
```
Daarna inloggen op https://demo.klepsy.nl met de seed-beheerder. Het inlogscherm toont in
productie geen demo-accounts (alleen lokaal via `VITE_TOON_DEMO_ACCOUNTS=true` in
`frontend/.env.development`).

## Updaten (volgende releases)
```bash
ssh vizzer-db
cd ~/klepsy && git pull
docker compose -p klepsy -f docker-compose.prod.yml up -d --build
```
Migraties draaien automatisch mee bij de herstart van de backend.

## Demo opnieuw beginnen
Wist **alle** gegevens in de Klepsy-database (niet die van Vizzer of Dividet):
```bash
docker compose -p klepsy -f docker-compose.prod.yml down
docker volume rm klepsy_klepsy-db-data
docker compose -p klepsy -f docker-compose.prod.yml up -d
docker compose -p klepsy -f docker-compose.prod.yml exec klepsy-backend python -m app.seed
```

## AFAS-synchronisatie (later, bij een echte koppeling)
Nachtelijke synchronisatie via cron op de VPS:
```bash
0 3 * * * cd ~/klepsy && docker compose -p klepsy -f docker-compose.prod.yml exec -T klepsy-backend python -m app.koppelingen.afas_sync
```

## Resources
FastAPI + nginx + Postgres ≈ 300–450 MB. De `npm run build` draait tijdens `docker build` en
vraagt kort piekgeheugen; bij krapte helpt de swap.
