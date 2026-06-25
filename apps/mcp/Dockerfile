# Hosted MCP server (streamable-http) — wraps the FastAPI backend's agent loop as MCP tools.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# MCP_TRANSPORT is set to "streamable-http" via Railway env; PORT is provided by Railway.
# main() binds 0.0.0.0:$PORT for the http transport. The MCP endpoint is served at /mcp.
EXPOSE 8000
CMD ["sh", "-c", "python server.py"]
