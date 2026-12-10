"""gunicorn settings for Cloud Run (also used by `docker run`)."""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8080')}"
worker_class = "uvicorn_worker.UvicornWorker"  # async workers: one process handles many SSE streams

# Keep 1 worker per instance until upload sessions and the knowledge base are moved out of
# process memory (deploy/DEPLOYMENT_PROMPT.md, section C). Override with WEB_CONCURRENCY.
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))

timeout = 300           # matches the Cloud Run request timeout; long answers stream for a while
graceful_timeout = 30   # finish in-flight requests when Cloud Run stops the instance (SIGTERM)
keepalive = 5

# Cloud Run terminates TLS in front of the container: trust its X-Forwarded-* headers.
forwarded_allow_ips = "*"

accesslog = "-"         # stdout/stderr -> Cloud Logging
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info")
