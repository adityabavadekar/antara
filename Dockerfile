FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/src
ENV ANTARA_HOST=0.0.0.0

COPY pyproject.toml uv.lock README.md ./

RUN pip install --no-cache-dir uv && uv sync --frozen --no-dev --no-cache --extra serve

COPY src ./src
COPY params.yaml ./

EXPOSE 8000

CMD ["uv", "run", "--no-dev", "antara", "serve"]