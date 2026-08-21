# atlas parse-svc — high-fidelity document parsing (atlas #648).
# Docling (layout + tables) lives here so its heavy deps (torch, layout models) stay OUT of api/graph-svc.
# OCR is not enabled in this first cut, so no tesseract/OpenCV system packages are needed.
FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/app/.cache/hf

# libgomp1 is required by torch (Docling's layout model runtime).
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Warm Docling's layout/table + code/formula-enrichment models at BUILD time (into HF_HOME) so the first
# parse isn't a slow cold download. Must match parse.py's converter options (code+formula enrichment, #651)
# so the CodeFormula model is baked too. NB: do NOT set DOCLING_ARTIFACTS_PATH — that tells Docling models
# are pre-staged and disables auto-download; leaving it unset lets Docling fetch/find them in HF_HOME.
RUN python -c "from docling.document_converter import DocumentConverter, PdfFormatOption; from docling.datamodel.base_models import InputFormat; from docling.datamodel.pipeline_options import PdfPipelineOptions; o=PdfPipelineOptions(); o.do_code_enrichment=True; o.do_formula_enrichment=True; DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=o)})"
COPY app ./app
EXPOSE 8000
# Default to 1 worker: a parse holds the layout model in memory, so more workers multiply RAM. Raise
# WEB_CONCURRENCY once the instance is sized. Docling downloads its models on the FIRST parse request
# (ephemeral cache) — the first parse after a cold start is slow; subsequent ones are fast.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-1}"]
