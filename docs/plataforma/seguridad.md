# Seguridad y TLS

El clúster arranca con seguridad y TLS activados en `docker-compose.yml`.
La configuración se apoya en tres piezas:

1. **`create-certs`**: genera la CA y un certificado por nodo con
   `elasticsearch-certutil` (PEM). Se ejecuta una vez y deja los ficheros en el
   volumen `certs`, que comparten los nodos, Kibana y Logstash.
2. **`setup`**: espera a que el clúster esté sano y asigna la contraseña de
   `kibana_system` usando la de `elastic`.
3. **Nodos, Kibana y Logstash**: montan el volumen `certs` y usan TLS en HTTP y
   en el transporte.

## Variables necesarias

En `.env` (nunca en git):

```sh
ELASTIC_PASSWORD=<contraseña de elastic>
KIBANA_PASSWORD=<contraseña de kibana_system>
XPACK_ENCRYPTEDSAVEDOBJECTS_ENCRYPTIONKEY=$(openssl rand -hex 32)
XPACK_REPORTING_ENCRYPTIONKEY=$(openssl rand -hex 32)
XPACK_SECURITY_ENCRYPTIONKEY=$(openssl rand -hex 32)
```

Las tres claves de cifrado son obligatorias para que Kibana pueda guardar
objetos y ejecutar alertas con seguridad activada.

## Activación

```sh
cd /home/g6/EngineX-plataforma
docker compose down          # sin -v: conserva los volúmenes de datos
docker compose up -d create-certs
docker compose up -d first-node second-node third-node
docker compose up -d setup
docker compose up -d kibana logstash
```

Comprobación:

```sh
curl --cacert certs/ca.crt -u elastic https://127.0.0.1:9200/_cluster/health?pretty
curl --cacert certs/ca.crt -u elastic https://127.0.0.1:9200/_cat/nodes?v
```

La CA se copia al host con:

```sh
bash scripts/plataforma/copiar_ca.sh
```

Ese `certs/ca.crt` es el que necesita la API (`ELASTIC_CA_CERT`) y cualquier
script que hable con el clúster por HTTPS.

## Vuelta atrás

Si algo falla, se puede volver a seguridad desactivada:

```sh
docker compose down
# restaurar docker-compose.yml y config/elk/kibana/kibana.yml de develop
docker compose up -d
```

Los datos de los volúmenes no se pierden. Los índices creados con seguridad
activada siguen siendo legibles sin ella.

## Roles y API keys

Los roles de servicio están en `config/elk/elasticsearch/seguridad/roles/` y las
claves se generan con:

```sh
bash scripts/plataforma/crear_api_keys.sh
```

La clave del asistente se guarda codificada en `ELASTIC_API_KEY`; Logstash y
Metricbeat reciben `id:api_key`. El detalle de permisos, creación, rotación y
revocación está en `docs/plataforma/api-keys.md`; el listado sin secretos, en
`docs/plataforma/api-keys.json`.

La prueba de que cada clave solo puede lo que necesita es:

```sh
bash scripts/plataforma/probar_api_keys.sh
```

## Aviso para el equipo

Con seguridad activada, `ELASTIC_URL` debe pasar a `https://127.0.0.1:9200` y
el cliente tiene que verificar `certs/ca.crt`. La API debe usar
`ELASTIC_API_KEY` en lugar de usuario y contraseña.
