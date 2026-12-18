FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 EMBEDDING_DIR=/opt/minilm
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && mkdir -p /opt/minilm && chown 10001:10001 /opt/minilm
USER 10001:10001
RUN python -m invoice_buddy.embeddings
EXPOSE 8000
CMD ["uvicorn", "invoice_buddy.api:app", "--host", "0.0.0.0", "--port", "8000"]
