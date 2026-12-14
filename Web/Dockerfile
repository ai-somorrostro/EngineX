FROM python:3.12-slim

WORKDIR /app/Web

COPY Web/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY Web/ ./

EXPOSE 8085

CMD ["sh", "-c", "python importar_datos.py --si-vacio && exec gunicorn --bind 0.0.0.0:8085 --workers 2 --threads 4 --timeout 200 app:app"]
