FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY flaglab/__init__.py flaglab/protocol.py flaglab/service.py flaglab/worker.py /app/flaglab/
USER 65534:65534
ENTRYPOINT ["python", "-m", "flaglab.worker"]
