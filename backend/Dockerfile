FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --upgrade pip && pip install .

FROM base AS api
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY entrypoint-api.sh ./
RUN chmod +x /app/entrypoint-api.sh
EXPOSE 8000
CMD ["/app/entrypoint-api.sh"]

FROM base AS worker_deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-rus \
    fonts-dejavu-core \
    libglib2.0-0 \
    libgl1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install ".[worker]"

# Pre-warm RapidOCR East-Slavic (Russian) PP-OCRv5 mobile models into the image layer
RUN python -c "from rapidocr import RapidOCR, OCRVersion, LangRec, ModelType; RapidOCR(params={'Rec.ocr_version': OCRVersion.PPOCRV5, 'Rec.lang_type': LangRec.ESLAV, 'Rec.model_type': ModelType.MOBILE})" || true

FROM worker_deps AS worker
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY entrypoint-api.sh ./
RUN chmod +x /app/entrypoint-api.sh

CMD ["python", "-m", "app.workers.parser_worker"]

FROM worker_deps AS test_deps
RUN pip install ".[dev]"

FROM test_deps AS test
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY entrypoint-api.sh ./
COPY tests ./tests
CMD ["pytest", "-v", "tests"]
