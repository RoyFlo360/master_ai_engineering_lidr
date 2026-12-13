# Session 15 — the container boundary: one command, self-contained images, one door

> Until now the stack started because **you** knew the order. That is not an architecture;
> it is a habit. Containerising is not about putting things in boxes — it is about moving
> the start-up order, the dependencies and the security boundary out of your head and into
> a file anyone can run.

Session 15 adds **no AI behaviour**. It makes the four services reproducible and puts a door
on the API. The reference's own words: *la S15 no añade una funcionalidad de IA.*

## What was already true, and what was not

| Already true | Was broken |
|---|---|
| One root `docker-compose.yml` | `api` published `8000:8000` — no boundary at all |
| `depends_on: condition: service_healthy` on `api` | `streamlit` used the short form (waits for *started*, not *ready*) |
| Migrations applied at boot | …in the compose `command:`, unreachable by a plain `docker run` |
| Root `.env` gitignored, `.env.example` versioned | The image never copied `streamlit_app_loader.py` or its six tab modules |
| `/health` returned a status | Nothing authenticated anything, and there was no readiness probe |

## The three levels

1. **One command.** A strict root compose where **only the UI publishes a port**. The API,
   Postgres and Redis are reachable only by service name inside the network.
2. **Self-contained images.** `docker run` works with no source tree beside it: the image
   copies `app/`, all eight `streamlit_*.py` modules, `scripts/`, `data/` and `alembic/`, and
   `docker-entrypoint.sh` applies migrations before `exec`-ing the server.
3. **The door.** A `X-Service-Token` middleware over every route except the probes and the
   docs. A blank token disables it; `secrets.compare_digest` compares it.

## How to run it

```powershell
cp .env.example .env            # fill in a provider key; leave AI_SERVICE_TOKEN blank to skip auth
docker compose up -d --build
docker compose ps               # api and streamlit should read `healthy`
```

Then the five checks, free:

```powershell
uv run python scripts/smoke_test.py --base-url http://localhost:8501 --ai-url http://api:8000
```

The one that matters: `curl.exe --max-time 3 http://localhost:8000/health` from the host must
**fail**, and `docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health').read())"`
must succeed.

For a local API port (`/docs`, direct `curl`), use the dev override — it restores the ports,
the bind mounts and hot reload:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml up
```

## To exercise the token by hand

Put a value in `.env` **after** the field exists (it does, in `app/config.py`):

```powershell
# a fresh value
openssl rand -hex 32
# then set it in .env:
#   AI_SERVICE_TOKEN=<that value>
docker compose up -d
```

Now `curl http://localhost:8501` still works (the tabs send the header), and any direct call
to the API without the header is 401. Leave the key blank to turn the guard off again.

## Material in this folder

| File | Purpose |
|---|---|
| `README.md` | This page |
| `failure_modes/01-image-does-not-build.Dockerfile` | Source copied above the dependency sync |
| `failure_modes/02-wrong-boot-order.yml` | `depends_on` short form: starts before ready |
| `failure_modes/03-localhost-vs-service-name.yml` | The client points at `localhost` |
| `failure_modes/04-ports-leak.yml` | The API publishes `8000:8000` |
| `failure_modes/05-token-mismatch.env` | Two services, two different token values |
| `failure_modes/README.md` | Each defect, its symptom, and the shipped fix |

All five are pinned by `tests/test_failure_modes_s15.py`, which asserts **both halves**: the
fixture still exhibits its defect, and the real file does not.

## Tests

```powershell
uv run pytest -q tests/test_docker_setup.py        # the boundary, pinned as data
uv run pytest -q tests/test_failure_modes_s15.py   # the five fixtures, both halves
uv run pytest -q tests/test_service_token.py       # the door
uv run pytest -q tests/test_health_ready.py        # liveness vs readiness
uv run pytest -q tests/test_contract.py            # every consumed route exists
uv run pytest -q tests/test_smoke_test.py          # the smoke script's free path
uv run python scripts/check_contract.py            # the same contract, as a CLI
```

## Honest limits

- **Not hardened.** `.env` secrets stay in a file; there is no TLS, no secret manager, no
  resource limits and one replica per service. That is a deploy concern, not this exercise.
- **No EC2 / Caddy / systemd.** Those need an AWS account, a domain and credentials.
- **Remedy for a stale bind mount** (Windows/OneDrive): `docker compose restart api`. The
  image is self-contained now, but the dev override still mounts the source.
