# Pinned to 3.12.3 (not latest 3.12.x): langchain-core floors pydantic>=2.7.4 only for
# python>=3.12.4, which would clash with our pinned pydantic==2.5.0. On 3.12.3 langchain-core
# permits pydantic>=1,<3, so 2.5.0 resolves cleanly.
FROM python:3.12.3-slim

WORKDIR /app

# Install system dependencies (PostgreSQL client build deps).
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Warm the tiktoken encoding cache at build time (network is available during build) so
# token counting works offline at runtime. Falls back to a heuristic if this is ever a miss.
ENV TIKTOKEN_CACHE_DIR=/app/.tiktoken_cache
RUN mkdir -p /app/.tiktoken_cache && python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

# Copy application code
COPY . .

# Expose port
EXPOSE 4000

# Start the server. Schema is provisioned out-of-band (see scripts/provision or run
# `python -c "from app.core.database import provision_schema; provision_schema()"` once)
# — chaining provision into the start command made the process hang on interpreter exit,
# blocking startup, so the server now boots directly.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-4000}"]
