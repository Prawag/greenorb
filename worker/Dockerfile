FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# tesseract enables OCR for scanned pages (optional, ~30 MB)
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY greenorb_worker ./greenorb_worker
COPY seeds ./seeds
RUN useradd --create-home worker
USER worker
CMD ["python", "-m", "greenorb_worker", "run"]
