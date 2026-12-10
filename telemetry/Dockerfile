# Pinned by digest (Python 3.12.16 on Alpine 3.25, pulled 2026-12-09); update the tag and digest together.
FROM python:3.12-alpine@sha256:f78d4aeebc7903c6a445e7480e2d765dc0f67e6d235564e66f1f556172e60612

WORKDIR /app
COPY service.py index.html preparing.html favicon.svg favicon.png favicon.ico apple-touch-icon.png ./
CMD ["python", "/app/service.py"]
