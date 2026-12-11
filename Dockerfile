FROM python:3.11-slim

WORKDIR /app

# Copied separately from src/ so this layer only rebuilds when dependencies
# (not application code) change.
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .

# data/ (SEC + LLM cache) and results/ are mounted as volumes at run time,
# not baked into the image -- see "Run with Docker" in the README.
ENTRYPOINT ["python", "-m", "src.pipeline"]
