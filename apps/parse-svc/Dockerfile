# atlas parse-svc — high-fidelity document parsing (atlas #648).
# Docling (layout + tables) lives here so its heavy deps (torch, layout models) stay OUT of api/graph-svc.
# OCR is not enabled in this first cut, so no tesseract/OpenCV system packages are needed.
FROM python:3.12-slim AS runtime
WORKDIR /app
# Bake Docling models into a POPULATED artifacts dir and point Docling at it (offline, fast parses).
# NB: DOCLING_ARTIFACTS_PATH must point at a POPULATED dir — an empty one makes Docling 415 every parse
# (that bit us once). We populate /app/models at build below, so this is safe.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/app/.cache/hf DOCLING_ARTIFACTS_PATH=/app/models

# libgomp1 is required by torch (Docling's layout model runtime).
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Prefetch Docling models at BUILD into DOCLING_ARTIFACTS_PATH so parses are fast + fully offline. Include
# the CodeFormula model (code + formula enrichment, #651); skip picture-classifier + OCR models we don't
# use. Constructing a DocumentConverter does NOT download weights (lazy) — download_models() does.
RUN python -c "from pathlib import Path; from docling.utils.model_downloader import download_models; download_models(output_dir=Path('/app/models'), with_picture_classifier=False, with_rapidocr=False)"
COPY app ./app
EXPOSE 8000
# Default to 1 worker: a parse holds the layout model in memory, so more workers multiply RAM. Raise
# WEB_CONCURRENCY once the instance is sized. Docling downloads its models on the FIRST parse request
# (ephemeral cache) — the first parse after a cold start is slow; subsequent ones are fast.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-1}"]
