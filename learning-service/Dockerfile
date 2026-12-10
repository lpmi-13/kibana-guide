# Pinned by digest (Python 3.12.16 on Alpine 3.25, pulled 2026-12-09); update the tag and digest together.
FROM python:3.12-alpine@sha256:f78d4aeebc7903c6a445e7480e2d765dc0f67e6d235564e66f1f556172e60612

WORKDIR /app
COPY learning-service/server.py ./
COPY learning-service/engine ./engine
COPY learning /app/learning
CMD ["python", "/app/server.py"]
