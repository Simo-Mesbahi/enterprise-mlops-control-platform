FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS python

FROM python AS serving-build
COPY requirements-serving.txt /tmp/dependencies.txt
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/dependencies.txt

FROM python AS control-build
COPY requirements-control.txt /tmp/dependencies.txt
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/dependencies.txt

FROM python AS runtime
RUN groupadd -g 10001 mlops && useradd --system -u 10001 -g mlops -d /srv -s /usr/sbin/nologin mlops \
 && mkdir -p /srv/state && chown -R mlops:mlops /srv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MLOPS_ROOT=/srv/state \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1
WORKDIR /srv
COPY --chown=10001:10001 mlops /srv/mlops
USER 10001:10001

FROM runtime AS control
COPY --from=control-build /opt/venv /opt/venv
COPY --chown=10001:10001 dags /srv/dags
COPY --chown=10001:10001 data /srv/data
ENV AIRFLOW_HOME=/srv/state/airflow \
    AIRFLOW__CORE__DAGS_FOLDER=/srv/dags \
    AIRFLOW__CORE__LOAD_EXAMPLES=False \
    MLOPS_SOURCE=/srv/data/WPU1017.csv \
    MLFLOW_ENABLE_TELEMETRY=false
CMD ["airflow", "standalone"]

FROM runtime AS serving
COPY --from=serving-build /opt/venv /opt/venv
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=2).close()"]
CMD ["uvicorn", "mlops.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--limit-concurrency", "64", "--timeout-keep-alive", "5"]
