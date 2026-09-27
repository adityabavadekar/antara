FROM python:3.12-slim

RUN pip install --no-cache-dir uv \
    && uv pip install --system --no-cache "mlflow[auth]==3.16.0" "psycopg[binary]" boto3

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 5000

ENTRYPOINT ["/entrypoint.sh"]
