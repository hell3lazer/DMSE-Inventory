FROM node:22-alpine AS frontend-builder
WORKDIR /frontend
COPY app/package.json app/package-lock.json* ./
RUN npm install
COPY app/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY . .
COPY --from=frontend-builder /frontend/dist/spa /app/app/dist/spa

RUN python manage.py collectstatic --noinput

EXPOSE 8000
CMD ["gunicorn", "greaterwms.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
