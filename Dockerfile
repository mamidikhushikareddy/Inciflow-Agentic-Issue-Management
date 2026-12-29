FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src/ src/
COPY alembic.ini ./
COPY migrations/ migrations/
RUN pip install --no-cache-dir . && useradd --create-home --uid 10001 appuser
USER appuser
EXPOSE 8000
CMD ["uvicorn", "inciflow.main:app", "--host", "0.0.0.0", "--port", "8000"]
