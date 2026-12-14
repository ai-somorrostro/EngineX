# Evidencias del paso 3 · API keys

`docs/plataforma/evidencias/42/permisos.txt` debe contener la salida real de:

```sh
bash scripts/plataforma/probar_api_keys.sh | tee docs/plataforma/evidencias/42/permisos.txt
```

La prueba necesita el clúster con seguridad y TLS activados y las claves de
`.env.api-keys`. Mientras la seguridad siga desactivada en el entorno local, el
script se detiene con un mensaje claro y **no** genera un fichero de resultados:
no se inventan evidencias.

Comprobaciones incluidas:

| Clave | Debe poder | No debe poder |
| --- | --- | --- |
| `DEV_API_KEY` | leer cualquier `enginex-*` | escribir o borrar |
| `ELASTIC_API_KEY` | leer manuales y catálogo; leer y escribir historial | leer evaluación; borrar |
| `LOGSTASH_API_KEY` | escribir catálogo, documentos y logs | leer manuales |
| `INDEXADOR_API_KEY` | escribir manuales y evaluación | leer historial |
| `METRICBEAT_API_KEY` | escribir `metricbeat-*` | leer manuales |

Al terminar, el script borra los documentos e índices de prueba con la cuenta
`elastic`.
