FROM python:3.12-slim
RUN pip install --no-cache-dir fastapi "uvicorn[standard]" httpx redis "psycopg[binary]" prometheus-client
WORKDIR /app
COPY main.py .
CMD ["sh", "-c", "if [ \"$ROLE\" = loadgen ]; then python main.py; else uvicorn main:app --host 0.0.0.0 --port 8000 --no-access-log; fi"]
