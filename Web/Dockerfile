FROM python:3.12-slim

WORKDIR /app/Web

COPY Web/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY Web/ ./

EXPOSE 8085

CMD ["python", "-m", "flask", "--app", "app", "run", "--host", "0.0.0.0", "--port", "8085"]
