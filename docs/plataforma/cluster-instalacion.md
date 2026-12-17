# Instalar un nodo de Elasticsearch en una VM

Repite esta guía en las tres VMs. Solo cambian el nombre del nodo, la IP de la
VM y la carpeta de certificados. La numeración (`node-1`, `node-2`, `node-3`)
tiene que coincidir con `config/elk/elasticsearch/distribuido/node-N.yml`.

## 1. Crear la VM

Consulta [Preparar las tres VMs](preparar-vms.md) para crear las máquinas y comprobar SSH.

En VirtualBox, para cada portátil:

| Ajuste | Valor |
| --- | --- |
| Sistema | Ubuntu Server 24.04 LTS |
| RAM | 4096 MB |
| CPU | 2 |
| Disco | 30 GB |
| Red | **Adaptador puente** (no NAT) |

Instala OpenSSH Server. Cuando termine, averigua la IP y fija el hostname:

```sh
ip -4 a
sudo hostnamectl set-hostname node-1
```

Anota las tres IPs en el `.env` del portátil que ejecuta Kibana y Logstash:

```sh
NODE1_IP=10.0.0.11
NODE2_IP=10.0.0.12
NODE3_IP=10.0.0.13
ES_HOSTS='["https://10.0.0.11:9200","https://10.0.0.12:9200","https://10.0.0.13:9200"]'
```

## 2. Preparar el sistema

En cada VM:

```sh
sudo apt update && sudo apt upgrade -y
sudo apt install -y curl unzip openjdk-21-jre-headless

# Elasticsearch necesita este límite, no el de por defecto.
echo 'vm.max_map_count=1048576' | sudo tee /etc/sysctl.d/99-elastic.conf
sudo sysctl --system

# Usuario sin login y carpetas de datos y logs.
sudo useradd --system --no-create-home --shell /usr/sbin/nologin elasticsearch
sudo mkdir -p /usr/share/elasticsearch /var/lib/elasticsearch /var/log/elasticsearch
sudo chown -R elasticsearch:elasticsearch /usr/share/elasticsearch /var/lib/elasticsearch /var/log/elasticsearch
```

Abre los puertos solo en la red local:

```sh
sudo ufw allow 22/tcp
sudo ufw allow 9200,9300/tcp
sudo ufw enable
```

## 3. Instalar Elasticsearch 9.5.5

En cada VM, descarga el tar.gz oficial y descomprímelo:

```sh
curl -O https://artifacts.elastic.co/downloads/elasticsearch/elasticsearch-9.5.5-linux-x86_64.tar.gz
tar xzf elasticsearch-9.5.5-linux-x86_64.tar.gz
sudo cp -r elasticsearch-9.5.5/. /usr/share/elasticsearch/
sudo chown -R elasticsearch:elasticsearch /usr/share/elasticsearch
```

Comprueba la versión:

```sh
/usr/share/elasticsearch/bin/elasticsearch --version
```

## 4. Copiar configuración, heap y certificados

Desde el portátil, para `node-1` (repite cambiando `1` por `2` y `3`):

```sh
scp config/elk/elasticsearch/distribuido/node-1.yml \
  usuario@$NODE1_IP:/tmp/elasticsearch.yml

scp config/elk/elasticsearch/distribuido/heap.options \
  usuario@$NODE1_IP:/tmp/heap.options

ssh "usuario@$NODE1_IP" 'umask 077; mkdir -p ~/enginex-certs/ca ~/enginex-certs/node-1'
scp certs-distribuido/ca/ca.crt "usuario@$NODE1_IP:~/enginex-certs/ca/"
scp certs-distribuido/node-1/node-1.{crt,key} "usuario@$NODE1_IP:~/enginex-certs/node-1/"
```

En la VM:

```sh
sudo cp /tmp/elasticsearch.yml /usr/share/elasticsearch/config/elasticsearch.yml
sudo mkdir -p /usr/share/elasticsearch/config/jvm.options.d
sudo cp /tmp/heap.options /usr/share/elasticsearch/config/jvm.options.d/heap.options
sudo mkdir -p /usr/share/elasticsearch/config/certs
sudo cp -r ~/enginex-certs/. /usr/share/elasticsearch/config/certs/
sudo chmod 0600 /usr/share/elasticsearch/config/certs/node-1/node-1.key
sudo chown -R elasticsearch:elasticsearch /usr/share/elasticsearch/config
```

La estructura final de `config/certs/` debe ser:

```
/usr/share/elasticsearch/config/certs/
├── ca/ca.crt
└── node-1/node-1.crt
    node-1/node-1.key
```

No copies `ca.key` a las VMs. Solo la CA pública y el certificado y la clave del
nodo.

## 5. Configurar la contraseña de `elastic`

Solo en el primer nodo (el clúster comparte usuarios):

```sh
sudo -u elasticsearch /usr/share/elasticsearch/bin/elasticsearch-keystore create
sudo -u elasticsearch /usr/share/elasticsearch/bin/elasticsearch-keystore add bootstrap.password
```

Cuando lo pida, escribe la misma contraseña que tengas en `ELASTIC_PASSWORD` en
`.env`. No la pases por parámetro ni la dejes en el historial.

## 6. Crear el servicio de systemd

En cada VM, crea `/etc/systemd/system/elasticsearch.service`. Cambia las tres
IPs por las reales (las tres van en **cada** VM porque `elasticsearch.yml` las
usa para `discovery.seed_hosts`):

```ini
[Unit]
Description=Elasticsearch 9.5.5
After=network.target

[Service]
Type=simple
User=elasticsearch
Group=elasticsearch
Environment=NODE1_IP=10.0.0.11
Environment=NODE2_IP=10.0.0.12
Environment=NODE3_IP=10.0.0.13
Environment=ES_JAVA_HOME=/usr/share/elasticsearch/jdk
ExecStart=/usr/share/elasticsearch/bin/elasticsearch
Restart=on-failure
LimitNOFILE=65535
LimitNPROC=4096
LimitMEMLOCK=infinity
TimeoutStartSec=180

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable elasticsearch
```

## 7. Primer arranque

Antes del primer arranque, descomenta `cluster.initial_master_nodes` en los
**tres** `elasticsearch.yml`:

```yaml
cluster.initial_master_nodes: ["node-1", "node-2", "node-3"]
```

Arranca los tres y espera a que se elija un nodo maestro:

```sh
sudo systemctl start elasticsearch
sudo journalctl -u elasticsearch -f
```

En otra terminal:

```sh
curl --cacert certs-distribuido/ca/ca.crt -u elastic \
  "https://$NODE1_IP:9200/_cluster/health?pretty"
curl --cacert certs-distribuido/ca/ca.crt -u elastic \
  "https://$NODE1_IP:9200/_cat/nodes?v&h=name,ip,node.role,master,heap.percent"
```

Cuando aparezcan los tres nodos con rol `dm`, vuelve a comentar
`cluster.initial_master_nodes` en los tres y reinicia de uno en uno:

```sh
sudo systemctl restart elasticsearch
```

Espera a `green` entre reinicios. Si se deja la línea puesta, un nodo con datos
antiguos puede intentar crear un clúster nuevo.

## 8. Kibana y Logstash en el portátil

Antes del arranque, configura la contraseña de `kibana_system` en el clúster con la API de usuarios de Elasticsearch. Usa el mismo valor en `KIBANA_PASSWORD`. Genera y configura `LOGSTASH_API_KEY` como indica el siguiente apartado.

En el portátil de Erlaitz, con el `.env` rellenado:

```sh
bash scripts/plataforma/cluster/comprobar_conectividad.sh
docker compose -f docker-compose.plataforma.yml --profile distribuido up -d kibana-distribuido logstash-distribuido
docker compose -f docker-compose.plataforma.yml --profile distribuido ps
```

Kibana queda en `http://127.0.0.1:5601` y Logstash en `8080`/`9600`. No
arranques a la vez los servicios locales `kibana`/`logstash`: comparten puertos.

## 9. Cargar plantillas, ILM y API keys

Desde el portátil, contra el clúster distribuido:

```sh
export ES_URL="https://$NODE1_IP:9200"
export ES_CA_CERT="$PWD/certs-distribuido/ca/ca.crt"

bash scripts/plataforma/cargar_plantillas.sh
bash scripts/plataforma/cargar_ilm.sh
bash scripts/plataforma/crear_api_keys.sh
```

Después, copia las claves de cada servicio a su configuración y arranca Logstash distribuido. El detalle
está en [api-keys.md](api-keys.md).

## 10. Metricbeat y verificación

Sigue [la instalación de Metricbeat por VM](metricbeat.md#instalación-en-una-vm). Comprueba que Kibana muestra los tres hosts antes de ejecutar el [procedimiento de alta disponibilidad](ha.md).

## 11. Problemas habituales

| Síntoma | Causa probable | Solución |
| --- | --- | --- |
| `master_not_discovered_exception` | Solo hay un nodo arrancado o las IPs no se ven | Arranca el segundo nodo; revisa `discovery.seed_hosts` y el firewall. |
| `Connection refused` en 9300 | Elasticsearch no está arrancado o UFW lo bloquea | `systemctl status elasticsearch`, `sudo ufw status`. |
| `unable to authenticate` en Kibana | Contraseña de `kibana_system` distinta | Ejecuta `setup` o cambia la contraseña con `_security/user/kibana_system/_password`. |
| El nodo no arranca por `${NODE1_IP}` | Falta la variable en systemd | Añade `Environment=NODE1_IP=...` y `daemon-reload`. |
| `max virtual memory areas ... too low` | Falta `vm.max_map_count` | Aplica `/etc/sysctl.d/99-elastic.conf`. |
| El certificado no valida | La IP no está en el SAN | Regenera con `generar_certificados.sh` usando la IP real. |

## Evidencias

Guarda en `docs/plataforma/evidencias/46/` la salida de `_cat/nodes` con los
tres nodos, `_cluster/health` y una captura de Kibana conectado al clúster
distribuido. Esas capturas necesitan las VMs y no se han fabricado.
