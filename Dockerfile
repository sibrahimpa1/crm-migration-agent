FROM python:3.12-slim
WORKDIR /app
COPY requirements-service.txt .
RUN pip install --no-cache-dir -r requirements-service.txt \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin ferry \
 && install -d -o ferry -g ferry /app/var
COPY ferry ./ferry
USER ferry
ENV FERRY_SERVICE=1 FERRY_DB=/app/var/ferry.db PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
VOLUME /app/var
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/ready', timeout=3)"]
CMD ["uvicorn", "ferry.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--timeout-graceful-shutdown", "30"]
