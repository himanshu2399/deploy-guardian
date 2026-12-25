FROM python:3.12-slim

# Prevents .pyc files and enables unbuffered logs (required for Cloud Run structured logging)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install production dependencies from requirements-prod.txt (Python 3.12 — fully supported)
# This includes google-cloud packages that need the full Google Cloud SDK at runtime.
COPY requirements-prod.txt ./requirements-prod.txt
RUN pip install --no-cache-dir -r requirements-prod.txt

# Copy source after deps so code changes don't invalidate the dep layer
COPY . .

# Non-root user — least privilege inside the container
RUN useradd --no-create-home --shell /bin/false appuser
USER appuser

EXPOSE 8080

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
