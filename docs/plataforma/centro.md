# EngineX en las máquinas del centro

Comprobación del 17 de diciembre de 2026. La [carpeta de evidencias](evidencias/centro/) contiene mediciones de este despliegue. Los informes anteriores de Docker se conservan como antecedentes.

## Distribución y acceso

| Máquina | IP | Servicios activos |
| --- | --- | --- |
| g6-es-node-1 | 192.168.136.201 | Elasticsearch y Metricbeat |
| g6-es-node-2 | 192.168.136.217 | Elasticsearch y Metricbeat |
| g6-es-node-3 | 192.168.136.203 | Elasticsearch y Metricbeat |
| g6-logstash-kibana | 192.168.136.204 | Kibana, Logstash y Metricbeat |
| g6-gpu | 192.168.136.214, SSH por 2206 | Web, API, modelos, PostgreSQL, Kafka, Prefect, ngrok y scraper |

Las cuatro máquinas asignadas por el centro son instancias LXC de Ubuntu 24.04. Cada una tiene su propio sistema de servicios. El clúster **enginex-bda-g6** usa Elastic 9.5.5 nativo. Cada nodo tiene 4 GiB de RAM y 1.536 MiB de heap. La cuarta instancia tiene 6 GiB. La API y la web siguen en Docker en g6-gpu. El perfil `legado-local` y el conector anterior están parados. Se conservan los volúmenes antiguos.

1. Desde la red del centro, abre [Kibana](https://192.168.136.204:5601). La autoridad certificadora del grupo está en `~/bda-g6/public/ca.crt` de g6-gpu. Comprueba su huella antes de confiar en ella.
2. Para consultar los paneles usa la cuenta de lectura `enginex_lectura`. El grupo puede recuperar su contraseña con `sudo cat /root/enginex/lectura.pass` en g6-es-node-1. Evita proyectar la terminal al hacerlo. Para administrar reglas se usa `enginex_paneles` con credenciales en el fichero privado `.env` de g6-gpu.
3. En **Dashboards** busca ENGINEX. **Ingesta y catálogo** y **Chatbot** abren los últimos 30 días. **Operación** abre los últimos 15 minutos. La tabla de disparos registrados usa los últimos siete días. Cambia la ventana si la demostración se hace más tarde.
4. En g6-gpu, desde `~/EngineX`, ejecuta `.venv/bin/python scripts/plataforma/verificar_centro.py`. La prueba vuelve a consultar los servicios y actualiza `estado.json`. En el momento de la prueba había 261.630 fragmentos con vectores de 768 dimensiones, 311 vehículos, 62 preguntas y 14 conversaciones. El valor de `_cat/indices` incluye documentos anidados. Para contar preguntas utiliza `GET enginex-historial/_count`.

## Seguridad y aplicación

El tráfico entre nodos usa TLS mutuo por 9300. Los clientes verifican el certificado HTTPS de cada nodo por 9200. El acceso anónimo devuelve 401. Cada servicio utiliza su propia clave. La API solo recibe la del asistente y el certificado público montado en solo lectura. El indexador ejecutado desde su CLI carga `INDEXADOR_API_KEY` y la CA del host. La creación forzada requiere permisos de mantenimiento que la clave normal no tiene.

La prueba de [permisos](evidencias/centro/permisos.json) contrasta un permiso concedido y otro denegado por clave, junto con un intento real de lectura prohibida. Las ocho respuestas fueron 403. Para repetirla en el nodo 1 se puede usar `sudo bash -c 'cd /root/enginex && python3 pruebas.py'`. Las claves, certificados privados y contraseñas quedan fuera del repositorio.

## Demostración de Logstash

1. En g6-gpu comprueba `systemctl --user is-active enginex-logs.timer enginex-kafka.service`. El temporizador sincroniza los archivos de `data/logs/scraper/` cada 12 segundos por SSH, conservando el inodo de destino con rsync. La cuenta de sincronización está restringida. Kafka llega por un túnel a 127.0.0.1:9092 en la cuarta máquina.
2. En `~/EngineX` ejecuta `.venv/bin/python -m rag.scrapers.scrapermazda --anios 2025 --workers 1 --sin-pdfs --sin-fotos --sin-csv`. Se consultan los modelos y se escriben los tiempos sin modificar el catálogo.
3. En **Discover** elige **EngineX - Logs de scraping**, selecciona los últimos 15 minutos y filtra por `scraper: "mazda" and modelo: *`. Añade las columnas `nivel`, `anio`, `modelo`, `http_status` y `duration_ms`. Actualiza después de 30 segundos. En la prueba se recibieron 12 líneas nuevas de 2025.
4. En Dev Tools consulta `GET enginex-scraping-logs-*,enginex-scraping-errores-*/_count`. Espera a que termine el scraper. Ejecuta `sudo systemctl restart logstash` en 192.168.136.204. Espera al arranque de los tres pipelines y repite la consulta. Sin líneas nuevas, el recuento debe mantenerse. Los JSON de antes y después acreditan los mismos 26 identificadores, con 24 líneas de modelos reales. Después se añadió una línea de control para activar la alerta.
5. El filtro compartido está en [020-filter-grok.conf](../../config/elk/logstash/pipelines/enginex-scraping-logs/020-filter-grok.conf). Elimina los campos auxiliares incompatibles con la plantilla estricta. Logstash lee en `/var/lib/enginex-sync/entrada/scraper` y guarda la posición en `/var/lib/logstash/sincedb_scraping_logs`. Las líneas no interpretables van al índice diario de errores.
6. Los otros pipelines son documentos y carga inicial. El HTTP de documentos está restringido a 127.0.0.1:8080 de la cuarta máquina. La API de monitorización está en 127.0.0.1:9600. El catálogo se migró conservando los IDs originales. El pipeline CSV espera una carga explícita en `/var/lib/logstash/catalogo/mazda-catalogo.csv`. No se reprodujo el CSV encima del catálogo migrado.

## Qué muestran los paneles y alertas

La [exportación NDJSON](../../config/elk/kibana/saved_objects/enginex-dashboards.ndjson) contiene tres dashboards, 19 visualizaciones Lens y ocho vistas de datos.

- **Ingesta y catálogo** muestra logs con modelo y estado HTTP, duración media por scraper y estado HTTP, y rechazos de formato por archivo. El indicador de catálogo cuenta vehículos con marca y modelo informados. En la comprobación había 310 de los 311 documentos del índice.
- **Operación** muestra CPU media normalizada, memoria media y uso máximo de disco en una tabla por máquina. La red se representa en bytes por segundo por máquina e interfaz, excluyendo el tráfico local de loopback. La tabla de nodos muestra las muestras recibidas en el periodo. La de alertas cuenta los disparos que guardó el conector en los últimos siete días. La GPU NVIDIA de g6-gpu se recoge aparte mediante nvidia-smi y aparece en Operación. Consulta [monitorización GPU](gpu.md).
- **Chatbot** muestra totales y evolución de preguntas y conversaciones desde vistas distintas. Las conversaciones se agrupan por fecha de última actualización. El percentil 95 refleja la latencia alta de las respuestas con duración registrada. Las tablas de marcas y estados usan `marca_normalizada` y `estado`. El panel no muestra el texto de las preguntas.

Las cinco reglas se ejecutan cada minuto. Vigilan CPU superior al 80 % de media en cinco minutos, disco por encima del 85 %, 24 horas sin logs, cinco minutos sin métricas y errores de formato en los últimos 30 minutos. El conector escribe en `enginex-alertas`. La [captura de la alerta](evidencias/centro/alerta-activa.png) corresponde a una línea de prueba mal formada. La ausencia de métricas también disparó la regla durante un retraso del almacenamiento.

## Índices y disponibilidad

- El alias `enginex-manuales` apunta a `enginex-manuales-v2`. El campo `text` tiene los analizadores `enginex_ingles` y `enginex_ingles_busqueda`. La consulta 4 usa cláusulas opcionales y ha encontrado Mazda y Audi. Las ocho consultas se ejecutan con `.venv/bin/python scripts/plataforma/consultas.py --limite 1`.
- El historial escribe en `enginex-historial-000001` a través de `enginex-historial`. El rollover se activa a los siete días o al llegar el primario a 1 GB. La política elimina a los 90 días desde el rollover. Las políticas de logs y errores eliminan a los 30 días. La simulación del rollover no cambió el índice. La API registra una advertencia si falla la escritura de una pregunta.
- La prueba de disponibilidad detuvo el servicio Elasticsearch del nodo 2. La secuencia registrada fue verde con tres nodos, amarillo con dos y verde con tres. La API respondió 200 en los tres casos y devolvió los mismos 11 años del CX-5. El nodo 2 registró esperas de disco de hasta 63 segundos. Se amplió el tiempo de espera del envío de métricas a 180 segundos y se validaron las cuatro fuentes después de la recuperación.
- Para revisar la salud utiliza `GET _cluster/health`, `GET _cat/nodes?v` y `GET enginex-historial/_ilm/explain` con una cuenta autorizada. En cada máquina comprueba los servicios con `systemctl is-active`. El respaldo local no recibe los cambios posteriores a la migración.

## Límites observados

La cuenta enginex_paneles dispone de `view_index_metadata` sobre el alias `.alerts-stack.alerts-default`. Las pruebas de [permisos y campos](evidencias/centro/filtros-kibana.json) confirman que la lectura y la escritura de documentos en ese alias siguen denegadas. Status y Tags reconocen sus campos, pero los desplegables no ofrecieron valores en la prueba. Group pide `kibana.alert.group.value`, ausente incluso al consultar el esquema como administrador. Al quitar el filtro inicial `active` se ven las dos alertas recuperadas.

Para mostrar los disparos por grupo, usa Discover con la vista **EngineX - Alertas** y el día 17 de diciembre de 2026 en UTC. Filtra por `rule_name.keyword : "EngineX - Error de formato del scraper" and alert_group.keyword : "all documents"`. El índice del conector contiene dos disparos para esa selección. El estado actual se consulta en la regla de Kibana.

[Consulta verificada en Discover](evidencias/centro/filtros-discover.png) · [Abrir la consulta en el centro](https://192.168.136.204:5601/app/discover#/?_g=%28time:%28from:'2026-12-17T00:00:00.000Z',to:'2026-12-18T00:00:00.000Z'%29%29&_a=%28columns:!%28rule_name,alert_group,message%29,filters:!%28%29,index:'bd21049f-397c-4a66-9770-d6c92ad6d008',interval:auto,query:%28language:kuery,query:'rule_name.keyword%20%3A%20%22EngineX%20-%20Error%20de%20formato%20del%20scraper%22%20and%20alert_group.keyword%20%3A%20%22all%20documents%22'%29,sort:!%28!%28'@timestamp',desc%29%29%29)

Al comprobar la escritura del historial se simuló un fallo en la función del contenedor y se confirmó una advertencia, sin interrumpir el servicio.

Las esperas de disco del centro provocaron retrasos en Metricbeat y en el gestor de tareas de Kibana. Tras la recuperación, se verificaron los servicios habilitados, Kibana disponible, los tres nodos en verde, datos recientes de las cuatro máquinas y respuestas 200 de la web y de la API.
