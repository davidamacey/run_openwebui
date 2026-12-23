# Hearth gateway: video job adapter and model status feed. Multi-stage, slim, non-root.
FROM python:3.12-slim@sha256:4840d514c583a4d3d8cad3940e68dee6f0f6f3635c12fcd0a3d74c21a5b93a54 AS build
WORKDIR /src
COPY pyproject.toml ./
COPY hearth_gateway ./hearth_gateway
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.12-slim@sha256:4840d514c583a4d3d8cad3940e68dee6f0f6f3635c12fcd0a3d74c21a5b93a54
COPY --from=build /install /usr/local
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin hearth \
    && mkdir /data && chown hearth /data
USER hearth
WORKDIR /data
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
    CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
CMD ["uvicorn", "hearth_gateway.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
