#!/usr/bin/env bash
set -euo pipefail

raiz="$(cd -- "$(dirname -- "$0")" && pwd)"
datos="$raiz/.postgres-local"
bin="${ENGINEX_POSTGRES_BIN:-}"

if [[ -z "$bin" && -x "$raiz/.postgresql/bin/postgres" ]]; then
    bin="$raiz/.postgresql/bin"
    export LD_LIBRARY_PATH="$raiz/.postgresql/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
elif [[ -z "$bin" ]]; then
    bin="$(pg_config --bindir 2>/dev/null || true)"
fi

if [[ ! -x "$bin/initdb" || ! -x "$bin/psql" ]]; then
    printf 'Instala PostgreSQL o indica su carpeta de ejecutables con ENGINEX_POSTGRES_BIN.\n' >&2
    exit 1
fi

if [[ "${1:-}" == stop ]]; then
    "$bin/pg_ctl" -D "$datos" -w stop
    exit
fi

puerto="${ENGINEX_DB_PORT:-55432}"
if [[ ! "$puerto" =~ ^[0-9]{1,5}$ ]]; then
    printf 'ENGINEX_DB_PORT debe ser un número de puerto.\n' >&2
    exit 1
fi

export PGPASSWORD="${ENGINEX_DB_PASSWORD:-enginex-local}"
if [[ ! -f "$datos/PG_VERSION" ]]; then
    clave_temporal="$(mktemp)"
    trap 'rm -f -- "$clave_temporal"' EXIT
    printf '%s\n' "$PGPASSWORD" > "$clave_temporal"
    "$bin/initdb" -D "$datos" -U enginex -E UTF8 --auth=scram-sha-256 --pwfile="$clave_temporal"
fi

if ! "$bin/pg_ctl" -D "$datos" status >/dev/null; then
    opciones="-h 127.0.0.1 -p $puerto -c unix_socket_directories="
    "$bin/pg_ctl" -D "$datos" -l "$datos/servidor.log" -o "$opciones" -w start
fi

conexion=(-h 127.0.0.1 -p "$puerto" -U enginex -w)
existe="$("$bin/psql" "${conexion[@]}" -X -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'enginex_web'")"
if [[ "$existe" != 1 ]]; then
    "$bin/createdb" "${conexion[@]}" enginex_web
fi
