FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN pip install --no-cache-dir jsonschema Pillow requests

COPY . .

EXPOSE 8080

CMD ["python", "scripts/launch_studio.py", "--host", "0.0.0.0", "--port", "8080", "--no-browser"]
