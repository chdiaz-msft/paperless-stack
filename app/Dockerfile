FROM node:22-bookworm-slim AS pdfjs
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --omit=optional --ignore-scripts --no-audit --no-fund

FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=poc.settings.prod \
    OMP_THREAD_LIMIT=1 \
    OPENBLAS_NUM_THREADS=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends tini tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home lab \
    && install -d -o lab -g lab /app/staticfiles
COPY requirements.txt ./
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY --from=pdfjs /build/node_modules/pdfjs-dist/build/ ./node_modules/pdfjs-dist/build/
COPY manage.py runtime.py ./
COPY poc/ ./poc/
COPY documents/ ./documents/
USER lab
EXPOSE 8000
ENTRYPOINT ["/usr/bin/tini", "--", "python", "runtime.py"]
