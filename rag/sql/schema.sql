CREATE TABLE IF NOT EXISTS documentos (
    document_id TEXT PRIMARY KEY,
    titulo      TEXT NOT NULL,
    fuente      TEXT NOT NULL,
    marca       TEXT NOT NULL DEFAULT 'sin-marca',
    anio        INTEGER,
    creado_en   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS fragmentos (
    chunk_id    TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documentos(document_id) ON DELETE CASCADE,
    pagina      INTEGER,
    fila        INTEGER,
    contenido   TEXT NOT NULL,
    procesado_en TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS imagenes (
    chunk_id    TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documentos(document_id) ON DELETE CASCADE,
    pagina      INTEGER NOT NULL,
    image_id    TEXT NOT NULL,
    image_path  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_documentos_marca_anio ON documentos (marca, anio);
CREATE INDEX IF NOT EXISTS idx_fragmentos_document_id ON fragmentos (document_id);
CREATE INDEX IF NOT EXISTS idx_fragmentos_doc_pagina ON fragmentos (document_id, pagina);
CREATE INDEX IF NOT EXISTS idx_imagenes_doc_pagina ON imagenes (document_id, pagina);

-- Conserva el motivo del rechazo sin replicar el contenido original.
CREATE TABLE IF NOT EXISTS ingesta_rechazos (
    topic TEXT NOT NULL,
    particion INTEGER NOT NULL,
    kafka_offset BIGINT NOT NULL,
    motivo TEXT NOT NULL,
    huella TEXT NOT NULL,
    registrado_en TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (topic, particion, kafka_offset)
);
