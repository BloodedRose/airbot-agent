FROM python:3.12-slim
WORKDIR /agent
COPY req.txt .
COPY .env .
RUN pip install --no-cache-dir -r req.txt
COPY ./app ./app
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]