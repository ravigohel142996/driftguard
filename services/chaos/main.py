"""
DriftGuard Chaos service — Failure Injection Engine.
Exposes endpoints to simulate real failure scenarios (/trigger/env-break, /trigger/crash-loop),
reset state (/reset), and serve a monitored mock application (/simulated-app).
"""
import logging
import asyncio
from typing import Optional
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("driftguard-chaos")

app = FastAPI(title="DriftGuard Chaos Engine")

# In-memory failure state management
class ChaosState:
    def __init__(self):
        self.failure_type: Optional[str] = None  # None, "env_break", "crash_loop"
        self.cause: Optional[str] = None
        self.trigger_count: int = 0

    def reset(self):
        self.failure_type = None
        self.cause = None
        self.trigger_count = 0

state = ChaosState()

class TriggerRequest(BaseModel):
    cause: Optional[str] = None

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/trigger/env-break")
def trigger_env_break(req: Optional[TriggerRequest] = None):
    cause = (req.cause if req and req.cause else "DB_CONNECTION_STRING contains invalid credentials or missing required ENV var")
    state.failure_type = "env_break"
    state.cause = cause
    state.trigger_count = 0
    logger.warning("Injected failure: env-break | Cause: %s", cause)
    return {
        "status": "failure_injected",
        "failure_type": "env_break",
        "cause": cause
    }

@app.post("/trigger/crash-loop")
def trigger_crash_loop(req: Optional[TriggerRequest] = None):
    cause = (req.cause if req and req.cause else "Unhandled NullPointer / Memory Limit exceeded causing infinite restart loop")
    state.failure_type = "crash_loop"
    state.cause = cause
    state.trigger_count = 0
    logger.warning("Injected failure: crash-loop | Cause: %s", cause)
    return {
        "status": "failure_injected",
        "failure_type": "crash_loop",
        "cause": cause
    }

@app.post("/trigger/latency-spike")
def trigger_latency_spike(req: Optional[TriggerRequest] = None):
    cause = (req.cause if req and req.cause else "Database index missing causing slow queries and connection pool exhaustion")
    state.failure_type = "latency_spike"
    state.cause = cause
    state.trigger_count = 0
    logger.warning("Injected failure: latency-spike | Cause: %s", cause)
    return {
        "status": "failure_injected",
        "failure_type": "latency_spike",
        "cause": cause
    }

@app.post("/trigger/memory-leak")
def trigger_memory_leak(req: Optional[TriggerRequest] = None):
    cause = (req.cause if req and req.cause else "Memory leak in caching layer causing OOM kills")
    state.failure_type = "memory_leak"
    state.cause = cause
    state.trigger_count = 0
    logger.warning("Injected failure: memory-leak | Cause: %s", cause)
    return {
        "status": "failure_injected",
        "failure_type": "memory_leak",
        "cause": cause
    }
@app.post("/reset")
def reset_chaos():
    previous_type = state.failure_type
    state.reset()
    logger.info("Chaos state reset to healthy. Previous failure: %s", previous_type)
    return {
        "status": "reset",
        "message": "Simulated app restored to healthy state",
        "previous_failure": previous_type
    }

@app.get("/simulated-app")
async def simulated_app():
    if state.failure_type == "env_break":
        logger.error("[SIMULATED APP FAILURE] env-break active | Cause: %s", state.cause)
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "failure_type": "env_break",
                "cause": state.cause,
                "error_details": "Configuration error: Application failed to initialize dependency due to missing/invalid environment variable."
            }
        )
    elif state.failure_type == "crash_loop":
        state.trigger_count += 1
        logger.error("[SIMULATED APP FAILURE] crash-loop active (Hit #%d) | Cause: %s", state.trigger_count, state.cause)
        return JSONResponse(
            status_code=500,
            content={
                "status": "crashed",
                "failure_type": "crash_loop",
                "cause": state.cause,
                "crash_count": state.trigger_count,
                "error_details": "Internal Server Error: Service in crash-loop state. Process restarted multiple times."
            }
        )
    elif state.failure_type == "latency_spike":
        logger.error("[SIMULATED APP FAILURE] latency-spike active | Cause: %s", state.cause)
        await asyncio.sleep(12)  # Exceeds the 10-second timeout of the worker client
        return JSONResponse(
            status_code=504,
            content={
                "status": "timeout",
                "failure_type": "latency_spike",
                "cause": state.cause,
                "error_details": "Gateway Timeout: Upstream service did not respond in time."
            }
        )
    elif state.failure_type == "memory_leak":
        logger.error("[SIMULATED APP FAILURE] memory-leak active | Cause: %s", state.cause)
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "failure_type": "memory_leak",
                "cause": state.cause,
                "error_details": "Service Unavailable: Container was killed due to Out Of Memory (OOM) error."
            }
        )

    return {"status": "healthy"}
