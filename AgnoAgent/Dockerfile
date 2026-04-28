FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
# Install python dependencies
COPY AgnoAgent/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy Brain code (for MCP server)
COPY Brain /app/Brain

# Copy Agno Agent code
COPY AgnoAgent /app/AgnoAgent

# Set PYTHONPATH to include both AgnoAgent and Brain
ENV PYTHONPATH=/app/AgnoAgent:/app/Brain

# Run the agent API
# Use 'agent:app' relative to /app/AgnoAgent or module path 'AgnoAgent.agent:app' relative to /app
# Since we are in /app, and AgnoAgent is a subdir, 'AgnoAgent.agent:app' works if AgnoAgent includes __init__.py
# otherwise we rely on PYTHONPATH.
# Safer:
WORKDIR /app/AgnoAgent
CMD ["uvicorn", "agent:app", "--host", "0.0.0.0", "--port", "8000"]
