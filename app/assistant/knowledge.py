"""Base de conhecimento de cada empresa: documentos publicados pelo RH, chunking e indexação."""

import hashlib
import logging
from pathlib import Path

from . import cache, config, content_policy, db, llm

log = logging.getLogger("assistant.knowledge")


def content_hash(title: str, content: str) -> str:
    return hashlib.sha256(f"{title}\n{content}".encode()).hexdigest()


def parse_markdown(text: str, fallback_title: str) -> tuple[str, str]:
    """Separa o front matter (só o campo title é lido) do corpo do documento."""
    title = fallback_title
    body = text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def chunk(title: str, content: str) -> list[str]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in content.splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif not line.startswith("# "):
            sections[-1][1].append(line)

    chunks = []
    for section, lines in sections:
        body = "\n".join(lines).strip()
        if not body:
            continue
        header = f"# {title} | {section}" if section else f"# {title}"
        current = ""
        for paragraph in body.split("\n\n"):
            if current and len(current) + len(paragraph) > config.CHUNK_MAX_CHARS:
                chunks.append(f"{header}\n{current.strip()}")
                current = ""
            current += paragraph + "\n\n"
        if current.strip():
            chunks.append(f"{header}\n{current.strip()}")
    return chunks


def version(tenant_id: str) -> int:
    """Versão da base da empresa. Muda a cada alteração em documento ou índice."""
    with db.connect() as conn:
        row = conn.execute("SELECT version FROM knowledge_versions WHERE tenant_id = %s", (tenant_id,)).fetchone()
    return row[0] if row else 0


def _changed(conn, tenant_id: str) -> None:
    """A base mudou: avança a versão e apaga o que foi derivado dela. Sempre na transação da mudança."""
    conn.execute(
        "INSERT INTO knowledge_versions (tenant_id, version) VALUES (%s, 1) "
        "ON CONFLICT (tenant_id) DO UPDATE SET version = knowledge_versions.version + 1",
        (tenant_id,))
    cache.purge(conn, tenant_id)


def upsert_document(tenant_id: str, doc_id: str, title: str, content: str) -> None:
    new_hash = content_hash(title, content)
    with db.connect() as conn, conn.transaction():
        old = conn.execute("SELECT content_hash FROM documents WHERE tenant_id = %s AND doc_id = %s",
                           (tenant_id, doc_id)).fetchone()
        conn.execute(
            "INSERT INTO documents (tenant_id, doc_id, title, content, content_hash) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (tenant_id, doc_id) DO UPDATE SET title = EXCLUDED.title, content = EXCLUDED.content, "
            "content_hash = EXCLUDED.content_hash, updated_at = NOW()",
            (tenant_id, doc_id, title, content, new_hash),
        )
        if old is None or old[0] != new_hash:
            _changed(conn, tenant_id)


def delete_document(tenant_id: str, doc_id: str) -> bool:
    """Remove o documento, os trechos dele e as respostas derivadas, de uma vez e sem depender do provider."""
    with db.connect() as conn, conn.transaction():
        deleted = conn.execute("DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s",
                               (tenant_id, doc_id)).rowcount
        conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))
        if deleted:
            _changed(conn, tenant_id)
    return deleted > 0


def list_documents(tenant_id: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT doc_id, title, updated_at FROM documents WHERE tenant_id = %s ORDER BY doc_id",
                            (tenant_id,)).fetchall()
    return [{"doc_id": r[0], "title": r[1], "updated_at": r[2].isoformat()} for r in rows]


def reindex(tenant_id: str) -> dict:
    """Deixa o índice da empresa igual aos documentos dela. Idempotente.

    Primeiro saem os trechos sem origem (documento removido ou alterado), antes de qualquer chamada ao
    provider: se o embedding falhar, falta conteúdo no índice, mas não sobra conteúdo velho.
    """
    with db.connect() as conn, conn.transaction():
        stale = conn.execute(
            "DELETE FROM chunks c WHERE c.tenant_id = %s AND NOT EXISTS (SELECT 1 FROM documents d "
            "WHERE d.tenant_id = c.tenant_id AND d.doc_id = c.doc_id AND d.content_hash = c.doc_hash) "
            "RETURNING c.doc_id", (tenant_id,)).fetchall()
        if stale:
            _changed(conn, tenant_id)
        documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s",
                                 (tenant_id,)).fetchall()
        indexed = {r[0] for r in conn.execute(
            "SELECT DISTINCT doc_id FROM chunks WHERE tenant_id = %s", (tenant_id,)).fetchall()}

    existing = {d[0] for d in documents}
    summary = {"indexed": [], "unchanged": [], "removed": sorted({r[0] for r in stale} - existing)}
    for doc_id, title, content, doc_hash in documents:
        pieces = [] if doc_id in indexed else chunk(title, content_policy.strip_hidden(content))
        if not pieces:
            summary["unchanged"].append(doc_id)
            continue
        vectors = llm.embed(pieces)
        with db.connect() as conn, conn.transaction():
            current = conn.execute(
                "SELECT content_hash FROM documents WHERE tenant_id = %s AND doc_id = %s FOR UPDATE",
                (tenant_id, doc_id)).fetchone()
            if current is None or current[0] != doc_hash:
                continue  # o documento mudou enquanto o embedding era calculado
            conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))
            for ordinal, (text, vector) in enumerate(zip(pieces, vectors)):
                conn.execute(
                    "INSERT INTO chunks (tenant_id, doc_id, doc_hash, ordinal, title, content, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s::vector)",
                    (tenant_id, doc_id, doc_hash, ordinal, title, text, db.vector_literal(vector)),
                )
            _changed(conn, tenant_id)
        summary["indexed"].append(doc_id)
    log.info("reindex tenant=%s indexed=%s unchanged=%s removed=%s", tenant_id, summary["indexed"],
             summary["unchanged"], summary["removed"])
    return summary


def seed() -> None:
    """Carrega a base inicial de cada empresa quando o banco está vazio."""
    with db.connect() as conn:
        if conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] > 0:
            return
    base = Path(config.KNOWLEDGE_BASE_DIR)
    for tenant_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        for path in sorted(tenant_dir.glob("*.md")):
            title, body = parse_markdown(path.read_text(encoding="utf-8"), path.stem)
            upsert_document(tenant_dir.name, path.stem, title, body)
        reindex(tenant_dir.name)
