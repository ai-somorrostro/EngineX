# Informe de redundancia

## Alcance

La prueba se ha ejecutado el 14/12/2026 sobre el clúster Docker local de tres
nodos (`first-node`, `second-node`, `third-node`), con seguridad desactivada y
los volúmenes de datos reales. No sustituye a la prueba con las tres VMs del
paso 7, que sigue pendiente de la decisión del profesor, pero demuestra el
comportamiento del clúster y deja el procedimiento listo.

## Estado inicial

- `status: green`, 3 nodos, 130 shards activos, 0 shards sin asignar.
- Conteos: 261.630 manuales, 2.958 evaluaciones, 311 vehículos, 3 preguntas de
  historial, 7 conversaciones, 1 documento.
- Búsqueda en manuales (`brake`) y en catálogo: correctas.
- Kibana: `available`.

Evidencia: `docs/plataforma/evidencias/49/estado-inicial.txt`.

## Caída de cada nodo

| Nodo parado | Salud | Nodos | Búsquedas | Kibana | Vuelta a verde |
| --- | --- | --- | --- | --- | --- |
| `first-node` | `yellow` | 2 | correctas | `available` | ~30 s |
| `second-node` | `yellow` | 2 | correctas | `available` | ~30 s |
| `third-node` | `yellow` | 2 | correctas | `available` | ~30 s |

Evidencias:

- `estado-sin-first-node.txt`
- `estado-sin-second-node.txt`
- `estado-sin-third-node.txt`

En los tres casos el clúster pasó a `yellow` (réplicas sin asignar), no a
`red`; los conteos y las búsquedas no cambiaron; Kibana siguió disponible; y al
arrancar el nodo volvió a `green` en menos de 30 segundos. El puerto 9200
pertenece a `first-node`, así que durante su caída la captura se hizo contra
9201.

## Qué no cubre

- **Dos nodos caídos**: sin quórum (2 de 3) el clúster no elige maestro y no
  acepta escrituras. No se ha probado a propósito porque dejaría el stack
  inservible.
- **Fallo de la máquina de Kibana o de Logstash**: Kibana o la ingesta caen con
  ella. Los datos ya indexados siguen en Elasticsearch.
- **Fallo de disco o de red reales**: el stack local comparte disco y kernel.
- **Alertas**: no se pudieron crear porque Kibana no tiene clave de cifrado
  permanente mientras la seguridad esté desactivada (ver
  `evidencias/48/alertas-bloqueo.txt`).

## Conclusión

Con un nodo menos, el clúster mantiene lecturas y escrituras y se recupera solo.
La redundancia real de máquinas queda pendiente de repetir este mismo
procedimiento en las tres VMs.
