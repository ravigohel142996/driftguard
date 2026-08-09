"""
DriftGuard API Service.
Provides REST endpoints for incident lifecycle management and Server-Sent Events (SSE) streaming.
"""
import asyncio
import json
import logging
import os
from typing import Dict, List, Optional

import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import httpx
# force rebuild by changing the file

from contextlib import asynccontextmanager

from db import get_connection
from init_db import run_migration

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("driftguard-api")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize DB schema on startup
    try:
        run_migration()
        logger.info("Database schema initialized successfully.")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")
    yield

app = FastAPI(title="DriftGuard API", lifespan=lifespan)

# Enable CORS for web frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def health_db():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        return {"status": "not_configured", "detail": "DATABASE_URL not set"}

    try:
        conn = get_connection()
        conn.close()
        return {"status": "ok", "db": "reachable"}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


@app.get("/incidents")
def list_incidents():
    """Returns all incidents, newest first."""
    try:
        conn = get_connection()
    except Exception as exc:
        logger.error("DB connection error in list_incidents: %s", exc)
        raise HTTPException(status_code=503, detail=f"Database connection error: {str(exc)}")

    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, service_name, status, detected_at, resolved_at
                FROM incidents
                ORDER BY id DESC;
                """
            )
            incidents = cur.fetchall()
            return [dict(row) for row in incidents]
    except Exception as exc:
        logger.error("Query error in list_incidents: %s", exc)
        raise HTTPException(status_code=500, detail=f"Database query error: {str(exc)}")
    finally:
        conn.close()


@app.get("/incidents/{incident_id}")
def get_incident_detail(incident_id: int):
    """Returns full incident details including evidence, diagnosis, proposed fix, and verifications."""
    try:
        conn = get_connection()
    except Exception as exc:
        logger.error("DB connection error in get_incident_detail: %s", exc)
        raise HTTPException(status_code=503, detail=f"Database connection error: {str(exc)}")

    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Fetch incident base record
            cur.execute(
                "SELECT id, service_name, status, detected_at, resolved_at FROM incidents WHERE id = %s;",
                (incident_id,)
            )
            incident = cur.fetchone()
            if not incident:
                raise HTTPException(status_code=404, detail="Incident not found")

            # Fetch evidence
            cur.execute(
                "SELECT id, source, content, timestamp FROM evidence WHERE incident_id = %s ORDER BY id ASC;",
                (incident_id,)
            )
            evidence = [dict(r) for r in cur.fetchall()]

            # Fetch diagnosis
            cur.execute(
                "SELECT id, root_cause, confidence, reasoning, created_at FROM diagnoses WHERE incident_id = %s ORDER BY id DESC LIMIT 1;",
                (incident_id,)
            )
            diag_row = cur.fetchone()
            diagnosis = dict(diag_row) if diag_row else None

            # Fetch proposed fix
            cur.execute(
                "SELECT id, fix_type, diff, blast_radius, status FROM proposed_fixes WHERE incident_id = %s ORDER BY id DESC LIMIT 1;",
                (incident_id,)
            )
            fix_row = cur.fetchone()
            proposed_fix = dict(fix_row) if fix_row else None

            # Fetch verifications
            cur.execute(
                "SELECT id, passed, checked_at, notes FROM verifications WHERE incident_id = %s ORDER BY id DESC LIMIT 1;",
                (incident_id,)
            )
            verif_row = cur.fetchone()
            verification = dict(verif_row) if verif_row else None

            detail = dict(incident)
            detail["evidence"] = evidence
            detail["diagnosis"] = diagnosis
            detail["proposed_fix"] = proposed_fix
            detail["verification"] = verification
            return detail
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Query error in get_incident_detail: %s", exc)
        raise HTTPException(status_code=500, detail=f"Database query error: {str(exc)}")
    finally:
        conn.close()


@app.get("/incidents/{incident_id}/stream")
async def stream_incident_status(request: Request, incident_id: int):
    """
    Server-Sent Events (SSE) endpoint that streams status updates as an incident transitions
    through: detected → diagnosing → proposed → approved → verified (or rejected/diagnosis_failed).
    """
    async def event_generator():
        last_status = None
        while True:
            if await request.is_disconnected():
                break

            row = None
            try:
                conn = get_connection()
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT id, status, service_name FROM incidents WHERE id = %s;",
                            (incident_id,)
                        )
                        row = cur.fetchone()
                finally:
                    conn.close()
            except Exception as exc:
                logger.error("DB error in stream_incident_status: %s", exc)
                payload = json.dumps({"error": f"Database unavailable: {str(exc)}"})
                yield f"data: {payload}\n\n"
                await asyncio.sleep(3.0)
                continue

            if not row:
                payload = json.dumps({"error": f"Incident #{incident_id} not found"})
                yield f"data: {payload}\n\n"
                break

            current_status = row[1]
            if current_status != last_status:
                last_status = current_status
                payload = json.dumps({
                    "id": row[0],
                    "service_name": row[2],
                    "status": current_status
                })
                yield f"data: {payload}\n\n"

            if current_status in ("verified", "rejected", "resolved", "closed", "diagnosis_failed"):
                break

            await asyncio.sleep(1.0)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


@app.post("/incidents/{incident_id}/approve")
def approve_incident(incident_id: int):
    """Approves proposed fix for an incident and sets status to 'approved'."""
    try:
        conn = get_connection()
    except Exception as exc:
        logger.error("DB connection error in approve_incident: %s", exc)
        raise HTTPException(status_code=530, detail=f"Database connection error: {str(exc)}")

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM incidents WHERE id = %s;", (incident_id,))
                if not cur.fetchone():
                    raise HTTPException(status_code=404, detail="Incident not found")

                cur.execute("UPDATE proposed_fixes SET status = 'approved' WHERE incident_id = %s;", (incident_id,))
                cur.execute("UPDATE incidents SET status = 'approved' WHERE id = %s;", (incident_id,))
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Query error in approve_incident: %s", exc)
        raise HTTPException(status_code=500, detail=f"Database update error: {str(exc)}")
    finally:
        conn.close()

    return {"status": "approved", "incident_id": incident_id, "message": f"Incident #{incident_id} approved"}


@app.post("/incidents/{incident_id}/reject")
def reject_incident(incident_id: int):
    """Rejects proposed fix for an incident and sets status to 'rejected'."""
    try:
        conn = get_connection()
    except Exception as exc:
        logger.error("DB connection error in reject_incident: %s", exc)
        raise HTTPException(status_code=503, detail=f"Database connection error: {str(exc)}")

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM incidents WHERE id = %s;", (incident_id,))
                if not cur.fetchone():
                    raise HTTPException(status_code=404, detail="Incident not found")

                cur.execute("UPDATE proposed_fixes SET status = 'rejected' WHERE incident_id = %s;", (incident_id,))
                cur.execute("UPDATE incidents SET status = 'rejected' WHERE id = %s;", (incident_id,))
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Query error in reject_incident: %s", exc)
        raise HTTPException(status_code=500, detail=f"Database update error: {str(exc)}")
    finally:
        conn.close()

    return {"status": "rejected", "incident_id": incident_id, "message": f"Incident #{incident_id} rejected"}


class SettingPayload(BaseModel):
    key: str
    value: str

@app.get("/settings")
def get_settings():
    """Returns all settings."""
    try:
        conn = get_connection()
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT key, value FROM settings;")
            rows = cur.fetchall()
            return {row["key"]: row["value"] for row in rows}
    except Exception as exc:
        logger.error("Query error in get_settings: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        if 'conn' in locals(): conn.close()

@app.post("/settings")
def update_setting(payload: SettingPayload):
    """Updates a setting."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO settings (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;",
                    (payload.key, payload.value)
                )
        return {"status": "ok", "key": payload.key}
    except Exception as exc:
        logger.error("Query error in update_setting: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        if 'conn' in locals(): conn.close()

@app.get("/metrics")
def get_metrics():
    """Returns incident metrics like MTTR and total incidents."""
    try:
        conn = get_connection()
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Total incidents
            cur.execute("SELECT COUNT(*) as count FROM incidents;")
            total_incidents = cur.fetchone()["count"]

            # AI Success rate (verified / total approved/verified/rejected)
            cur.execute("SELECT COUNT(*) as count FROM incidents WHERE status = 'verified';")
            verified = cur.fetchone()["count"]

            cur.execute("SELECT COUNT(*) as count FROM incidents WHERE status IN ('verified', 'rejected');")
            resolved = cur.fetchone()["count"]
            
            ai_success_rate = (verified / resolved * 100) if resolved > 0 else 0

            # MTTR (Mean Time To Recovery in seconds)
            cur.execute(
                "SELECT AVG(EXTRACT(EPOCH FROM (resolved_at - detected_at))) as mttr "
                "FROM incidents WHERE status = 'verified' AND resolved_at IS NOT NULL;"
            )
            mttr_row = cur.fetchone()
            mttr_seconds = mttr_row["mttr"] if mttr_row and mttr_row["mttr"] is not None else 0

            return {
                "total_incidents": total_incidents,
                "ai_success_rate": round(ai_success_rate, 2),
                "mttr_seconds": round(mttr_seconds, 2)
            }
    except Exception as exc:
        logger.error("Query error in get_metrics: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        if 'conn' in locals(): conn.close()

@app.post("/chaos/trigger/{scenario}")
async def trigger_chaos(scenario: str):
    """Proxies chaos trigger requests from the public UI to the internal chaos service."""
    if scenario not in ["env-break", "crash-loop", "latency-spike", "memory-leak"]:
        raise HTTPException(status_code=400, detail="Invalid chaos scenario")
        
    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(f"http://chaos:8002/trigger/{scenario}", timeout=10.0)
            if res.status_code != 200:
                raise HTTPException(status_code=res.status_code, detail="Chaos service returned error")
            return res.json()
    except Exception as exc:
        logger.error("Error contacting chaos service: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))
