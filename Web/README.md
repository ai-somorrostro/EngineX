# Enginex Web

Catálogo de Enginex con Flask y PostgreSQL.

## Arranque local

Desde la raíz del proyecto, con Python 3.10 o superior y PostgreSQL instalado.

```bash
cd Web
../.venv/bin/python -m pip install -r requirements.txt
bash postgres_local.sh
../.venv/bin/python importar_datos.py
../.venv/bin/python -m flask --app app run --port 8085
```

Abre [Enginex](http://127.0.0.1:8085). El ejemplo usa el entorno `.venv` de la raíz del proyecto.

Durante el desarrollo, añade `--debug` al comando de Flask para reiniciar el servidor al editar Python. Actualiza la página en el navegador para ver los cambios.

`postgres_local.sh` inicializa la base la primera vez y la arranca como proceso local. Puedes indicar la carpeta de ejecutables de PostgreSQL con `ENGINEX_POSTGRES_BIN`. Para detener la base, ejecuta `bash postgres_local.sh stop` desde `Web`.

## Datos

`importar_datos.py` carga `../data/csv/mazda-catalogo.csv` en la tabla `catalogo` de PostgreSQL. Vuelve a ejecutar el importador cuando edites ese CSV. El catálogo muestra las filas con manual. Si dos coches comparten un PDF, cada uno tiene su propia ficha con los datos de su fila.

El catálogo agrupa por marca y modelo y muestra el rango de años disponibles. En la ficha se puede elegir el año. Las ediciones de mitad de año de Mazda, como `2017.5`, se consultan por su año natural. La fila importada conserva el código de modelo y el valor original. La web sirve los PDF de `../data/docs` y los PNG originales de `../data/images`. Para las portadas y el giro, lee los archivos numerados, como `1_cx-5_principal_001.png`, de la carpeta que indique `ruta_imagenes`.

La base escucha en `127.0.0.1:55432` y guarda sus datos en `Web/.postgres-local`.

Puedes cambiar la carpeta de datos con `ENGINEX_DATA_DIR`. Exporta `ENGINEX_DB_PORT` y `ENGINEX_DB_PASSWORD` para usar los mismos valores al arrancar PostgreSQL y al ejecutar Python. La contraseña se fija al inicializar la base.

## Código

- `importar_datos.py` lee el CSV y guarda sus filas en PostgreSQL.
- `base_datos.py` configura la conexión y consulta el catálogo.
- `app.py` sirve las páginas, los manuales y las imágenes.
- `templates/` y `static/` contienen las vistas, los estilos, el buscador, el visor 360°, el chat y la videollamada. El chat y la llamada usan la API configurada en `ENGINEX_CHAT_API_URL` (por defecto, `http://127.0.0.1:8000`).
