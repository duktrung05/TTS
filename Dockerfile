FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgomp1 && rm -rf /var/lib/apt/lists/*
COPY README.md pyproject.toml ./
COPY backend ./backend
RUN python -m pip install --no-cache-dir '.[demo]'
COPY frontend ./frontend
ENV PYTHONPATH=/app/backend
CMD ["python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8501"]
