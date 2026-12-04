# Image du pipeline ETL (exécutée par un CronJob Kubernetes) — contexte : racine du dépôt
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY data_pipeline/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY starter ./starter
COPY core ./core
COPY database ./database
COPY data_pipeline ./data_pipeline

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001

CMD ["python", "-m", "data_pipeline", "--once"]
