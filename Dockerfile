FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "fastapi<0.130" "uvicorn<0.40"
COPY ferry ./ferry
ENV FERRY_SERVICE=1 FERRY_DB=/app/var/ferry.db
RUN mkdir -p /app/var
EXPOSE 8000
CMD ["uvicorn", "ferry.api:app", "--host", "0.0.0.0", "--port", "8000"]
