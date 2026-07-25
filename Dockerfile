FROM python:3.12-slim

WORKDIR /app

COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server/src/ ./src/
COPY server/config/ ./config/

EXPOSE 8080
CMD ["python", "-m", "src.main"]
