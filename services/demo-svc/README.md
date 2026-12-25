# Demo Service

Tiny FastAPI app for testing Deploy Guardian. Deliberately minimal — the infrastructure is the deliverable.

## Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `FAULT_ERROR_RATE` | `0` | Probability (0-1) of returning a 500 error |
| `FAULT_LATENCY_MS` | `0` | Additional latency in milliseconds |
| `SLO_TARGET` | `0.99` | SLO target (e.g., 0.99 = 99%) |

## Local development

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

## Test scenarios

See `docs/demo-script.md` for the complete demo flow.

### Healthy deploy
```bash
FAULT_ERROR_RATE=0 FAULT_LATENCY_MS=0
```

### Bad deploy (high error rate)
```bash
FAULT_ERROR_RATE=0.1 FAULT_LATENCY_MS=0
```

### Latency regression
```bash
FAULT_ERROR_RATE=0 FAULT_LATENCY_MS=2000
```

## Architecture

```mermaid
graph LR
    A[Cloud Run<br/>Revision A] --> B[Cloud Run<br/>Revision B]
    B --> C[Rollout Controller]
    C --> D[Cloud Monitoring]
    C --> E[Firestore]
    C --> F[Cloud Workflows]
```

## Note

This service is intentionally minimal. The real deliverable is the rollout controller, workflow, and Terraform infrastructure.