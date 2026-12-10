# CNC Innovation Assistant — container for Google Cloud Run
#
# Build:   docker build -t chatbot .
# Run:     docker run -p 8080:8080 --env-file .env chatbot      (local test)
# Deploy:  see "Deploy to Cloud Run" in README.md
#
# Cloud Run sets $PORT (8080 by default); gunicorn reads it in gunicorn.conf.py.
# Secrets (GEMINI_API_KEY, GROQ_API_KEY, ADMIN_TOKEN, REDIS_URL) are passed at deploy time,
# never baked into the image (.env is excluded by .dockerignore).

# ---------- Stage 1: install Python dependencies into a virtual environment ----------
FROM python:3.13-slim AS deps

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
# All dependencies ship manylinux wheels, so no compiler is needed.
RUN pip install --only-binary=:all: -r requirements.txt


# ---------- Stage 2: small runtime image ----------
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8080

# Unprivileged user (fixed UID so file ownership is predictable).
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app

COPY --from=deps /opt/venv /opt/venv

# Application code and read-only assets.
COPY config.json gunicorn.conf.py ./
COPY backend/ backend/
COPY frontend/ frontend/
COPY prompts/ prompts/
COPY examples/ examples/

# The knowledge base (docs/) and admin submissions (data/) are written at runtime by the
# approval flow, so the app user must own them. NOTE: Cloud Run's disk is ephemeral and
# per-instance — these move to Cloud Storage in the scaling work (deploy/DEPLOYMENT_PROMPT.md, section C).
COPY --chown=app:app docs/ docs/
RUN install -d -o app -g app /app/data /app/data/pending

USER app

EXPOSE 8080

# Cloud Run ignores Docker HEALTHCHECK; configure its startup/liveness probe on GET /health instead.
CMD ["gunicorn", "-c", "gunicorn.conf.py", "backend.main:app"]
