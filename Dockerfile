FROM python:3.11-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

# Install dependencies against a placeholder package first, so this layer
# is cached and skipped on every build where pyproject.toml hasn't changed,
# even though src/ changes on most builds.
COPY pyproject.toml ./
RUN mkdir src && touch src/__init__.py \
    && pip install --no-cache-dir . \
    && rm -rf src

# Dependencies are already installed above; --no-deps skips re-resolving
# them, so this step just rebuilds the (fast) project wheel from real code.
COPY src ./src
RUN pip install --no-cache-dir --no-deps .

# data/ (SEC + LLM cache) and results/ are mounted as volumes at run time,
# not baked into the image -- see "Run with Docker" in the README.
RUN useradd --create-home --uid 1000 appuser
USER appuser

ENTRYPOINT ["python", "-m", "src.pipeline"]
