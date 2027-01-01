FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt \
 && install -d -o 10001 -g 10001 -m 0700 /data
COPY VERSION upstream.json config.yaml ./
COPY app app
USER 10001:10001
EXPOSE 8787
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health',timeout=3)"]
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8787","--no-proxy-headers","--no-access-log","--limit-concurrency","8"]
