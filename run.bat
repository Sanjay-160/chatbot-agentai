@echo off
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
if exist .env (
  .venv\Scripts\uvicorn backend.main:app --host 0.0.0.0 --port 8000 --env-file .env
) else (
  .venv\Scripts\uvicorn backend.main:app --host 0.0.0.0 --port 8000
)
