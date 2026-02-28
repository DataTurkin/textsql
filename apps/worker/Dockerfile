FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml /app/
COPY apps /app/apps
RUN pip install --no-cache-dir --retries 20 --timeout 120 -e .
COPY datasets /app/datasets
COPY configs /app/configs
CMD ["python", "-m", "apps.worker.build_index", "--ddl", "/app/datasets/schema_demo/schema.sql"]
