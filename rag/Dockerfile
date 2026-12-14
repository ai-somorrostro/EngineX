FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir \
    fastapi \
    uvicorn[standard] \
    pydantic \
    pillow \
    polars \
    numpy \
    safetensors \
    transformers \
    sentence-transformers \
    torch

COPY rag/ ./rag/
COPY modelos_embeding/embedder.py ./modelos_embeding/embedder.py

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "rag.api:app", "--host", "0.0.0.0", "--port", "8000"]
