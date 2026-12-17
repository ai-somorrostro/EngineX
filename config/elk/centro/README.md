# Configuración pública del centro

Los tres ficheros node-N.yml son el contenido de /etc/elasticsearch/elasticsearch.yml tras formar el clúster. Cada equipo conserva su propia clave privada, certificado y CA en /etc/elasticsearch/bda. El heap es de 1536m tanto para Xms como para Xmx. No se debe volver a configurar cluster.initial_master_nodes sobre estos datos.

Kibana utiliza /etc/kibana/kibana.yml con los valores públicos de este directorio y cuatro valores privados en el servidor (contraseña de kibana_system y claves persistentes de security, encryptedSavedObjects y reporting). Los ficheros de Metricbeat se instalan en /etc/metricbeat/metricbeat.yml. En los nodos se sustituye `${IP_NODO}` por la IP correspondiente. Cada equipo tiene su propia entrada ENGINEX_METRICBEAT en el almacén de claves de Metricbeat. La plantilla y el ciclo de vida de Metricbeat se cargaron una sola vez.

Logstash usa el mismo contenido de ../logstash/pipelines. Estos son los ajustes de las rutas en el paquete Ubuntu.

| Original de Docker | Servicio del centro |
| --- | --- |
| /usr/share/logstash/pipeline | /etc/logstash/enginex |
| /usr/share/logstash/config/certs/ca/ca.crt | /etc/logstash/ca.crt |
| /usr/share/logstash/data | /var/lib/logstash |
| /usr/share/logstash/catalogo | /var/lib/logstash/catalogo |
| /var/log/enginex/scraper | /var/lib/enginex-sync/entrada/scraper |

La entrada HTTP escucha en 127.0.0.1. El servicio carga las tres IP, la clave restringida y el destino Kafka desde /etc/logstash/enginex.env con permisos 600. El control de posición y la cola persistente se guardan bajo /var/lib/logstash.

Los servicios de usuario de g6-gpu están en ~/.config/systemd/user. Ejecuta `systemctl --user status enginex-logs.timer enginex-kafka.service` para comprobarlos. La sincronización tiene permiso de escritura por rsync en el directorio de entrada y no puede eliminar archivos. El túnel SSH solo publica Kafka en la interfaz local de la máquina de Logstash. Si el centro cambia la IP de salida de g6-gpu, revisa la restricción de origen de la cuenta enginexsync.

Para evitar exponer secretos, los archivos privados de /root/enginex y ~/bda-g6 quedan fuera de Git. La [guía del centro](../../../docs/plataforma/centro.md) detalla cómo comprobar los servicios y repetir la demostración.
