"""
Deploy Guardian Demo Service

Minimal FastAPI app with fault injection for testing progressive delivery.
Supports error rate and latency injection via environment variables.
"""

import os
import random
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel


# Fault injection configuration from environment
FAULT_ERROR_RATE: float = float(os.getenv("FAULT_ERROR_RATE", "0"))
FAULT_LATENCY_MS: int = int(os.getenv("FAULT_LATENCY_MS", "0"))
SLO_TARGET: float = float(os.getenv("SLO_TARGET", "0.99"))


class HealthResponse(BaseModel):
    """Health check response."""
    status: str
    timestamp: str
    fault_error_rate: float
    fault_latency_ms: int
    slo_target: float


class InfoResponse(BaseModel):
    """Service info response."""
    service: str
    revision: str
    version: str = "1.0.0"
    timestamp: str
    fault_error_rate: float
    fault_latency_ms: int
    slo_target: float


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    # Startup
    print(f"Demo service starting...")
    print(f"  FAULT_ERROR_RATE={FAULT_ERROR_RATE}")
    print(f"  FAULT_LATENCY_MS={FAULT_LATENCY_MS}")
    print(f"  SLO_TARGET={SLO_TARGET}")
    yield
    # Shutdown
    print("Demo service shutting down...")


app = FastAPI(
    title="Deploy Guardian Demo Service",
    description="Minimal service for testing progressive delivery with fault injection",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health", response_model=HealthResponse)
async def health():
    """
    Health check endpoint.

    Used by Cloud Run for liveness/readiness probes.
    Does NOT apply fault injection (health checks should always pass).
    """
    return HealthResponse(
        status="healthy",
        timestamp=datetime.utcnow().isoformat(),
        fault_error_rate=FAULT_ERROR_RATE,
        fault_latency_ms=FAULT_LATENCY_MS,
        slo_target=SLO_TARGET,
    )


@app.get("/info", response_model=InfoResponse)
async def info(request: Request):
    """
    Service info endpoint.

    Applies fault injection to test progressive delivery detection.
    """
    # Get revision name from Cloud Run request header
    revision = request.headers.get("x-cloudrun-revision", "unknown")

    return InfoResponse(
        service="deploy-guardian-demo",
        revision=revision,
        version="1.0.0",
        timestamp=datetime.utcnow().isoformat(),
        fault_error_rate=FAULT_ERROR_RATE,
        fault_latency_ms=FAULT_LATENCY_MS,
        slo_target=SLO_TARGET,
    )


@app.get("/")
async def root(request: Request):
    """
    Root endpoint with fault injection.

    - Returns 500 errors based on FAULT_ERROR_RATE
    - Adds latency based on FAULT_LATENCY_MS
    """
    # Get revision name from Cloud Run request header
    revision = request.headers.get("x-cloudrun-revision", "unknown")

    # Apply latency injection
    if FAULT_LATENCY_MS > 0:
        # Add latency with some variance (±20%)
        actual_latency = int(FAULT_LATENCY_MS * random.uniform(0.8, 1.2))
        time.sleep(actual_latency / 1000)

    # Apply error injection
    if FAULT_ERROR_RATE > 0:
        if random.random() < FAULT_ERROR_RATE:
            # Return 500 error
            return JSONResponse(
                status_code=500,
                content={
                    "error": "simulated_error",
                    "message": "This is a simulated error for testing",
                    "revision": revision,
                    "timestamp": datetime.utcnow().isoformat(),
                },
            )

    # Normal response
    return {
        "message": "Deploy Guardian Demo Service",
        "revision": revision,
        "timestamp": datetime.utcnow().isoformat(),
    }


@app.get("/ready")
async def ready(request: Request):
    """
    Readiness check.

    Includes fault injection to test how Deploy Guardian handles
    degraded instances during rollout.
    """
    revision = request.headers.get("x-cloudrun-revision", "unknown")

    # Apply error injection to readiness probe
    if FAULT_ERROR_RATE > 0 and random.random() < FAULT_ERROR_RATE:
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "revision": revision,
                "reason": "simulated_unavailable",
            },
        )

    return {
        "status": "ready",
        "revision": revision,
        "timestamp": datetime.utcnow().isoformat(),
    }


# Error handler for uncaught exceptions
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler for logging."""
    return JSONResponse(
        status_code=500,
        content={
            "error": type(exc).__name__,
            "message": str(exc),
        },
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8080,
        reload=False,  # Disable reload in production
    )