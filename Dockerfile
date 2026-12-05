
FROM python:3.12-slim
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 APP_BIND_HOST=0.0.0.0
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN groupadd --gid 10001 nvda && useradd --uid 10001 --gid 10001 --no-create-home nvda \
    && mkdir /evidence && touch /evidence/.initialized && chown -R nvda:nvda /evidence
COPY src src
COPY tests tests
COPY data/nvda.csv.dvc /data/nvda.csv.dvc
COPY dvc-cache /tmp/nvda-dvc-cache
COPY scripts/package_dataset.py /tmp/package_dataset.py
RUN python /tmp/package_dataset.py /data/nvda.csv.dvc /tmp/nvda-dvc-cache /data/nvda.csv
ENV DATASET_PATH=/data/nvda.csv EVIDENCE_PATH=/evidence
ENTRYPOINT ["python", "-m", "nvda.container_start"]
EXPOSE 8000
CMD ["python", "-m", "nvda.app"]
