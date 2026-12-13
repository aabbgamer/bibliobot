FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt requirements-biblio.txt ./
RUN pip install -r requirements.txt && pip install --no-deps -r requirements-biblio.txt
COPY bot ./bot
COPY nucleo ./nucleo
VOLUME ["/app/data"]
ENV DATA_DIR=/app/data
CMD ["python", "-m", "bot"]
