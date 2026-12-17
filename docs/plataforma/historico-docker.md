# Referencia histórica de Docker. Entorno retirado

# Plataforma de datos de EngineX

> El Compose por defecto corresponde al entorno local. Para seguir las instrucciones de la plataforma con TLS, ejecuta desde la raiz:
> `export COMPOSE_FILE=docker-compose.plataforma.yml COMPOSE_PROJECT_NAME=enginex-plataforma`.
> La plataforma usa las variables de `.env.example` y un proyecto con volumenes propios. Usa los puertos en un entorno donde esten libres.

Esta carpeta reúne la documentación de la parte de plataforma: Elasticsearch,
Logstash, Kibana y Metricbeat. La aplicación (API, web, modelos) se documenta en
el [README principal](../../README.md).

## Entregables del enunciado

| Entregable | Ruta | Documentación |
| --- | --- | --- |
| `elasticsearch.yml` de cada nodo | `config/elk/elasticsearch/node-1.yml`, `node-2.yml`, `node-3.yml` | [seguridad.md](seguridad.md) |
| Certificados e `instances.yml` | `config/elk/elasticsearch/instances.yml`, `scripts/plataforma/copiar_ca.sh` | [seguridad.md](seguridad.md) |
| Roles y usuarios | `config/elk/elasticsearch/seguridad/roles/` | [api-keys.md](api-keys.md) |
| API keys (sin secretos) | `docs/plataforma/api-keys.json` | [api-keys.md](api-keys.md) |
| `pipelines.yml` y ficheros `.conf` | `config/elk/logstash/` | [logstash.md](logstash.md) |
| Plantillas de índice y mappings | `config/elk/elasticsearch/templates/` | [mappings.md](mappings.md) |
| Políticas ILM | `config/elk/elasticsearch/ilm/` | [ilm.md](ilm.md) |
| Consultas de Elasticsearch | `docs/plataforma/consultas/` | [consultas/README.md](consultas/README.md) |
| `kibana.yml` | `config/elk/kibana/kibana.yml` | [kibana.md](kibana.md) |
| Dashboards exportados (`.ndjson`) | `config/elk/kibana/saved_objects/enginex-dashboards.ndjson` | [kibana.md](kibana.md) |
| Reglas y conector de alertas | `scripts/plataforma/crear_alertas.sh` | [alertas.md](alertas.md) |
| Metricbeat y sus módulos | `config/elk/metricbeat/` | [metricbeat.md](metricbeat.md) |
| Clúster distribuido de tres VMs | `config/elk/elasticsearch/distribuido/`, perfil `distribuido` de `docker-compose.plataforma.yml` | [cluster.md](cluster.md) |
| Prueba de alta disponibilidad | `scripts/plataforma/ha/estado.sh` | [ha.md](ha.md) |
| Informe de redundancia | `docs/plataforma/ha-report.md` | [ha-report.md](ha-report.md) |
| Evidencias de ejecución | `docs/plataforma/evidencias/` | — |

## Guías

| Guía | Para qué sirve |
| --- | --- |
| [despliegue.md](despliegue.md) | Arrancar el stack desde cero solo con lo que hay en el repo. |
| [problemas.md](problemas.md) | Errores habituales y cómo resolverlos. |
| [seguridad.md](seguridad.md) | TLS, usuarios, roles y API keys. |
| [api-keys.md](api-keys.md) | Crear, probar y rotar las claves. |
| [logstash.md](logstash.md) | Pipelines, grok, sincedb e índices diarios. |
| [mappings.md](mappings.md) | Plantillas, analizadores y campos. |
| [ilm.md](ilm.md) | Retención y rollover. |
| [consultas/README.md](consultas/README.md) | Consultas de ejemplo con resultados reales. |
| [kibana.md](kibana.md) | Data views, dashboards y exportación. |
| [alertas.md](alertas.md) | Reglas, conector y prueba de CPU. |
| [metricbeat.md](metricbeat.md) | Métricas de sistema, Elasticsearch, Kibana y Logstash. |
| [cluster.md](cluster.md) | Arquitectura de las tres VMs, red y quórum. |
| [preparar-vms.md](preparar-vms.md) | Crear las VMs y comprobar el acceso SSH. |
| [cluster-instalacion.md](cluster-instalacion.md) | Instalar Elasticsearch y el perfil distribuido en cada VM. |
| [ha.md](ha.md) | Procedimiento de caída de un nodo. |
| [ha-report.md](ha-report.md) | Resultados y limitaciones de la prueba. |

## Scripts

Todos los scripts cargan `.env` si existe y aceptan `ES_URL` y `KIBANA_URL`.

| Script | Qué hace |
| --- | --- |
| `scripts/plataforma/copiar_ca.sh` | Copia la CA del volumen de Docker a `certs/ca.crt`. |
| `scripts/plataforma/cargar_plantillas.sh` | Carga plantillas y component templates. |
| `scripts/plataforma/cargar_ilm.sh` | Carga solo las políticas ILM. |
| `scripts/plataforma/probar_ilm.sh` | Acelera la comprobación de ILM y la restaura. |
| `scripts/plataforma/migrar_historial_alias.sh` | Migra el historial a un alias con rollover. |
| `scripts/plataforma/reindexar_manuales.sh` | Prepara y comprueba una copia de manuales con el nuevo analizador. |
| `scripts/plataforma/crear_api_keys.sh` | Crea roles, usuarios y API keys. |
| `scripts/plataforma/probar_api_keys.sh` | Comprueba los privilegios de cada clave. |
| `scripts/plataforma/consultas.py` | Ejecuta las ocho consultas de ejemplo. |
| `scripts/plataforma/crear_data_views.sh` | Crea o actualiza los data views. |
| `scripts/plataforma/crear_dashboards.py` | Crea los dashboards y sus visualizaciones. |
| `scripts/plataforma/exportar_kibana.sh` | Exporta los objetos de Kibana a NDJSON. |
| `scripts/plataforma/crear_alertas.sh` | Crea el conector y las reglas de alerta. |
| `scripts/plataforma/ha/estado.sh` | Captura el estado del clúster para la prueba de HA. |
| `scripts/plataforma/cluster/generar_certificados.sh` | Genera la CA y los certificados con las IPs de las VMs. |
| `scripts/plataforma/cluster/comprobar_conectividad.sh` | Comprueba 9200/9300 en las tres VMs. |


## Estado verificado en el despliegue actual

- El clúster activo ejecuta tres contenedores de Elasticsearch en un servidor. Usa HTTP sin seguridad de Elasticsearch.
- Logstash usa un único filtro Grok compartido con la configuración de plataforma. Se verificó una línea válida y una inválida antes y después de reiniciar, y se consultó la línea válida desde Kibana. El scraper de Mazda produjo eventos reales con año, modelo y duración.
- Kibana tiene tres dashboards de EngineX actualizados y exportados. La alerta y el panel usan CPU normalizada. Las preguntas y las conversaciones usan vistas distintas. El panel de marcas agrupa por `marca_normalizada` y la red se muestra en bytes por segundo por interfaz.
- El historial real usa el alias `enginex-historial` y su índice de escritura está gestionado por ILM. La simulación comprobó que el índice todavía no alcanza los umbrales de rollover. Los dos índices diarios de errores existentes están gestionados con una retención de 30 días.
- Los permisos de cinco claves y el acceso de la API y el indexador por TLS se probaron en un Elasticsearch aislado. Las claves del entorno definitivo se generan al desplegar el clúster seguro.
- Se copiaron los 261.630 fragmentos a `enginex-manuales-v2` con el analizador de EngineX. Coinciden los conteos y los 20 embeddings comparados. La API del servidor consulta ahora ese índice. Se configuró `ELASTIC_INDEX=enginex-manuales-v2` y se verificó la misma respuesta del endpoint de años del Mazda CX-5 antes y después del cambio.
- Las tres VMs, la monitorización por VM y la caída de cada nodo se documentarán con evidencias de dicho entorno. El primer paso es [preparar las VMs y verificar SSH](preparar-vms.md).

Resultados de las comprobaciones en [evidencias/bda-seguimiento](evidencias/bda-seguimiento/).
