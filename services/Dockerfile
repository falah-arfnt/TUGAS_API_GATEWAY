FROM python:3.12-alpine

ARG SERVICE_DIR
WORKDIR /app

COPY ${SERVICE_DIR}/app.py /app/app.py

ENV PYTHONUNBUFFERED=1
CMD ["python", "/app/app.py"]
