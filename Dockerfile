FROM python:3.13-slim

WORKDIR /code

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && python -m scripts.seed_base && if [ \"$SEED_DEMO\" = \"true\" ]; then python -m scripts.seed_demo; fi && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
