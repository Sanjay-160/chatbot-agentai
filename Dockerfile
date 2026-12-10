FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --system --no-create-home chatbot \
    && install -d -o chatbot -g chatbot /app/data

COPY config.json gunicorn.conf.py ./
COPY backend/ backend/
COPY frontend/ frontend/
COPY prompts/ prompts/
COPY --chown=chatbot:chatbot docs/ docs/
COPY --chown=chatbot:chatbot examples/ examples/

USER chatbot
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '8080') + '/health', timeout=3).close()"]

CMD ["gunicorn", "--config", "gunicorn.conf.py", "backend.main:app"]
