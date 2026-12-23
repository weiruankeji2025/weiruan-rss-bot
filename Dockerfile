FROM python:3.12-slim
WORKDIR /app
COPY app.py .
RUN useradd -m app && mkdir -p /app/data && chown -R app /app
USER app
ENV CONFIG_FILE=/app/config.json STATE_FILE=/app/data/seen.json POLL_INTERVAL=900
VOLUME ["/app/data"]
CMD ["python3", "app.py"]
