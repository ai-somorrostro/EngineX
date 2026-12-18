# Monitorización de NVIDIA en g6-gpu

El servicio de usuario `enginex-gpu-metricas.timer` recoge una muestra real cada 20 segundos de las GPU visibles para `nvidia-smi`. Publica por HTTPS en `enginex-gpu-metricas-AAAA.MM.DD` mediante una API key que solo puede crear documentos en ese patrón. La plantilla usa mapping estricto, una réplica y la política ILM de 30 días.

La vista **EngineX - GPU** y el dashboard **[ENGINEX] Operación** muestran porcentaje de GPU, VRAM utilizada y total, temperatura, consumo y evolución temporal. En la máquina asignada al grupo se detectó una NVIDIA RTX A6000 de 49.140 MiB de VRAM.

Comandos de comprobación en g6-gpu:

```bash
systemctl --user is-active enginex-gpu-metricas.timer
journalctl --user -u enginex-gpu-metricas.service -n 10 --no-pager
nvidia-smi
```

En Kibana Dev Tools:

```json
GET enginex-gpu-metricas-*/_search
{
  "size": 1,
  "sort": [{"@timestamp": "desc"}]
}
```

Para reproducir el despliegue, carga la política y la plantilla desde el directorio de Elasticsearch con una cuenta autorizada. Crea una API key usando el descriptor de `config/elk/elasticsearch/seguridad/roles/gpu-metricas.json`. En g6-gpu guarda las variables `GPU_METRICAS_API_KEY` (codificada), `GPU_METRICAS_ES_URLS` (URLs HTTPS separadas por comas) y `GPU_METRICAS_CA` (ruta de la CA pública) en `~/bda-g6/gpu-metricas.env` con permisos 600. Instala las unidades de `config/elk/centro/` en `~/.config/systemd/user/`, ejecuta `systemctl --user daemon-reload` y `systemctl --user enable --now enginex-gpu-metricas.timer`. Crea la vista y el dashboard con los scripts de plataforma. No commitees la clave.
