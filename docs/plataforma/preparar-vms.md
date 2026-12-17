# Preparar las tres VMs de EngineX

El reto pide tres máquinas virtuales con un nodo de Elasticsearch en cada una. Los tres nodos guardarán datos y podrán ser elegidos máster. Kibana y Logstash pueden seguir en un equipo aparte si ese equipo alcanza las tres IPs.

## Crear las máquinas

Para guardarlas en un disco externo, selecciona su carpeta como **Carpeta de la
máquina** al crear cada VM en VirtualBox. Verifica que los tres archivos VDI
están en esa unidad y usa discos virtuales dinámicos. Conserva espacio libre
para las réplicas y apaga las VMs antes de desconectar la unidad.

Si toda la demo se ejecuta en el portátil, puedes usar dos adaptadores por VM:
NAT para instalar paquetes y Solo-anfitrión para que Windows y las tres Ubuntu
se comuniquen por una subred privada. Para usar Kibana, Logstash o la API del
servidor del centro, utiliza puente y verifica desde ese servidor que llega a
las tres IPs antes de generar la CA. Ejecuta Elasticsearch y Metricbeat con
systemd dentro de cada Ubuntu. Puedes iniciar la API y web en Docker con
`docker compose -f docker-compose.yml -f docker-compose.vms.yml up -d api web`
una vez configurado el acceso HTTPS al clúster nativo.

1. En un equipo Windows abre **Administrador de tareas → Rendimiento → CPU** y comprueba que **Virtualización** indica **Habilitada**. Si vais a usar un solo equipo, calculad 12 GB de RAM para las tres VMs, más lo que use el equipo anfitrión. Si no sobra memoria, repartid una VM por portátil.
2. Descarga [VirtualBox](https://www.virtualbox.org/wiki/Downloads) y la ISO de [Ubuntu Server 24.04 LTS para AMD64](https://ubuntu.com/download/server). En VirtualBox selecciona **Nueva**. Usa el nombre `node-1`, selecciona la ISO y marca **Omitir instalación desatendida** si aparece. Asigna **2 vCPU, 4 GB de RAM y un disco dinámico de 30 GB**. Amplía el disco si vais a importar más datos.
3. Con la VM apagada, ve a **Configuración → Red → Adaptador 1**. Elige **Adaptador puente**, selecciona el adaptador Ethernet o Wi-Fi que usas y deja marcado **Cable conectado**. Las tres VM deben compartir una red que permita comunicación entre equipos. Si el Wi-Fi del centro aísla los clientes, pide una red de laboratorio o usad Ethernet. Si las tres están en un mismo PC y el servidor de EngineX no puede llegar por puente, avísame para decidir desde qué equipo ejecutar el despliegue. Una red solo-anfitrión por sí sola no da acceso desde el servidor remoto.
4. Arranca la VM. En el instalador acepta DHCP, selecciona **Usar un disco entero** dentro de la VM, pon `node-1` en **nombre del servidor**, crea un usuario administrador propio y marca **Install OpenSSH server**. Reinicia y quita la ISO si el instalador lo pide. Repite con `node-2` y `node-3`.
5. En la consola de cada VM, entra con el usuario creado y ejecuta:

   ```bash
   hostname
   hostname -I
   whoami
   systemctl is-active ssh
   sudo -v
   ```

   Anota su IPv4 y su usuario. `ssh` debe indicar `active`. Si puedes reservar las IPs en DHCP, hazlo antes de generar los certificados TLS: los certificados usarán esas IPs.

## Comprobar el acceso y pasarme los datos

1. Desde PowerShell en el equipo que puede alcanzar las VMs, comprueba cada una sustituyendo `IP` y `USUARIO`. Antes de aceptar la primera conexión, puedes comparar la huella que muestra SSH con la de la consola de esa VM mediante `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.

   ```powershell
   Test-NetConnection IP -Port 22
   ssh USUARIO@IP "hostname"
   ```

2. Desde la consola de `node-1`, comprueba también que puedes alcanzar por SSH `node-2` y `node-3` con el mismo comando. Solo hace falta que responda el servicio SSH en este punto. Los puertos 9200 y 9300 se usan después de instalar Elasticsearch.
3. Envíame estos datos y dime si las pruebas desde Windows respondieron. Indica si las VMs están en un PC, en varios portátiles o en infraestructura del centro. Si ya hay una clave pública SSH autorizada, indícame desde qué equipo se puede usar. No compartas contraseñas ni claves privadas en el chat.

   ```text
   node-1  IP=...  usuario=...  puerto=22  cuenta con sudo=sí/no
   node-2  IP=...  usuario=...  puerto=22  cuenta con sudo=sí/no
   node-3  IP=...  usuario=...  puerto=22  cuenta con sudo=sí/no
   VMs alojadas en: ...
   Desde Windows: ssh a las tres funciona / falla en ...
   Equipo que ejecutará Kibana y Logstash: ...
   ```

## Dar acceso por clave pública (opcional)

Si quieres que el despliegue pueda usar SSH sin compartir la contraseña de las VMs:

1. En el Windows desde el que ya funciona SSH a las VMs, abre PowerShell y comprueba si existe una clave pública con `Test-Path "$env:USERPROFILE\.ssh\id_ed25519.pub"`. Si devuelve `False`, crea una con `ssh-keygen -t ed25519` y acepta la ruta que propone.
2. En la consola Ubuntu de cada VM, entra con el usuario indicado y ejecuta `mkdir -p ~/.ssh && chmod 700 ~/.ssh && nano ~/.ssh/authorized_keys`. En Windows abre la clave pública con `Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub"` y copia esa línea al final de `authorized_keys`. Guarda con **Ctrl+O**, **Enter** y **Ctrl+X**. Después ejecuta `chmod 600 ~/.ssh/authorized_keys`.
3. Confirma desde Windows con `ssh -o BatchMode=yes USUARIO@IP "hostname"`. Si funciona, añade «SSH por clave disponible desde Windows» al mensaje con las tres IPs. Si pide desbloquear una clave con frase de paso, desbloquéala tú en tu cliente SSH. La clave privada es el archivo sin `.pub` y debe quedarse en el equipo que la creó.


## Después del acceso

La instalación se hace con [la guía de Elasticsearch](cluster-instalacion.md) y [la configuración de Metricbeat](metricbeat.md). Primero se formará el clúster con los tres nodos y TLS. Luego se cargarán las plantillas, los datos necesarios y las claves de cada servicio. Metricbeat debe mostrar muestras recientes de CPU, memoria, disco y red de los tres hosts.

Para la defensa, conservar los conteos de los índices y una consulta visible en Kibana antes de la parada. Detener Elasticsearch en un nodo, repetir los conteos y la consulta desde los supervivientes, volver a arrancarlo y esperar a recuperar los tres nodos y el estado verde antes de probar el siguiente. Guardar los tres ciclos y la captura o vídeo del panel. Para demostrar recuperación tras una parada total, arrancar primero cualquier nodo y después un segundo para recuperar el quórum del clúster ya formado. No volver a configurar `cluster.initial_master_nodes` en esa recuperación.


## Preparar las capturas y repetir la prueba en clase

Con el despliegue actual se puede preparar la parte de Logstash y Kibana mientras se crean las VMs:

1. Abre PowerShell y mantén abierto un túnel hasta Kibana:

   ```powershell
   ssh -N -L 15601:127.0.0.1:5601 -p 2206 g6@192.168.136.214
   ```

   Abre `http://127.0.0.1:15601` en el navegador. Luego entra en **Dashboards** y busca **[ENGINEX] Datos**, **[ENGINEX] Operación** y **[ENGINEX] Chatbot**. Selecciona un intervalo con datos, por ejemplo las últimas 24 horas. En el entorno de VMs, la captura de Operación debe mostrar muestras de los tres nombres de host.

2. Para la demo de ingesta, abre otra terminal, conéctate al equipo que ejecuta Logstash y entra en el repositorio. Estos comandos corresponden al despliegue actual:

   ```bash
   cd /home/g6/EngineX
   tag="clase-$(date -u +%Y%m%d%H%M%S)"
   printf '%s INFO scrapermazda anio=2025 filas=1 errores=0 duracion=0.1s mensaje="%s"\n' \
     "$(date -u +%FT%TZ)" "$tag" >> "data/logs/scraper/$tag.log"
   printf '%s\n' "$tag"
   ```

3. En **Kibana → Discover**, selecciona **EngineX - Logs de scraping**, pon **Últimos 15 minutos** y filtra por `mensaje : "clase-…"` con el valor que imprimió la terminal. Añade las columnas `@timestamp`, `scraper`, `anio` y `mensaje`. Cuando veas el único resultado, haz la primera captura.
4. En la terminal SSH, ejecuta `docker compose restart logstash`. Espera a que vuelva a responder `curl -fsS http://127.0.0.1:9600/_node/pipelines`. Vuelve a Discover, refresca la misma búsqueda y captura que sigue habiendo un resultado.
5. Para mostrar actividad real, elimina el filtro anterior y usa `scraper : "mazda" and modelo : *`. Amplía el intervalo a la fecha de ejecución del scraper si es necesario. Añade `http_status`, `duration_ms`, `pdf` e `img`. Haz una captura que incluya el filtro y la fecha. Los logs de la prueba de clase y los del scraper real son evidencias distintas.
6. Guarda las capturas como `01-ingesta-antes.png`, `02-ingesta-despues.png`, `03-scraper-real.png` y una por dashboard. Para la caída de nodos, guarda además una captura de Kibana mientras cada nodo está parado y otra del estado recuperado del clúster. Puedes adjuntarlas aquí o indicar la carpeta donde las hayas dejado.

