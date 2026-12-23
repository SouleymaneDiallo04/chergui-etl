FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY chergui ./chergui
COPY config ./config
COPY sql ./sql
RUN pip install --no-cache-dir .

# Le paquet lit config/ et sql/ relativement à la racine du projet.
ENV PYTHONPATH=/app
ENTRYPOINT ["python", "-m", "chergui"]
CMD ["run"]
