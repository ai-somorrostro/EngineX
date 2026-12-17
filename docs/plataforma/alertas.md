# Alertas de Kibana

## Estado desplegado

Las alertas se han comprobado con el perfil local de `docker-compose.yml`.
Kibana está en `http://127.0.0.1:5601`. Su servicio recibe
`XPACK_ENCRYPTEDSAVEDOBJECTS_ENCRYPTIONKEY` desde `.env`. Usa un valor estable
de al menos 32 caracteres y conserva el mismo valor entre reinicios. El
perfil local mantiene la conexión HTTP a Elasticsearch.

Kibana confirma que tiene una clave de cifrado permanente y que los estados de
descifrado, ejecución y lectura están en `ok`. Las cuatro reglas están
habilitadas y sus últimas ejecuciones han terminado correctamente. La regla
**EngineX - Sin logs de scraping** está activa porque el índice no contiene
eventos recientes; las otras tres están inactivas mientras sus umbrales no se
cumplan.

El conector **EngineX - Alertas** escribe los cambios de estado en
`enginex-alertas`. El data view **EngineX - Alertas** permite consultar esos
documentos en Discover. Esta acción no envía correo ni mensajes externos.

La [captura de Kibana](evidencias/48/alerta-scraping-activa.png) muestra la
regla de scraping activa y su última ejecución correcta. El dashboard **[ENGINEX] Operación**
incluye el panel **Alertas disparadas**, que resume los avisos escritos por
el conector. En **Stack Management → Rules** se ve el estado actual de cada
regla. Para recrear el
data view, ejecuta `bash scripts/plataforma/crear_data_views.sh`.

## Reglas desplegadas

| Nombre | Índice | Filtro KQL | Agregación | Agrupación | Condición | Ventana |
| --- | --- | --- | --- | --- | --- | --- |
| `EngineX - CPU alta` | `metricbeat-*` | `metricset.name : "cpu"` | Average de `system.cpu.total.norm.pct` | Top 10 por `host.name` | Is above `0.8` (80 %) | 5 minutes |
| `EngineX - Disco lleno` | `metricbeat-*` | `metricset.name : "filesystem" and system.filesystem.used.pct : *` | Maximum de `system.filesystem.used.pct` | Top 50 por `host.name` | Is above `0.85` (85 %) | 5 minutes |
| `EngineX - Sin logs de scraping` | `enginex-scraping-logs-*` | Sin filtro | Count | All documents | Is below `1` | 24 hours |
| `EngineX - Metricbeat sin datos` | `metricbeat-*` | Sin filtro | Count | All documents | Is below `1` | 5 minutes |

Todas se comprueban cada minuto. El campo normalizado de CPU mantiene el uso
total entre cero y uno. La regla de disco usa el máximo para detectar un
filesystem lleno aunque los demás tengan espacio disponible; el filtro excluye
los pseudo-montajes que no tienen un porcentaje de uso válido. En Kibana
9.5.5, esta regla agrupa por un solo campo (`host.name`).

La regla de scraping se activa si no llega ningún evento durante 24 horas. La
regla de Metricbeat avisa si dejan de llegar documentos durante 5 minutos.
Ambas ayudan a distinguir una aplicación sin actividad de un problema de
ingesta.

## Acción del conector

Las reglas usan el conector **EngineX - Alertas**, el grupo **Threshold met**
y la frecuencia **Only when alert status changes**. El documento que escriben
contiene el identificador, nombre, grupo y mensaje de la regla; Kibana añade
`@timestamp` automáticamente.

## Crear o editar manualmente

1. Abre Kibana y ve a **Stack Management → Alerts and Insights → Rules**.
2. Pulsa **Create rule**, selecciona **Index threshold** e introduce los
   valores de la tabla.
3. Usa `@timestamp` como campo de tiempo y un intervalo de comprobación de
   `1 minute`.
4. En **Actions**, selecciona **EngineX - Alertas**, **Threshold met** y
   **Only when alert status changes**. El documento JSON de la acción puede
   usar:

   ```json
   {
     "rule_id": "{{rule.id}}",
     "rule_name": "{{rule.name}}",
     "alert_group": "{{context.group}}",
     "message": "{{context.message}}"
   }
   ```

5. Guarda la regla y revisa su ejecución y estado en **Rules**. Los cambios de
   estado registrados por el conector aparecen en Discover con el data view
   **EngineX - Alertas**.

El script `scripts/plataforma/crear_alertas.sh` crea o actualiza de forma
idempotente estas reglas y el conector. Comprueba el estado HTTP y valida el
objeto devuelto antes de indicar que la operación se ha completado. Para
verificar la ejecución, entra en Rules y comprueba la última ejecución.

```bash
docker compose up -d --no-deps kibana
bash scripts/plataforma/crear_alertas.sh
```

La regla “menos de 3 nodos” no está incluida: Index threshold no cuenta
valores distintos de `elasticsearch.node.name`. Para esa condición se necesita
una consulta Elasticsearch/ES|QL con cardinalidad o una comprobación de
`_cluster/health`.

## Referencias

- [Reglas Index threshold de Kibana](https://www.elastic.co/docs/explore-analyze/alerting/alerts/rule-type-index-threshold)
- [Conector de índice de Kibana](https://www.elastic.co/docs/reference/kibana/connectors-kibana/index-action-type)
- [Requisitos de alertas y acciones de Kibana](https://www.elastic.co/docs/reference/kibana/configuration-reference/alerting-settings)
