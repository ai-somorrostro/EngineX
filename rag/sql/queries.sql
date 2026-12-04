-- 1. Cuántos documentos, fragmentos e imágenes hay por marca y año.
SELECT
    d.marca,
    d.anio,
    COUNT(DISTINCT d.document_id) AS documentos,
    COUNT(DISTINCT f.chunk_id)    AS fragmentos,
    COUNT(DISTINCT i.chunk_id)    AS imagenes
FROM documentos d
LEFT JOIN fragmentos f ON f.document_id = d.document_id
LEFT JOIN imagenes   i ON i.document_id = d.document_id
GROUP BY d.marca, d.anio
ORDER BY d.marca, d.anio DESC;

-- 2. Buscar fragmentos de un coche concreto por palabra clave.
SELECT d.marca, d.anio, f.pagina, LEFT(f.contenido, 200) AS texto
FROM fragmentos f
JOIN documentos d ON d.document_id = f.document_id
WHERE d.marca = 'mazda'
  AND d.anio = 2022
  AND f.contenido ILIKE '%jack%'
ORDER BY f.pagina
LIMIT 10;

-- 3. Ver el texto y las imágenes de una página concreta.
SELECT f.pagina, f.contenido, i.image_path
FROM fragmentos f
LEFT JOIN imagenes i ON i.document_id = f.document_id AND i.pagina = f.pagina
WHERE f.document_id = 'docs/mazda/2022_cx-3_manual_en_optimized.pdf'
  AND f.pagina = 444;
