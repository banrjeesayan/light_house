FROM node:22-slim AS frontend
WORKDIR /ui/app/frontend
COPY app/frontend/package.json app/frontend/package-lock.json ./
RUN npm ci
COPY app/frontend ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 LIGHTHOUSE_DATA=/data
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --system --uid 10001 lighthouse && mkdir -p /data && chown lighthouse /data
COPY app ./app
COPY --from=frontend /ui/app/static ./app/static
USER lighthouse
EXPOSE 8000
CMD ["python", "-m", "app.deploy"]
