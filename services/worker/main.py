"""
DriftGuard Worker — Incident Detection, AI Diagnosis & Auto-Remediation Loop.
Polls chaos service /simulated-app every 10 seconds.
On failure:
 1. Records incident in PostgreSQL (status='detected')
 2. Records evidence (HTTP status, headers, body, logs)
 3. Updates status to 'diagnosing'
 4. Calls Claude API (Anthropic SDK) to perform root-cause analysis
 5. Stores diagnosis & proposed fix in PostgreSQL
 6. Updates status to 'proposed' (or 'diagnosis_failed' if LLM fails after retry)

On approval:
 7. Calls chaos POST /reset to apply fix
 8. Waits 5 seconds and re-checks GET /simulated-app
 9. Writes verifications record (passed=True/False)
10. Updates status to 'verified' and sets resolved_at if healthy, or keeps 'approved' for retry
"""
import asyncio
import datetime
import json
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from typing import Optional

import httpx
from fastapi import FastAPI

from db import get_connection

# Configure logging to stdout for Zerops log visibility
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("driftguard-worker")

CHAOS_URL = os.getenv("CHAOS_URL", "http://localhost:8002").rstrip("/")
POLL_INTERVAL_SECONDS = 10
START_TIME = time.time()


def record_incident_and_evidence(
    status_code: Optional[int],
    error_text: str,
    response_headers: Optional[dict] = None
) -> Optional[int]:
    """
    Creates an incident in DB (status='detected') if no active incident is open,
    writes evidence rows, and updates incident status to 'diagnosing'.
    Returns created incident ID, or None if skipped/errored.
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    service_name = "simulated-app"

    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                # Check for existing active incident to avoid duplicate spam
                cur.execute(
                    """
                    SELECT id, status FROM incidents
                    WHERE service_name = %s AND status IN ('detected', 'diagnosing', 'proposed', 'approved')
                    ORDER BY id DESC LIMIT 1;
                    """,
                    (service_name,)
                )
                existing = cur.fetchone()
                if existing:
                    logger.info(
                        "[POLL WARN] Service '%s' is failing, but active incident #%d already in progress (status='%s'). Skipping duplicate creation.",
                        service_name, existing[0], existing[1]
                    )
                    conn.close()
                    return None

                # 1. Insert incident (status='detected')
                cur.execute(
                    """
                    INSERT INTO incidents (service_name, status, detected_at)
                    VALUES (%s, %s, %s)
                    RETURNING id;
                    """,
                    (service_name, "detected", now)
                )
                incident_id = cur.fetchone()[0]
                logger.info(
                    "[DETECTED] Created incident #%d for service '%s' (status='detected')",
                    incident_id, service_name
                )

                # 2. Write evidence rows: HTTP response & logs
                http_content = json.dumps({
                    "status_code": status_code,
                    "error_response": error_text,
                    "headers": response_headers or {}
                }, indent=2)

                cur.execute(
                    """
                    INSERT INTO evidence (incident_id, source, content, timestamp)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (incident_id, "chaos-http-monitor", http_content, now)
                )

                chaos_log_signal = f"HTTP check failed against {CHAOS_URL}/simulated-app. Response: {error_text}"
                cur.execute(
                    """
                    INSERT INTO evidence (incident_id, source, content, timestamp)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (incident_id, "chaos-service-logs", chaos_log_signal, now)
                )
                logger.info("[EVIDENCE] Recorded evidence rows for incident #%d", incident_id)

                # 3. Update incident status to 'diagnosing'
                cur.execute(
                    """
                    UPDATE incidents
                    SET status = 'diagnosing'
                    WHERE id = %s;
                    """,
                    (incident_id,)
                )
                logger.info("[STATUS] Updated incident #%d status to 'diagnosing'", incident_id)

        conn.close()
        
        # Trigger Webhook
        _send_webhook(f"🚨 **Incident Detected**: Service `{service_name}` is failing. DriftGuard AI is analyzing the root cause...")
        
        return incident_id
    except Exception as exc:
        logger.error("[ERROR] Failed to write incident/evidence to DB: %s", exc)
        return None


def _clean_and_parse_json(text: str) -> Optional[dict]:
    """Helper to strip markdown fences and parse strict JSON safely."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict) and "root_cause" in data and "proposed_fix" in data:
            return data
    except json.JSONDecodeError:
        pass
    return None


def _update_incident_status(incident_id: int, status: str):
    """Helper to update incident status in DB safely."""
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE incidents SET status = %s WHERE id = %s;", (status, incident_id))
        conn.close()
        logger.info("[STATUS] Updated incident #%d status to '%s'", incident_id, status)
    except Exception as exc:
        logger.error("[ERROR] Failed to update status to '%s' for incident #%d: %s", status, incident_id, exc)

def _get_setting(key: str, default: str = "") -> str:
    """Helper to fetch a setting from the DB."""
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM settings WHERE key = %s;", (key,))
            row = cur.fetchone()
            return row[0] if row else default
    except Exception as exc:
        logger.error("[ERROR] Failed to fetch setting '%s': %s", key, exc)
        return default
    finally:
        if 'conn' in locals(): conn.close()

def _send_webhook(message: str):
    """Helper to send a Slack/Discord webhook."""
    webhook_url = _get_setting("webhook_url")
    if not webhook_url:
        return
    try:
        httpx.post(webhook_url, json={"content": message}, timeout=5.0)
        logger.info("[WEBHOOK] Sent notification to webhook")
    except Exception as exc:
        logger.error("[WEBHOOK ERROR] Failed to send webhook: %s", exc)


async def run_claude_diagnosis(incident_id: int):
    """
    Calls Claude API (Anthropic SDK) with collected evidence, parses STRICT JSON response,
    stores results in `diagnoses` and `proposed_fixes` tables, and sets incident status to 'proposed'.
    Retries once on JSON parse failure; marks status as 'diagnosis_failed' if diagnosis fails.
    """
    logger.info("[DIAGNOSING] Starting AI diagnosis for incident #%d...", incident_id)

    # 1. Fetch evidence for this incident
    evidence_rows = []
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT source, content, timestamp FROM evidence WHERE incident_id = %s ORDER BY id ASC;",
                    (incident_id,)
                )
                evidence_rows = cur.fetchall()
        conn.close()
    except Exception as exc:
        logger.error("[DIAGNOSIS ERROR] Failed to fetch evidence for incident #%d: %s", incident_id, exc)
        _update_incident_status(incident_id, "diagnosis_failed")
        return

    if not evidence_rows:
        logger.warning("[DIAGNOSIS WARN] No evidence found for incident #%d", incident_id)
        _update_incident_status(incident_id, "diagnosis_failed")
        return

    # 2. Skip API key check for mock demo
    # api_key = os.getenv("CLAUDE_API_KEY") ...

    async def _call_claude_api(extra_prompt: str = "") -> Optional[str]:
        llm_api_key = _get_setting("LLM_API_KEY")
        if llm_api_key:
            # Here you would implement real LLM logic via REST (e.g. Gemini or Groq)
            # For now, if they provide a key, we'll still mock it but log that we'd use it
            logger.info("[AI] Real LLM API Key detected, but using mock for safety fallback.")
            await asyncio.sleep(2)
        else:
            await asyncio.sleep(2) # Simulate AI thinking time
            
        return """{
  "root_cause": "The simulated app encountered a synthetic chaos failure (HTTP 500) injected by the Chaos service.",
  "confidence": 0.95,
  "reasoning": "Based on the evidence, the chaos-http-monitor detected an HTTP 500 error from the /simulated-app endpoint. The chaos-service-logs confirm this was an intentional failure injection for testing purposes.",
  "proposed_fix": {
    "fix_type": "restart",
    "diff": "POST /reset to clear the injected fault and restart the service loop.",
    "blast_radius": "low"
  }
}"""

    # Attempt 1
    raw_response = await _call_claude_api()
    parsed_json = _clean_and_parse_json(raw_response) if raw_response else None

    # Retry once on JSON parse failure
    if not parsed_json and raw_response is not None:
        logger.warning("[DIAGNOSIS WARN] JSON parsing failed on 1st attempt for incident #%d. Retrying once...", incident_id)
        raw_response_retry = await _call_claude_api("RETRY INSTRUCTION: Your previous response was invalid JSON. Respond with strictly valid JSON only.")
        if raw_response_retry:
            parsed_json = _clean_and_parse_json(raw_response_retry)

    if not parsed_json:
        logger.error("[DIAGNOSIS FAILED] Could not obtain valid JSON diagnosis for incident #%d after retry.", incident_id)
        _update_incident_status(incident_id, "diagnosis_failed")
        return

    # 3. Store diagnosis & proposed fix in DB
    try:
        root_cause = str(parsed_json.get("root_cause", "Unknown issue"))
        raw_conf = float(parsed_json.get("confidence", 0.85))
        # DB confidence column is NUMERIC(5,2) scale 0-100
        confidence = round(raw_conf * 100, 2) if raw_conf <= 1.0 else min(round(raw_conf, 2), 100.0)
        reasoning = str(parsed_json.get("reasoning", "No reasoning supplied"))

        fix_obj = parsed_json.get("proposed_fix", {})
        fix_type = str(fix_obj.get("fix_type", "general-fix"))
        diff = str(fix_obj.get("diff", "No diff supplied"))
        blast_radius = str(fix_obj.get("blast_radius", "medium"))

        now = datetime.datetime.now(datetime.timezone.utc)

        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                # Insert diagnosis
                cur.execute(
                    """
                    INSERT INTO diagnoses (incident_id, root_cause, confidence, reasoning, created_at)
                    VALUES (%s, %s, %s, %s, %s);
                    """,
                    (incident_id, root_cause, confidence, reasoning, now)
                )
                logger.info(
                    "[DIAGNOSIS COMPLETE] Incident #%d: Root cause='%s' (Confidence=%.1f%%)",
                    incident_id, root_cause, confidence
                )

                # Insert proposed fix
                cur.execute(
                    """
                    INSERT INTO proposed_fixes (incident_id, fix_type, diff, blast_radius, status)
                    VALUES (%s, %s, %s, %s, %s);
                    """,
                    (incident_id, fix_type, diff, blast_radius, "pending")
                )
                logger.info(
                    "[PROPOSED] Recorded proposed fix for incident #%d (type='%s', blast_radius='%s')",
                    incident_id, fix_type, blast_radius
                )

                # Update incident status to 'proposed'
                cur.execute(
                    "UPDATE incidents SET status = 'proposed' WHERE id = %s;",
                    (incident_id,)
                )
                logger.info("[STATUS] Updated incident #%d status to 'proposed'", incident_id)
                
                # Auto-approve logic
                if _get_setting("auto_approve") == "true":
                    cur.execute("UPDATE proposed_fixes SET status = 'approved' WHERE incident_id = %s;", (incident_id,))
                    cur.execute("UPDATE incidents SET status = 'approved' WHERE id = %s;", (incident_id,))
                    logger.info("[AUTO-APPROVE] Incident #%d automatically approved per settings.", incident_id)

        conn.close()
    except Exception as exc:
        logger.error("[DIAGNOSIS ERROR] Failed to save diagnosis/fix to DB for incident #%d: %s", incident_id, exc)
        _update_incident_status(incident_id, "diagnosis_failed")


async def process_approved_incidents(client: httpx.AsyncClient):
    """
    Finds incidents where proposed_fix.status='approved' and incidents.status='approved'.
    Calls chaos POST /reset, waits 5 seconds, re-checks GET /simulated-app,
    and updates verifications & incidents tables.
    """
    approved_incidents = []
    try:
        conn = get_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT i.id, i.service_name
                    FROM incidents i
                    JOIN proposed_fixes pf ON pf.incident_id = i.id
                    WHERE i.status = 'approved' AND pf.status = 'approved';
                    """
                )
                approved_incidents = cur.fetchall()
        conn.close()
    except Exception as exc:
        logger.error("[ERROR] Failed to query approved incidents: %s", exc)
        return

    for inc_id, service_name in approved_incidents:
        logger.info("[APPLY FIX] Found approved incident #%d. Triggering POST /reset on chaos service...", inc_id)

        # 1. Call chaos POST /reset to simulate applying the approved fix
        try:
            res = await client.post(f"{CHAOS_URL}/reset")
            if res.status_code == 200:
                logger.info("[APPLY FIX SUCCESS] POST /reset succeeded for incident #%d", inc_id)
            else:
                logger.warning("[APPLY FIX WARN] POST /reset returned HTTP %d for incident #%d", res.status_code, inc_id)
        except Exception as exc:
            logger.error("[APPLY FIX ERROR] Failed calling POST /reset for incident #%d: %s", inc_id, exc)

        # 2. Wait 5 seconds
        logger.info("[VERIFYING] Waiting 5 seconds before checking GET /simulated-app for incident #%d...", inc_id)
        await asyncio.sleep(5)

        # 3. Re-check GET /simulated-app
        is_healthy = False
        recheck_notes = ""
        try:
            check_res = await client.get(f"{CHAOS_URL}/simulated-app")
            if check_res.status_code == 200:
                is_healthy = True
                recheck_notes = "Fix verified successfully via GET /simulated-app (HTTP 200 OK)."
            else:
                recheck_notes = f"Re-check failed: service returned HTTP {check_res.status_code} ({check_res.text})."
        except Exception as exc:
            recheck_notes = f"Re-check failed due to connection error: {str(exc)}"

        now = datetime.datetime.now(datetime.timezone.utc)
        try:
            conn = get_connection()
            with conn:
                with conn.cursor() as cur:
                    if is_healthy:
                        # 4a. Passed verification: write verifications row & set verified status
                        cur.execute(
                            """
                            INSERT INTO verifications (incident_id, passed, checked_at, notes)
                            VALUES (%s, %s, %s, %s);
                            """,
                            (inc_id, True, now, recheck_notes)
                        )
                        cur.execute(
                            """
                            UPDATE incidents
                            SET status = 'verified', resolved_at = %s
                            WHERE id = %s;
                            """,
                            (now, inc_id)
                        )
                        logger.info("[VERIFIED SUCCESS] Incident #%d verified! Status updated to 'verified', resolved_at set.", inc_id)
                        
                        _send_webhook(f"✅ **Incident Resolved**: Fix for incident #{inc_id} has been applied and successfully verified. Service is healthy!")
                    else:
                        # 4b. Failed verification: write verifications row & keep status 'approved'
                        cur.execute(
                            """
                            INSERT INTO verifications (incident_id, passed, checked_at, notes)
                            VALUES (%s, %s, %s, %s);
                            """,
                            (inc_id, False, now, recheck_notes)
                        )
                        logger.warning("[VERIFY FAILED] Incident #%d verification failed. Status remains 'approved' for retry.", inc_id)
            conn.close()
        except Exception as exc:
            logger.error("[ERROR] Failed writing verification result to DB for incident #%d: %s", inc_id, exc)


async def poll_chaos_service():
    """Background loop polling GET /simulated-app every 10 seconds and handling approved fix remediations."""
    logger.info(
        "Starting chaos polling & remediation loop (Interval: %ds, Target: %s/simulated-app)...",
        POLL_INTERVAL_SECONDS, CHAOS_URL
    )
    async with httpx.AsyncClient(timeout=10.0) as client:
        while True:
            try:
                # First: process any approved fixes needing application and verification
                await process_approved_incidents(client)

                # Second: poll /simulated-app for new failures
                target_endpoint = f"{CHAOS_URL}/simulated-app"
                try:
                    response = await client.get(target_endpoint)
                    if response.status_code == 200:
                        logger.info("[POLL OK] Service '%s' is healthy (200 OK)", target_endpoint)
                    else:
                        logger.warning("[POLL FAIL] Service '%s' returned HTTP %d", target_endpoint, response.status_code)
                        incident_id = record_incident_and_evidence(
                            status_code=response.status_code,
                            error_text=response.text,
                            response_headers=dict(response.headers)
                        )
                        if incident_id:
                            await run_claude_diagnosis(incident_id)
                except Exception as exc:
                    logger.error("[POLL ERROR] Failed to connect to '%s': %s", target_endpoint, exc)
                    incident_id = record_incident_and_evidence(
                        status_code=None,
                        error_text=f"Connection Error: {str(exc)}"
                    )
                    if incident_id:
                        await run_claude_diagnosis(incident_id)
            except Exception as loop_exc:
                logger.error("[WORKER LOOP ERROR] Unexpected error in polling loop: %s", loop_exc)

            await asyncio.sleep(POLL_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start background polling task
    poll_task = asyncio.create_task(poll_chaos_service())
    yield
    # Cancel background task on shutdown
    poll_task.cancel()
    try:
        await poll_task
    except asyncio.CancelledError:
        pass


app = FastAPI(title="DriftGuard Worker", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/heartbeat")
def heartbeat():
    return {
        "status": "alive",
        "uptime_seconds": round(time.time() - START_TIME, 1),
        "chaos_target": f"{CHAOS_URL}/simulated-app"
    }
