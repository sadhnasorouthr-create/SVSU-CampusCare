FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 CAMPUSCARE_DB=/data/campuscare.db CAMPUSCARE_UPLOADS=/data/uploads
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /data && useradd -m app && chown -R app /app /data
USER app
VOLUME /data
EXPOSE 8000
# --preload so the database is created and seeded once, not by every worker
CMD ["sh", "-c", "gunicorn --preload -w 2 -b 0.0.0.0:${PORT:-8000} app:app"]
