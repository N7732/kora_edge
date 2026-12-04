# Development environment

The machine KORA is developed and benchmarked on. Resource numbers here matter
later: the resource manager (F5) and the adaptive router (F6) make decisions
from RAM, CPU and network facts, and experiment results (F11) are only
comparable on known hardware.

_Last updated: 2026-12-04_

## Hardware

| Item | Value |
|---|---|
| Machine | Lenovo 83HD (laptop) |
| CPU | Intel Core 7 240H, 10 cores / 16 threads |
| RAM | 7.7 GB usable (8 GB installed) |
| GPU | Intel Graphics (integrated, 2 GB shared memory), no dedicated GPU |
| Storage | WD PC SN5000S 512 GB NVMe SSD |
| Disk C: | 425 GB, 143 GB free |
| Disk D: (project drive) | 50 GB, **8 GB free** |

**Constraints to remember:**
- **8 GB RAM, no dedicated GPU.** Local LLM inference (F4, Ollama) is limited to small
  quantised models (about 1B to 4B parameters). Bigger work should be routed to the cloud (F8).
- **Only 8 GB free on D:.** Docker images, Ollama models and the Postgres data volume can fill
  it. Keep Docker/WSL data and Ollama models on C:, or free up space on D:.

## Operating system and tooling

| Tool | Version | Used for |
|---|---|---|
| Windows 11 Home Single Language | 10.0.26300 (64-bit) | Host OS |
| WSL | 2.6.3 (kernel 6.6.87.2) | Linux environment |
| Ubuntu (WSL2) | 26.04.1 LTS | Linux shell, Python 3.14.4 |
| Python (Windows) | 3.14.3 | Project virtualenv `Envir/` |
| uv | 0.13.12 | Installed. The project currently uses `pip` + `requirements.txt` |
| Git | 2.50.0 | Version control |
| Docker Desktop | Engine 29.9.2 | PostgreSQL / services (`docker-compose.yml`) |

## Project runtime

| Item | Value |
|---|---|
| Django | 5.2.x |
| Django REST Framework | 3.18.x |
| Database (now) | SQLite (`SimpleApp/db.sqlite3`) |
| Database (planned) | PostgreSQL 17 via `docker compose up -d db` (host port **5433**, because 5432 is used by another local project) |

## Setup from a clean machine

```bash
git clone https://github.com/N7732/kora_edge.git
cd kora_edge
python -m venv .venv
.venv/Scripts/activate        # Linux/WSL: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then set DJANGO_SECRET_KEY
python manage.py migrate
python manage.py runserver
curl -i http://127.0.0.1:8000/api/v1/health/live
```
