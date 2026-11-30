# EngineX

## Preparación de documentos

Preparamos los manuales PDF y las fichas CSV para que Antonio Lobato pueda
buscar información y citar de dónde sale. Los PDF van en `data/docs/<marca>/`
y los CSV en `data/csv/`. El resultado queda en `data/markdown/`, ordenado
por marca. Cada fragmento conserva la página del manual o la fila del CSV.

Las imágenes incrustadas se guardan en `data/images/<marca>/<modelo>/`.
Por ejemplo, las del Mazda CX-3 quedan en `data/images/mazda/cx-3/`.
Si una imagen se repite en el mismo modelo, se guarda una vez y se enlaza
desde todas las páginas donde aparece.

### Cómo ejecutarlo

Con el entorno Python del proyecto activo, desde la raíz del repositorio:

```sh
python -m rag.run_chunking
python -m rag.run_chunking --file data/docs/mazda/2022_cx-3_manual_en_optimized.pdf
```

Usa `--force` para regenerar un Markdown existente o `--text-only` para
extraer solo el texto. El flujo usa Prefect y puede publicar los fragmentos
en Kafka mediante `KAFKA_BOOTSTRAP_SERVERS` y `KAFKA_TOPIC`. Para dejarlo
escuchando en Prefect, ejecútalo con `--serve`.
