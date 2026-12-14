# Evidencias del paso 7 · clúster distribuido

| Fichero | Qué demuestra | Cómo se ha obtenido |
| --- | --- | --- |
| `certificados.txt` | La CA y los tres certificados se generan con las IPs en los SAN. | `generar_certificados.sh` con las IPs de ejemplo `10.0.0.11-13` y `openssl x509`. |
| `logstash-config.txt` | Los tres pipelines de Logstash compilan con los hosts de las VMs. | `logstash --config.test_and_exit` con `NODE1_IP..3`. |
| `conectividad.txt` | El script comprueba los seis puertos y devuelve 0. | Ejecución local contra `127.0.0.1:9200` y un listener temporal en `9300`. |
| `compose-config.txt` | El perfil `distribuido` define Kibana y Logstash y la sintaxis es válida. | `docker compose --profile distribuido config -q`. |

## Qué falta y por qué

Las VMs no existen en este entorno, así que **no se han fabricado** estas
evidencias:

- salida de `_cat/nodes` con los tres nodos y rol `dm`;
- `_cluster/health` en `green` con `number_of_nodes: 3`;
- captura de Kibana conectado al clúster distribuido;
- prueba de HA parando una VM real.

Cuando estén creadas, se guardan aquí como `nodos.txt`, `salud.txt`,
`kibana.png` y `ha-vm.txt`. El procedimiento está en
[../cluster.md](../cluster.md) y [../cluster-instalacion.md](../cluster-instalacion.md).

## Nota sobre los certificados

`certs-distribuido/` está ignorado por git. Los certificados de ejemplo de
`certificados.txt` se generaron con IPs de documentación (`10.0.0.11-13`) y no
se usan en ningún clúster real. La clave privada `ca.key` no se ha copiado a
las evidencias.
