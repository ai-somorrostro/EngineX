# Clúster distribuido de tres VMs

Esta es la arquitectura de la versión distribuida: tres máquinas virtuales con
un nodo de Elasticsearch cada una, y Kibana y Logstash en Docker en el portátil
de Erlaitz. Es la misma configuración de seguridad y de plantillas que el stack
local; solo cambian las direcciones y el arranque nativo de Elasticsearch.

## Topología

```mermaid
flowchart LR
    subgraph Portatil["Portátil de Erlaitz (Docker)"]
        K[Kibana :5601]
        L[Logstash :8080 / :9600]
        M[Metricbeat opcional]
    end

    subgraph LAN["Red local en modo puente"]
        N1["VM 1 · node-1\n${NODE1_IP}\n9200 / 9300"]
        N2["VM 2 · node-2\n${NODE2_IP}\n9200 / 9300"]
        N3["VM 3 · node-3\n${NODE3_IP}\n9200 / 9300"]
    end

    K --> N1
    K --> N2
    K --> N3
    L --> N1
    L --> N2
    L --> N3
    N1 <--> N2
    N2 <--> N3
    N1 <--> N3
```

Cada VM ejecuta Elasticsearch de forma nativa (tar.gz + systemd). Kibana y
Logstash siguen en contenedores porque solo necesitan hablar con las tres VMs
por HTTPS. Metricbeat se instala en cada VM y, si se quiere, también en el
portátil.

## Máquinas

| Máquina | Papel | RAM | vCPU | Disco | Puertos |
| --- | --- | ---: | ---: | ---: | --- |
| VM 1 (Antonio) | `node-1`, master y data | 4 GB | 2 | 30 GB | 9200/tcp, 9300/tcp |
| VM 2 (Erlaitz) | `node-2`, master y data | 4 GB | 2 | 30 GB | 9200/tcp, 9300/tcp |
| VM 3 (Oier) | `node-3`, master y data | 4 GB | 2 | 30 GB | 9200/tcp, 9300/tcp |
| Portátil de Erlaitz | Kibana, Logstash | — | — | — | 5601, 8080, 9600 |

El heap de cada nodo es de 2 GB (`-Xms2g -Xmx2g`). Los 4 GB de RAM dejan margen
para el sistema operativo y la caché de ficheros. Tres nodos `master,data` dan
quórum 2: se puede perder **un** nodo, no dos.

## Red

- Cada VM usa **red en puente** de VirtualBox, no NAT. Así obtiene una IP de la
  misma red que los portátiles y las tres se ven entre sí.
- Las IPs se reservan en el router o se fijan con netplan. Anótalas en `.env`:

  ```sh
  NODE1_IP=10.0.0.11
  NODE2_IP=10.0.0.12
  NODE3_IP=10.0.0.13
  ES_HOSTS=https://10.0.0.11:9200,https://10.0.0.12:9200,https://10.0.0.13:9200
  ```

- En cada VM, abre los puertos:

  ```sh
  sudo ufw allow 9200,9300/tcp
  sudo ufw allow from 10.0.0.0/24 to any port 22 proto tcp
  sudo ufw enable
  ```

- No expongas 9200/9300 a Internet. El clúster es para la red local del reto.

## Qué corre en cada sitio

| Componente | Dónde | Por qué |
| --- | --- | --- |
| Elasticsearch `node-1..3` | Una VM por portátil | Reparte datos y quórum entre máquinas físicas. |
| Kibana | Docker en el portátil de Erlaitz | Solo es la interfaz; habla con las tres VMs por HTTPS. |
| Logstash | Docker en el portátil de Erlaitz | Ingesta centralizada; escribe en el clúster remoto. |
| Metricbeat | Cada VM y, opcionalmente, el portátil | Mide CPU, memoria, disco y red de cada máquina. |
| Kafka, PostgreSQL, Prefect | Portátil que ejecute la aplicación | No forman parte del clúster de búsqueda. |

## Certificados

La CA y los certificados se generan **una vez** en el portátil, con las IPs
reales de las VMs en los SAN:

```sh
bash scripts/plataforma/cluster/generar_certificados.sh
```

Salida en `certs-distribuido/` (ignorado por git):

```
certs-distribuido/
├── ca/ca.crt
├── ca/ca.key
├── node-1/node-1.crt
├── node-1/node-1.key
├── node-2/...
└── node-3/...
```

Cada VM recibe su carpeta y la CA en `$ES_HOME/config/certs/`. Kibana y
Logstash montan `certs-distribuido/` como CA. El detalle está en
[cluster-instalacion.md](cluster-instalacion.md).

## Arranque y quórum

1. Se arranca el primer nodo con `cluster.initial_master_nodes` descomentado
   **solo la primera vez**.
2. Se arrancan los otros dos. Con 2 de 3 ya hay quórum y el clúster elige
   master.
3. Cuando `_cat/nodes` muestra los tres nodos, se comenta
   `cluster.initial_master_nodes` en los tres y se reinician de forma ordenada.

Si se apagan los tres y se arranca solo uno, no hay quórum y el clúster no
acepta escrituras hasta que arranque el segundo. Es el comportamiento esperado.

## Verificación

```sh
# Conectividad desde el portátil
bash scripts/plataforma/cluster/comprobar_conectividad.sh

# Salud y nodos
curl --cacert certs-distribuido/ca/ca.crt -u elastic \
  "https://$NODE1_IP:9200/_cluster/health?pretty"
curl --cacert certs-distribuido/ca/ca.crt -u elastic \
  "https://$NODE1_IP:9200/_cat/nodes?v&h=name,ip,node.role,master,heap.percent"
```

Debe aparecer `status: green`, `number_of_nodes: 3` y los roles `dm` en los
tres nodos.

## Diferencias con el stack local

| Aspecto | Docker local | Tres VMs |
| --- | --- | --- |
| Nombres | `first-node`, `second-node`, `third-node` | `node-1`, `node-2`, `node-3` |
| Direcciones | Nombres de servicio de Compose | IPs de la red en puente |
| Arranque | `docker compose up -d` | systemd en cada VM |
| Datos | Volúmenes `elasticsearch9_*` | Discos de cada VM |
| Certificados | `certs/` en el volumen | `certs-distribuido/` copiado a cada VM |
| Kibana/Logstash | Mismos servicios de Compose | Perfil `distribuido` |

Las plantillas, políticas ILM, roles, API keys y pipelines son los mismos; los
scripts de carga aceptan `ES_URL` y `ES_CA_CERT`, así que se ejecutan desde el
portátil apuntando a `https://$NODE1_IP:9200`.

## Evidencias

En `docs/plataforma/evidencias/46/` se guarda lo que se puede comprobar sin las
VMs (configuración válida, certificados con SAN y prueba del script de
conectividad). Las capturas de `_cat/nodes` con las tres VMs y la prueba de HA
distribuida se añaden cuando las máquinas estén creadas; no se han fabricado.
