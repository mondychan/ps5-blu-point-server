FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
LABEL org.opencontainers.image.source="https://github.com/mondychan/ps5-blu-point-server" \
      io.hass.name="Blu-Point Server" io.hass.type="addon"
WORKDIR /srv
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends libseccomp2 && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt \
 && install -d -o 10001 -g 10001 -m 0700 /data
COPY VERSION upstream.json manager-defaults.yaml ./
COPY app app
EXPOSE 8787
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health',timeout=3)"]
CMD ["python", "-I", "/srv/app/entrypoint.py"]
