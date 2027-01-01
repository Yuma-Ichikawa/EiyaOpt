# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm AS build
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends g++ && rm -rf /var/lib/apt/lists/*
COPY deploy/requirements.lock ./
RUN python -m venv /opt/venv && /opt/venv/bin/python -m pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock
COPY pyproject.toml README.md LICENSE setup.py MANIFEST.in ./
COPY native/ native/
COPY src/ src/
RUN /opt/venv/bin/python -m pip install --no-cache-dir --no-deps . && \
    /opt/venv/bin/python -c "from eiyaopt import _core, _graph, _knapsack, _routes, _search, _selection, _spatial, _spins, _tour"

FROM python:3.12-slim-bookworm
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 libgomp1 && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 CMD ["python","-c","from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/healthz',timeout=2).read()"]
ENTRYPOINT ["eiyaopt"]
CMD ["serve","--host","0.0.0.0","--port","8000"]
