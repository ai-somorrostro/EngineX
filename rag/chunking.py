import warnings
from typing import Any

from docling.chunking import HybridChunker
from docling_core.transforms.chunker.hierarchical_chunker import (
    ChunkingDocSerializer,
    ChunkingSerializerProvider,
)
from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.transforms.serializer.markdown import MarkdownTableSerializer


class CharApproxTokenizer(BaseTokenizer):
    """Tokenizador offline por caracteres para limitar el tamaño de cada chunk sin descargar modelos."""

    max_tokens: int = 800

    def count_tokens(self, text: str) -> int:
        return len(text)

    def get_max_tokens(self) -> int:
        return self.max_tokens

    def get_tokenizer(self) -> Any:
        return len

    def __call__(self, text: str) -> int:
        return len(text)


class MarkdownTableSerializerProvider(ChunkingSerializerProvider):
    """Serializa las tablas de Docling directamente en formato Markdown."""

    def get_serializer(self, doc: Any) -> ChunkingDocSerializer:
        return ChunkingDocSerializer(doc=doc, table_serializer=MarkdownTableSerializer())


def chunk_docling_document(
    dl_doc: Any,
    title: str,
    url: str,
    chunk_size: int = 800,
) -> list[dict]:
    """Chunkea un DoclingDocument usando HybridChunker nativo de Docling con tablas Markdown."""
    chunker = HybridChunker(
        tokenizer=CharApproxTokenizer(max_tokens=chunk_size),
        merge_peers=True,
        serializer_provider=MarkdownTableSerializerProvider(),
    )

    chunks = []
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*Chunks prefix is too long.*")
        for idx, chunk in enumerate(chunker.chunk(dl_doc=dl_doc)):
            content = chunker.contextualize(chunk).strip()
            if not content:
                continue

            pages = sorted({
                prov.page_no
                for item in getattr(chunk.meta, "doc_items", [])
                for prov in getattr(item, "prov", [])
                if getattr(prov, "page_no", None) is not None
            })

            chunks.append({
                "id": f"{title}_chunk_{idx}",
                "source": "manual_pdf",
                "title": title,
                "content": content,
                "url": url,
                "published_at": "",
                "metadata": {
                    "archivo": f"{title}.pdf",
                    "paginas": pages,
                    "chunk_index": idx,
                    "chunk_size": chunk_size,
                },
            })

    return chunks


def chunk_documents(
    documents: list[dict],
    chunk_size: int = 800,
    chunk_overlap: int = 100,
) -> list[dict]:
    """
    Divide cada documento de texto plano (p. ej. CSVs) en chunks respetando saltos de línea.
    """
    chunks = []

    for doc in documents:
        text = doc.get("content", "")
        if not text:
            continue

        start = 0
        chunk_index = 0

        while start < len(text):
            end = start + chunk_size

            if end < len(text):
                last_newline = text.rfind("\n", start, end)
                if last_newline > start + (chunk_size // 2):
                    end = last_newline

            chunk_text = text[start:end].strip()

            if chunk_text:
                chunks.append({
                    "id": f"{doc['id']}_chunk_{chunk_index}",
                    "source": doc.get("source", ""),
                    "title": doc.get("title", ""),
                    "content": chunk_text,
                    "url": doc.get("url", ""),
                    "published_at": doc.get("published_at", ""),
                    "metadata": {
                        **doc.get("metadata", {}),
                        "chunk_index": chunk_index,
                        "chunk_size": chunk_size,
                    },
                })
                chunk_index += 1

            start = max(end - chunk_overlap, start + 1)

    return chunks
