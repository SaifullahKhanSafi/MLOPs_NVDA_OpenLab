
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
USER nvda
EXPOSE 8000
CMD ["python", "-m", "nvda.app"]
