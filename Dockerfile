FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY chergui ./chergui
COPY config ./config
COPY sql ./sql
COPY warehouse ./warehouse
RUN pip install --no-cache-dir ".[stream]"

# Le paquet lit config/, sql/ et warehouse/ relativement à la racine du projet.
ENV PYTHONPATH=/app
ENTRYPOINT ["python", "-m", "chergui"]
CMD ["run"]
