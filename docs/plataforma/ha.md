# Procedimiento de la prueba de alta disponibilidad

El objetivo es demostrar que el clúster sigue respondiendo si se cae un nodo y
que se recupera al volver a arrancarlo. Con tres nodos `master,data` el
quórum es 2: se puede perder **un** nodo, no dos.

## Material

- `scripts/plataforma/ha/estado.sh`: captura hora, salud, nodos, shards,
  conteos, una búsqueda real en manuales y otra en el catálogo, y el estado de
  Kibana. Guarda todo en `docs/plataforma/evidencias/49/`.
- Un navegador con Kibana y una pregunta preparada para el chatbot.

## Estado inicial

```sh
bash scripts/plataforma/ha/estado.sh docs/plataforma/evidencias/49/estado-inicial.txt
```

Debe mostrar `status: green`, `number_of_nodes: 3` y los conteos de referencia.
En el stack local del 14/12/2026: 261.630 manuales, 2.958 evaluaciones, 311
vehículos, 3 preguntas de historial, 7 conversaciones y 1 documento.

## Caída de un nodo

Repite este bloque para cada nodo, uno cada vez y esperando al verde entre
medias. En Docker local:

```sh
# first-node
docker stop -t 10 enginex-first-node-1
# second-node
docker stop -t 10 enginex-second-node-1
# third-node
docker stop -t 10 enginex-third-node-1
```

Inmediatamente después:

```sh
# El puerto 9200 pertenece a first-node. Si se para first-node, usa 9201 o 9202.
ES_URL=http://127.0.0.1:9201 \
  bash scripts/plataforma/ha/estado.sh docs/plataforma/evidencias/49/estado-sin-first-node.txt
```

Comprueba en la captura:

- `number_of_nodes: 2`, con estado amarillo durante la recuperación de réplicas o verde si ya se reasignaron;
- los conteos no cambian;
- las dos búsquedas devuelven resultados;
- Kibana sigue en `available`;
- el chatbot responde a una pregunta normal.

Vuelve a arrancar el nodo y espera:

```sh
docker start enginex-first-node-1
until curl -s http://127.0.0.1:9200/_cluster/health | grep -q '"status":"green"'; do
  sleep 5
done
```

En las VMs usa `sudo systemctl stop elasticsearch` en el nodo elegido y
`sudo systemctl start elasticsearch` para recuperarlo. Ejecuta `estado.sh` contra
un nodo superviviente con `ES_URL=https://IP_SUPERVIVIENTE:9200`,
`ES_CA_CERT=certs-distribuido/ca/ca.crt` y la clave `DEV_API_KEY` en el entorno.
Guarda una captura inicial, una por cada nodo parado y una de la recuperación
después de cada parada. Compara los conteos de todos los índices incluidos y
ejecuta la misma búsqueda desde Kibana, con los tres hosts configurados.

## Apagado total y arranque en orden

1. Para los tres nodos.
2. Arranca primero cualquiera de ellos: no habrá quórum y el clúster quedará
   sin maestro elegido.
3. Arranca el segundo: con 2 de 3 ya hay quórum y el clúster pasa a `yellow`.
4. Arranca el tercero: vuelve a `green`.

Esto demuestra que no hay un nodo imprescindible para arrancar, aunque el
primer arranque necesita `cluster.initial_master_nodes` (solo la primera vez;
después se quita).

## Limitaciones que hay que decir en el informe

- Si se caen **dos** nodos, no hay quórum y el clúster deja de aceptar
  escrituras.
- Si se cae la máquina de Kibana, Kibana deja de estar disponible aunque el
  clúster siga vivo.
- Si se cae la máquina de Logstash, se pierde la ingesta hasta que vuelva; los
  datos ya indexados no se pierden.
- En Docker local los tres nodos comparten el mismo disco y el mismo kernel: no
  demuestra la tolerancia a fallos de una máquina física. La prueba definitiva
  es la de las tres VMs del paso 7.
