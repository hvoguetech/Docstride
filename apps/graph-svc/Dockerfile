# atlas graph-svc — lightweight, reproducible graph substrate (atlas #626).
# No heavy ML tree: just FalkorDB client + an OpenAI-compatible LLM client + networkx.
FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
EXPOSE 8000
# --workers 2 lets health/queries stay responsive while an extraction request runs (proper queue = #627).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-2}"]
