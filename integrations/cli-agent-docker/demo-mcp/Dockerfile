FROM python:3.13-slim

RUN python -m pip install --no-cache-dir "mcp==1.30.0"
WORKDIR /app
COPY server.py /app/server.py
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10002:10002
EXPOSE 8001
CMD ["python", "/app/server.py"]
