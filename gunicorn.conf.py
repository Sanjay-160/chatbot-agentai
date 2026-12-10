import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8080')}"
worker_class = "uvicorn_worker.UvicornWorker"
# Upload sessions and the knowledge-base index are local to each process.
workers = 1
accesslog = "-"
errorlog = "-"
