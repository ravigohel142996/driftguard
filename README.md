# DriftGuard — Zerops Incident-Diagnosis Copilot

DriftGuard is an automated incident detection, AI root-cause diagnosis, and human-in-the-loop remediation copilot deployed on Zerops.

---

## How it Works (Incident Lifecycle)

DriftGuard operates a continuous automated lifecycle loop across 5 steps:

```
[1. DETECT] ──► [2. DIAGNOSE] ──► [3. PROPOSE] ──► [4. APPROVE] ──► [5. VERIFY]
  (Worker Poll)   (Claude API)     (UI Patch &     (Human-in-the-  (Health Check
                                    Blast Radius)   Loop Action)    & Resolution)
```

1. **Detect (`detected`)**: The background `worker` service polls the target application (`chaos` `/simulated-app`) every 10 seconds. On HTTP failure or non-200 response, it immediately creates an `incidents` record and stores raw HTTP telemetry & log evidence in the `evidence` table.
2. **Diagnose (`diagnosing`)**: The worker gathers all collected evidence and invokes the Claude API (Anthropic SDK) with strict JSON output constraints. Claude evaluates the root cause, calculates a confidence score (0–100%), and writes structured reasoning.
3. **Propose (`proposed`)**: The diagnosis and proposed remediation patch (`fix_type`, unified `diff`, and `blast_radius`) are written to PostgreSQL. The incident enters `proposed` status and displays on the web dashboard.
4. **Approve (`approved` / `rejected`)**: An operator reviews the proposed fix on the judge-facing dashboard and clicks **Approve** or **Reject**. No automated code or configuration changes occur without explicit human approval.
5. **Verify (`verified`)**: Upon approval, the worker executes the remediation against the target service (`POST /reset`), waits 5 seconds, and runs a post-fix health check against `/simulated-app`. If healthy, a `verifications` record is saved (`passed=true`) and the incident status transitions to `verified` with `resolved_at=NOW()`.

---

## AI Disclosure (Required by Challenge Rules)

- **AI Model Usage**: DriftGuard integrates the **Claude API (Anthropic SDK)** within `services/worker/main.py` for automated root-cause diagnosis and remediation proposal.
- **Human-in-the-Loop Safety**: The AI engine acts strictly in a **copilot capacity**. All generated root-cause diagnoses, configuration patches, and blast-radius estimations require explicit human review and manual **Approve/Reject** action on the web dashboard before any remediation actions are applied.
- **Codebase Assistance**: Initial file scaffolding, `zerops.yaml`, and FastAPI/Node boilerplate were developed with AI assistance (Claude). Architecture, database DDL schema design, SSE streaming, and failure-injection state machines were reviewed and verified by the author.

---

## Services Topology

| Service | Runtime / Tech | Public? | Purpose |
|---|---|---|---|
| `db` | PostgreSQL 16 | No (Internal) | Managed database storing incidents, evidence, diagnoses, proposed fixes, and verifications |
| `api` | Python 3.11 (FastAPI) | Yes | Core REST API and Server-Sent Events (SSE) stream server |
| `worker` | Python 3.11 (FastAPI + Anthropic) | No (Internal) | Background polling, Claude AI diagnosis agent, and auto-remediation verification loop |
| `chaos` | Python 3.11 (FastAPI) | Yes | Failure-injection engine (`/trigger/env-break`, `/trigger/crash-loop`, `/simulated-app`, `/reset`) |
| `web` | Node.js 20 | Yes | Zero-dependency dark-mode dashboard UI with live SSE updates |

---

## 1. Local Development Setup

Each service runs independently in a separate terminal:

```bash
# 1. API Service (Port 8000)
cd services/api
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# 2. Worker Service (Port 8001)
cd services/worker
pip install -r requirements.txt
uvicorn main:app --reload --port 8001

# 3. Chaos Engine (Port 8002)
cd services/chaos
pip install -r requirements.txt
uvicorn main:app --reload --port 8002

# 4. Web Dashboard (Port 3000)
cd services/web
node server.js
```

### Environment Variables
Copy `.env.example` to `.env`:
```env
DATABASE_URL=postgresql://user:password@localhost:5432/driftguard
CLAUDE_API_KEY=your_claude_api_key_here
CHAOS_URL=http://localhost:8002
API_URL=http://localhost:8000
```

Initialize PostgreSQL database schema:
```bash
python services/api/init_db.py
```

---

## 2. Deploy to Zerops

```bash
# Login to Zerops CLI
zcli login <your-token>

# Import project structure and managed PostgreSQL DB
zcli project project-import ./zerops-project-import.yml

# Scope CLI to project ID
zcli project scope <project-id>

# Push each service
zcli push --setup api
zcli push --setup worker
zcli push --setup chaos
zcli push --setup web
```

---

## 3. Zerops Environment Variables Setup

1. Copy PostgreSQL connection string from `db` service connection tab in Zerops GUI.
2. Set `DATABASE_URL` in `api` and `worker` service environment variables.
3. Set `CLAUDE_API_KEY` in `worker` service environment variables.
4. Set `CHAOS_URL` in `worker` service environment variables (e.g. `http://chaos:8002`).
5. Set `API_URL` in `web` service environment variables (e.g. `https://api-<project>-8000.prg1.zerops.app`).
