FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LITEPARSE_MODEL_DIR=/opt/liteparse/models

WORKDIR /app

# Copy package metadata and source
COPY pyproject.toml README.md ./
COPY src/ ./src/

# Install aegispay-ocr and its dependencies (liteparse, onnxruntime, etc.)
RUN pip install --no-cache-dir . \
    && mkdir -p "${LITEPARSE_MODEL_DIR}" \
    && lit models pull ocria-nano \
    && chmod -R a+rX "${LITEPARSE_MODEL_DIR}"

# Run as a non-root user
RUN useradd --create-home --shell /bin/bash appuser
USER appuser
WORKDIR /data

ENTRYPOINT ["aegispay-ocr"]
CMD ["--help"]
