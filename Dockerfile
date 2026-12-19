# Streamlit app with the database built from the committed caches (no API call at build time).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RUNS_DB=/app/runs/runs.db
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# The fake key exists only for this step: any API call would fail and stop the build.
RUN ANTHROPIC_API_KEY=blocked python -m scripts.build_db \
 && python -c "from pathlib import Path; from src.ingest import publish_reports; publish_reports(Path('data/raw'), Path('static'))"

# Non-root user; the runs volume is mounted on /app/runs. static/ stays read-only: the PDFs are
# already copied, so the app's copy at start finds nothing to do.
RUN useradd --create-home app \
 && mkdir -p /app/runs \
 && chown app /app/runs
USER app

EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", \
     "--server.headless=true", "--browser.gatherUsageStats=false"]
