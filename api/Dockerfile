FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 amal \
    && mkdir -p /app/data \
    && chown -R amal:amal /app/data \
    && chmod 700 /app/data
COPY app ./app
COPY salam_nlp ./salam_nlp
ENV AMAL_ENV=production AMAL_DATABASE_PATH=/app/data/amal.sqlite3
USER amal
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
