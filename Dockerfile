FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY support support
COPY payments payments
COPY policies policies
RUN useradd --system app
USER app
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn support.api:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
