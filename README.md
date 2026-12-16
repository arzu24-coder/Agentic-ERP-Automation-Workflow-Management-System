# TDF_Agentic_Workflow
# TDF_Agentic_Workflow
# Agentic ERP Automation & Workflow Management System

A FastAPI and Temporal-backed agentic workflow automation and orchestration platform (built around the `email-workflow` microservice and `docforensic-common` shared library). It enables teams to design, version, schedule, publish, and execute node-graph workflows across ERP/HTTP/MCP APIs, email (SMTP/IMAP & Microsoft Graph Outlook), AWS S3, relational databases, PDFs, Playwright browser automation, and document AI extraction—with live Server-Sent Events (SSE) execution streaming.

---

## Table of Contents

- [Key Features](#key-features)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Supported Activities & Control Flow](#supported-activities--control-flow)
- [Getting Started](#getting-started)
- [Environment Configuration](#environment-configuration)
- [API Overview](#api-overview)
- [Database Migrations & Seeding](#database-migrations--seeding)
- [Testing & Code Quality](#testing--code-quality)
- [Documentation](#documentation)

---

## Key Features

- **Dynamic Temporal Workflow Engine**: Executes visual node-and-edge JSON graphs inside Temporal (`DynamicWorkflow`) with deterministic control-flow traversal, retry policies, and durable execution state.
- **Rich Control Flow**: Supports `start`, `end`, `if` / `else_if` / `else`, `switch`, `for_each` / `for_each_row`, `while` / `do_while` / `repeat`, `break` / `continue`, `sequence`, `parallel` (with join convergence), `delay`, `timeout`, `try` / `catch` / `finally`, `throw` / `rethrow`, `log_message`, and `invoke_workflow`.
- **Trusted Activity Registry**: Maps node types strictly to registered server-side classes in `ACTIVITY_REGISTRY` (arbitrary user-supplied code is never imported or executed).
- **Agentic Workflow Lifecycle & Collaboration**:
  - Project workspaces with user isolation and role-based permissions.
  - Isolated team-member working drafts (`PUT /agentic-workflows/{workflow_id}/draft`).
  - Immutable published snapshots with semantic versioning (`v1.0.0`, restore, and cross-project import).
  - Project Manager **Main Workflow** composition connecting published sub-workflows into a single runnable pipeline (`POST /run/projects/{project_id}`).
- **HTTP & MCP Integrations**: `http_api_request` supports REST authentication, multipart uploads, and automatic Model Context Protocol (`/mcp`) session initialization, tool discovery, and execution.
- **Live Execution Streaming (SSE)**: Real-time per-node and workflow-level status updates via Redis Pub/Sub and `GET /executions/{execution_id}/stream` with `Last-Event-ID` resume support.
- **Temporal Scheduling**: One-time (`ONCE`) and recurring (`RECURRING`) schedules with pause, resume, manual trigger, upcoming run previews, and execution history (`/api/schedules`).
- **Headed Browser Automation with Live VNC**: Playwright Chromium activities run inside the Temporal worker backed by `Xvfb`, `x11vnc`, and `noVNC` for live visual inspection (`http://localhost:7900/vnc.html`).
- **Security & Observability**:
  - JWT authentication and tenant context middleware (`docforensic-common`).
  - Fernet encryption at rest (`ENCRYPTION_KEY`) and response masking for HTTP node secrets, mailbox app passwords, and S3 credentials.
  - Structured logging (`structlog`) to shared logs and Prometheus metrics at `/metrics`.

---

## Architecture

```mermaid
flowchart LR
    Client["Client / Frontend"] -->|REST & SSE| API["email-workflow API (FastAPI :8001)"]
    API -->|Start / Schedule Workflows| Temporal["Temporal Server (:7233)"]
    API -->|Read / Write State| PG["PostgreSQL (workflow_db :5434)"]
    API <-->|Pub/Sub Live Events| Redis["Redis (:6380)"]
    Temporal <-->|Persist State| TPG["Temporal PostgreSQL"]
    Temporal -->|Dispatch Tasks| Worker["temporal-worker (Python + Playwright/noVNC :7900)"]
    Worker -->|Record Status & Outputs| PG
    Worker -->|Publish Node Events| Redis
    UI["Temporal Web UI (:8233)"] --> Temporal
```

### Services (`docker-compose.yml` & `docker-compose.local.yml`)

| Service | Container Name | Port(s) | Purpose |
| :--- | :--- | :--- | :--- |
| `email-workflow` | `docforensic-email-workflow` | `8001` | FastAPI REST API, SSE streaming, Prometheus `/metrics` |
| `temporal-worker` | `docforensic-temporal-worker` | `7900` | Temporal worker running `DynamicWorkflow`, activities, & noVNC browser display |
| `temporal` | `docforensic-temporal` | `7233` | Temporal gRPC server (`auto-setup`) |
| `temporal-ui` | `docforensic-temporal-ui` | `8233` | Temporal Web UI |
| `temporal-postgresql` | `docforensic-temporal-postgresql` | — | Dedicated PostgreSQL database for Temporal persistence |
| `redis` | `docforensic-redis-workflow` | `6380` | Redis Pub/Sub & streams for live execution events |
| `postgres` *(local)* | `docforensic-postgresql` | `5434` | Application PostgreSQL (`workflow_db`) via `docker-compose.local.yml` |

---

## Tech Stack

- **Language**: Python 3.11+
- **API Framework**: FastAPI, Uvicorn, Pydantic v2, `sse-starlette`
- **Workflow & Scheduling**: Temporal (`temporalio`)
- **Database & Migrations**: PostgreSQL (`asyncpg`, SQLAlchemy 2 Async), Alembic
- **Caching & Streaming**: Redis 7
- **Browser Automation**: Playwright (Chromium), Xvfb, x11vnc, noVNC
- **Document & File Processing**: PyMuPDF (`pymupdf`), `pypdf`, `reportlab`, `python-docx`, `openpyxl`, `boto3`
- **Shared Package**: `docforensic-common` (`services/shared`) for auth, JWT, tenant middleware, crypto/masking, exceptions, and shared events
- **Observability & Tooling**: `structlog`, `prometheus-fastapi-instrumentator`, `pytest`, `ruff`, `mypy`

---

## Project Structure

```text
Agentic-ERP-Automation-Workflow-Management-System/
├── .env.example                    # Environment template (copy to .env)
├── .gitignore
├── Makefile                        # Compose, DB check, Alembic, and seed shortcuts
├── docker-compose.yml              # Core services (API, worker, Temporal, Redis)
├── docker-compose.local.yml        # Local PostgreSQL container (workflow_db)
└── services/
    ├── shared/                     # Shared library: docforensic-common
    │   ├── pyproject.toml
    │   ├── docforensic_common/     # Auth, config, db, enums, events, exceptions, schemas, security, utils
    │   └── tests/
    └── email-workflow/             # Core workflow microservice
        ├── Dockerfile
        ├── pyproject.toml
        ├── alembic.ini
        ├── alembic/                # Database migrations
        ├── docs/                   # Frontend SSE & control-flow visibility docs
        ├── seed_script/            # Activity catalog seed script (seed_activity.py)
        ├── tests/                  # Pytest test suite
        └── app/
            ├── main.py             # FastAPI app entrypoint & router registration
            ├── config.py           # Pydantic settings
            ├── activities/         # Email, Outlook, S3, PDF, Browser, DB, HTTP/MCP, Document AI, Variables
            ├── clients/            # DB, SMTP/email, invoice model, S3, Temporal scheduler clients
            ├── connectors/email/   # Gmail, IMAP, Outlook, Microsoft Graph connectors
            ├── db/                 # Async SQLAlchemy session setup
            ├── models/             # ORM models (workflows, projects, executions, schedules, users, etc.)
            ├── routes/             # FastAPI routers
            ├── schemas/            # Request/response Pydantic schemas
            ├── security/           # Service-level security helpers
            ├── services/           # Business logic, graph validation, expression engine, registry, SSE
            ├── temporal/           # DynamicWorkflow, Temporal activities, client, worker
            └── utils/              # Constants & input normalization
```

---

## Supported Activities & Control Flow

All workflow nodes are validated against the central `ACTIVITY_REGISTRY` and `CONTROL_FLOW_TYPES`:

- **Email & Outlook**: `email_connection`, `email_send`, `email_receive`, `email_search`, `email_reply`, `email_forward`, `email_move`, `email_delete`, `email_mark_read`, `outlook_email_send`, `outlook_email_receive`, `attachment_selector`
- **Document & AI Processing**: `invoice_extraction`, `document_router`, `aadhar`, `pan` / `pan_verification`
- **HTTP & MCP Integrations**: `http_api_request` (REST auth, multipart uploads, and `/mcp` Model Context Protocol support)
- **AWS S3 Storage**: `s3_connection`, `s3_upload`, `s3_download`, `s3_get_object`, `s3_list_objects`, `s3_copy_object`, `s3_delete_object`, `s3_create_presigned_url`
- **Databases**: `db_connection`, `db_query`, `db_execute`, `db_insert_rows`, `db_update_rows`, `db_delete_rows`
- **PDF Operations**: `create_pdf`, `merge_pdf`, `split_pdf`, `add_pages`, `delete_pages`, `compress_pdf`, `protect_pdf`, `unlock_pdf`, `convert_pdf`, `pdf_to_word`, `pdf_to_excel`, `pdf_to_image`, `word_to_pdf`, `search_pdf`, `get_pdf_metadata`, `digital_signature`, `watermark_pdf`, `stamp_pdf`
- **Browser Automation (Playwright)**: `browser_open`, `browser_navigate`, `browser_click`, `browser_double_click`, `browser_type`, `browser_clear_text`, `browser_find_element`, `browser_get_text`, `browser_get_attribute`, `browser_set_attribute`, `browser_select_dropdown`, `browser_check_checkbox`, `browser_uncheck_checkbox`, `browser_hover`, `browser_scroll`, `browser_refresh`, `browser_back`, `browser_forward`, `browser_upload_file`, `browser_download_file`, `browser_screenshot`, `browser_close`
- **Variables**: `declared_variable`, `get_variable`, `set_variable`, `increment_variable`, `decrement_variable`
- **Control Flow**: `start`, `end`, `if`, `else_if`, `else`, `switch`, `for_each`, `for_each_row`, `while`, `do_while`, `repeat`, `break`, `continue`, `sequence`, `parallel`, `delay`, `timeout`, `try`, `catch`, `finally`, `throw`, `rethrow`, `log_message`, `comment`, `invoke_workflow`

---

## Getting Started

### Prerequisites

- **Docker** & **Docker Compose**
- **GNU Make** *(optional, for Makefile shortcuts)*
- **Python 3.11+** *(if running tests or tools locally outside Docker)*

### 1. Clone & Configure Environment

```bash
git clone https://github.com/arzu24-coder/Agentic-ERP-Automation-Workflow-Management-System.git
cd Agentic-ERP-Automation-Workflow-Management-System
cp .env.example .env
```

Generate a Fernet encryption key for database secrets and update `ENCRYPTION_KEY`, `SECRET_KEY`, and `CUSTOM_SECRET_KEY` in `.env`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

When using the local PostgreSQL container (`ENVIRONMENT=development`), set the PostgreSQL connection in `.env` so containers reach the `postgres` service on the Docker network:

```env
ENVIRONMENT=development
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
```

### 2. Start the Stack

Using `make` (uses `docker-compose.yml` + `docker-compose.local.yml` when `ENVIRONMENT=development`):

```bash
make up
```

Or directly with Docker Compose:

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
```

### 3. Run Migrations & Seed Activities

```bash
make migrate
make seed_activity
```

### 4. Verify Services

- **API Health**: [http://localhost:8001/health](http://localhost:8001/health)
- **Swagger / OpenAPI Docs**: [http://localhost:8001/docs](http://localhost:8001/docs)
- **Temporal Web UI**: [http://localhost:8233](http://localhost:8233)
- **noVNC Browser Viewer** *(for headed Playwright workflows)*: [http://localhost:7900/vnc.html](http://localhost:7900/vnc.html)
- **Prometheus Metrics**: [http://localhost:8001/metrics](http://localhost:8001/metrics)

---

## Environment Configuration

Key environment variables defined in [`.env.example`](.env.example):

| Variable | Description | Default / Example |
| :--- | :--- | :--- |
| `ENVIRONMENT` | Compose mode (`development` or `prod`) | `development` |
| `LOG_LEVEL` | Application log level | `DEBUG` |
| `SECRET_KEY` / `CUSTOM_SECRET_KEY` | JWT signing secrets | `change-me` |
| `ENCRYPTION_KEY` | Fernet key for encrypting stored passwords/secrets | *(generate via `cryptography.fernet`)* |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_HOST` / `POSTGRES_PORT` | Application PostgreSQL settings (`workflow_db`) | `postgres` / `postgres` / `postgres` / `5432` |
| `REDIS_URL` | Redis URL for execution SSE events | `redis://redis:6379/0` |
| `SSE_HEARTBEAT_SECONDS` / `SSE_MAX_DURATION_SECONDS` | SSE keepalive interval and stream timeout | `15` / `3600` |
| `TEMPORAL_HOST` / `TEMPORAL_NAMESPACE` / `TEMPORAL_TASK_QUEUE` | Temporal connection & worker queue | `temporal:7233` / `default` / `workflow-task-queue` |
| `INVOICE_MODEL_URL` | Document/Invoice extraction model endpoint | — |
| `SMTP_*` / `IMAP_*` | Default fallback SMTP/IMAP mail server settings | — |
| `OUTLOOK_TENANT_ID` / `OUTLOOK_CLIENT_ID` / `OUTLOOK_CLIENT_SECRET` / `OUTLOOK_USER_EMAIL` | Microsoft Graph API credentials for Outlook activities | — |
| `AWS_REGION` / `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` / `S3_BUCKET_NAME` | Default AWS S3 credentials and bucket | `ap-south-1` |

> **Security Note**: Never commit `.env` or real credentials to Git. `.env` is already excluded in [`.gitignore`](.gitignore).

---

## API Overview

| Prefix | Router | Description |
| :--- | :--- | :--- |
| `/projects` | `project` | Project CRUD, PM published workflow snapshots, available sub-workflows, and Main Workflow publishing |
| `/agentic-workflows` | `agentic_workflow` | Project-scoped workflows, draft save/read, semantic version publishing, version history, restore, and cross-project import |
| `/workflows` | `workflow` | Generic workflow CRUD, run trigger (`POST /{workflow_id}/run`), JSON/YAML export & import |
| `/run` *(alias `/published-api`)* | `published_api` | Inspect (`GET /run/projects/{project_id}`) and execute (`POST /run/projects/{project_id}`) a project's published Main Workflow |
| `/executions` | `execution` | Execution status/node details (`GET /{execution_id}`) and live SSE stream (`GET /{execution_id}/stream`) |
| `/api/schedules` | `schedule` | Temporal schedule CRUD, pause, resume, manual trigger, execution history, and upcoming runs |
| `/activities` | `activity` | Activity catalog management |
| `/email` & `/email/receive` | `email`, `email_receive` | Email connection management, verification, and inbound email handling |
| `/s3` | `s3` | S3 connection configuration CRUD |
| `/users` | `users` | User creation and lookup |
| `/dashboard` | `dashboard` | Summary counts for workflows, projects, and users |
| `/health` & `/metrics` | `main` | Health check and Prometheus metrics |

---

## Database Migrations & Seeding

Common commands from [`Makefile`](Makefile):

```bash
make db-check                         # Verify PostgreSQL connectivity
make migrate-status                   # Show current Alembic revision
make migration name="describe_change" # Generate new Alembic migration
make migrate                          # Apply migrations (alembic upgrade head)
make seed_activity                    # Seed built-in activities into the catalog
make down                             # Stop all containers
make rebuild                          # Rebuild and restart containers
```

---

## Testing & Code Quality

### Run Tests

From `services/email-workflow`:

```bash
cd services/email-workflow
pip install -e ../shared
pip install -e ".[dev]"
pytest
```

From `services/shared`:

```bash
cd services/shared
pip install -e ".[dev]"
pytest
```

### Linting & Type Checking

```bash
ruff check services/email-workflow services/shared
mypy services/shared
```

---

## Documentation

- [Execution Stream Frontend Integration Guide](services/email-workflow/docs/execution-stream-frontend-integration.md)
- [Control-Flow Node Input/Output Visibility](services/email-workflow/docs/control-flow-node-visibility.md)
