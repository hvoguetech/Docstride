FROM python:3.12-slim

WORKDIR /app

# Install system dependencies (PostgreSQL client + Dolt)
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    curl \
    && curl -L https://github.com/dolthub/dolt/releases/latest/download/install.sh | bash \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Initialize beads directory for embedded Dolt
RUN mkdir -p /app/.beads/embeddeddolt

# Expose port
EXPOSE 4000

# Run migrations then start server
CMD alembic upgrade head && python seed.py && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-4000} --workers 2
