FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS dependencies
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 LITELLM_LOCAL_MODEL_COST_MAP=True OPENAI_AGENTS_DISABLE_TRACING=1 DO_NOT_TRACK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM dependencies AS runtime
RUN useradd --create-home --uid 10001 ontorbit && install -d -o ontorbit -g ontorbit -m 700 /data
COPY ontorbit ./ontorbit
COPY --from=web /web/dist ./web/dist
USER ontorbit
EXPOSE 8080
CMD ["uvicorn", "ontorbit.api:app", "--host", "0.0.0.0", "--port", "8080", "--no-proxy-headers"]
