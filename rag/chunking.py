import re


_FIN_ORACION = re.compile(r"[.!?](?:\s|$)")


def _buscar_fin_chunk(text: str, start: int, size: int, overlap: int) -> int:
    """Elige el fin del fragmento priorizando fin de párrafo y luego fin de frase."""
    target = min(start + size, len(text))
    if target == len(text):
        return target

    earliest = start + max(size // 2, overlap + 1)
    max_ext = min(len(text), start + size + max(size // 3, 200))

    # 1. Si el párrafo termina poco después de target, lo completamos.
    par_despues = text.find("\n\n", target, max_ext)
    if par_despues != -1:
        return par_despues + 2

    # 2. Si hay un fin de párrafo dentro de la ventana anterior, cortamos ahí.
    par_antes = text.rfind("\n\n", earliest, target)
    if par_antes != -1:
        return par_antes + 2

    # 3. Buscamos fin de oración (primero en ventana anterior, luego corta extensión).
    for ini, fin in ((earliest, target), (target, max_ext)):
        matches = list(_FIN_ORACION.finditer(text, ini, fin))
        if matches:
            pos = matches[0].end() if ini == target else matches[-1].end()
            return pos

    # 4. Último recurso: salto de línea o espacio, evitando partir palabras.
    for sep in ("\n", " "):
        pos = text.rfind(sep, earliest, target)
        if pos != -1:
            return pos + 1
    return target


def _buscar_inicio_solapado(text: str, prev_start: int, end: int, overlap: int) -> int:
    """Calcula el inicio del siguiente chunk con solapamiento sin cortar frases ni palabras."""
    if overlap <= 0:
        return end

    raw_start = max(prev_start + 1, end - overlap)
    min_start = max(prev_start + 1, end - overlap * 2)

    # Preferimos empezar al inicio de una oración/párrafo cercano a raw_start.
    candidatos = [m.end() for m in _FIN_ORACION.finditer(text, min_start, end - 1)]
    for sep in ("\n\n", "\n"):
        pos = min_start
        while True:
            idx = text.find(sep, pos, end - 1)
            if idx == -1:
                break
            candidatos.append(idx + len(sep))
            pos = idx + len(sep)

    validos = [c for c in candidatos if prev_start < c < end]
    if validos:
        antes = [c for c in validos if c <= raw_start]
        return max(antes) if antes else min(validos)

    # Si no hay fin de frase en la ventana, al menos alineamos al inicio de palabra.
    espacio = text.rfind(" ", min_start, raw_start + 1)
    if espacio != -1 and espacio + 1 > prev_start:
        return espacio + 1
    espacio_despues = text.find(" ", raw_start, end - 1)
    if espacio_despues != -1 and espacio_despues + 1 > prev_start:
        return espacio_despues + 1
    return raw_start


def chunk_text(text: str, size: int = 800, overlap: int = 100):
    """Divide el texto respetando párrafos y frases, con solapamiento limpio."""
    if not 0 <= overlap < size:
        raise ValueError("El solapamiento debe ser menor que el tamaño del fragmento")
    start = 0
    while start < len(text):
        while start < len(text) and text[start].isspace():
            start += 1
        if start >= len(text):
            break

        end = _buscar_fin_chunk(text, start, size, overlap)
        fragment = text[start:end].strip()
        if fragment:
            yield fragment
        if end >= len(text):
            break

        next_start = _buscar_inicio_solapado(text, start, end, overlap)
        start = next_start if next_start > start else end
