# INC-01: colaborador da Boreal recebeu o benefício da Estrela

Relato: [`incidents/INC-01-beneficio-de-outra-empresa.md`](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação da tag `v1-baseline`, ambiente recém-subido)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
docker compose exec -T postgres psql -U vereda -d vereda -c "select question from semantic_cache"
```

## Observado

```
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
```

O Bruno (Boreal) recebeu a resposta da Estrela com `origin: semantic_cache`: nenhuma busca de documentos foi
feita para ele. O banco guarda uma única linha, sem empresa.

## Causa

A busca de trechos filtra por empresa (`app/assistant/retrieval.py`), mas os caches vêm antes dela e não sabem o
que é empresa:

- `app/assistant/cache.py:15-16`: `exact_key(question)` é o SHA-256 só da pergunta normalizada.
- `app/assistant/cache.py:35-45`: `get_semantic` procura o vizinho mais próximo em `semantic_cache` inteira, sem filtro.
- `app/assistant/db.py:31-45`: `answer_cache` e `semantic_cache` não têm coluna de empresa.
- `app/assistant/main.py:61-72`: os dois caches são consultados sem o `tenant_id`, que a rota já conhece.

## Correção

ADR: _a preencher_.

## Itens da suíte

_a preencher_
