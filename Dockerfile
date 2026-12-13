# One container for the whole game: build the screen, then serve it and /api with FastAPI.
# Render (and most hosts) give the port in $PORT; the server listens on 0.0.0.0:$PORT.
# No game state is kept on disk (SPEC 14.1, v1.6); set RECORDS_DIR only for analysis copies.

# --- stage 1: build the screen (frontend/dist) ---
FROM node:22-slim AS screen
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- stage 2: the Python server ---
FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    COACH_METHOD=rule
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Only what the server reads at run time.
COPY backend/ backend/
COPY scripts/inventory_rules.py scripts/inventory_rules.py
COPY data/inventory.json data/inventory.json
COPY --from=screen /app/frontend/dist frontend/dist
RUN useradd --create-home --uid 10001 app
USER app
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn backend.app:app --host 0.0.0.0 --port \"${PORT}\""]
