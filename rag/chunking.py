def chunk_text(text: str, size: int = 800, overlap: int = 100):
    """Divide el texto por caracteres, prefiriendo saltos de línea y espacios."""
    if not 0 <= overlap < size:
        raise ValueError("El solapamiento debe ser menor que el tamaño del fragmento")
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            earliest = start + max(size // 2, overlap + 1)
            boundary = text.rfind("\n", earliest, end)
            if boundary == -1:
                boundary = text.rfind(" ", earliest, end)
            if boundary != -1:
                end = boundary + 1
        fragment = text[start:end].strip()
        if fragment:
            yield fragment
        if end == len(text):
            break
        start = end - overlap
