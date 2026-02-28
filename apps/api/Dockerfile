FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml /app/
COPY apps /app/apps
RUN pip install --no-cache-dir --retries 20 --timeout 120 -e .
COPY configs /app/configs
COPY datasets /app/datasets
CMD ["python", "-m", "apps.api.main"]
