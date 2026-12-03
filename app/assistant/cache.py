"""Cache de respostas: exato (chave pela pergunta) e semântico (pgvector).

Uma entrada só vale dentro do seu escopo: a empresa e a geração, que combina a versão da base de
conhecimento da empresa com a impressão digital do que mais determina a resposta (modelo, instruções
e política de conteúdo). Respostas que usaram dados de um colaborador não entram aqui (docs/adr/0001).
"""

import hashlib
import re
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from . import config, content_policy, db
from .prompt import MANUAL

VARIANT = hashlib.sha256(f"{config.CHAT_MODEL}\n{content_policy.FINGERPRINT}\n{MANUAL}".encode()).hexdigest()[:12]


@dataclass(frozen=True)
class Scope:
    tenant_id: str
    kb_version: int

    @property
    def generation(self) -> str:
        return f"{self.kb_version}:{VARIANT}"


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()


def get_exact(scope: Scope, question: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response FROM answer_cache WHERE tenant_id = %s AND cache_key = %s AND generation = %s",
            (scope.tenant_id, exact_key(question), scope.generation)).fetchone()
    return row[0] if row else None


def put_exact(scope: Scope, question: str, response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (tenant_id, cache_key, generation, question, response) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (tenant_id, cache_key) DO UPDATE SET "
            "generation = EXCLUDED.generation, response = EXCLUDED.response, created_at = NOW()",
            (scope.tenant_id, exact_key(question), scope.generation, question, Jsonb(response)),
        )


def get_semantic(scope: Scope, embedding: list[float]) -> tuple[dict, float] | None:
    vector = db.vector_literal(embedding)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "WHERE tenant_id = %s AND generation = %s ORDER BY embedding <=> %s::vector LIMIT 1",
            (vector, scope.tenant_id, scope.generation, vector),
        ).fetchone()
    if row and row[1] >= config.SEMANTIC_CACHE_THRESHOLD:
        return row[0], float(row[1])
    return None


def put_semantic(scope: Scope, question: str, embedding: list[float], response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO semantic_cache (tenant_id, generation, question, embedding, response) "
            "VALUES (%s, %s, %s, %s::vector, %s)",
            (scope.tenant_id, scope.generation, question, db.vector_literal(embedding), Jsonb(response)))


def purge(conn, tenant_id: str) -> None:
    """Apaga as respostas derivadas da base da empresa, na transação de quem mudou a base."""
    conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s", (tenant_id,))
    conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s", (tenant_id,))
