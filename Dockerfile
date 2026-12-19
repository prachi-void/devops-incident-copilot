FROM python:3.12-slim-bookworm AS build
WORKDIR /build
COPY requirements.txt ./
COPY relay/__init__.py relay/download_models.py ./relay/
RUN python -m pip install --no-cache-dir --prefix=/install -r requirements.txt
RUN PYTHONPATH=/install/lib/python3.12/site-packages python -m relay.download_models

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp \
    RELAY_DB=/data/relay.db RELAY_TRAINING_DIR=/data/training RELAY_RUNS_DIR=/data/runs \
    RELAY_EMPTY=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
RUN apt-get update && apt-get install -y --no-install-recommends git libgomp1 tesseract-ocr-eng tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 relay && useradd --uid 10001 --gid 10001 --no-create-home relay \
    && install -d -o relay -g relay -m 0750 /data
WORKDIR /app
COPY --from=build /install/ /usr/local/
COPY --from=build /build/.models/ ./.models/
COPY app.py ./
COPY relay/*.py ./relay/
COPY relay/ml/*.py ./relay/ml/
COPY static/ ./static/
USER 10001:10001
EXPOSE 8791
HEALTHCHECK --interval=20s --timeout=8s --start-period=45s --retries=3 \
    CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8791/health/ready',timeout=6)"]
CMD ["python","-m","uvicorn","app:app","--host","0.0.0.0","--port","8791","--workers","1","--no-proxy-headers"]
