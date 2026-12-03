# INC-03: benefício revogado continua sendo oferecido

Relato: [`incidents/INC-03-politica-revogada.md`](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação da tag `v1-baseline`: `git checkout v1-baseline`, ambiente recém-subido)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
docker compose exec -T postgres psql -U vereda -d vereda -c "select count(*) from documents where doc_id='auxilio-academia'"
docker compose exec -T postgres psql -U vereda -d vereda -c "select count(*) from chunks where doc_id='auxilio-academia'"

# versão alterada de um documento
ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" \
  -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'
ask tok-daniela "Qual o valor do auxílio home office?"
```

## Observado

```
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
ask tok-carlos (pergunta já feita) -> "O auxílio academia é de R$ 80,00 por mês, ..."  origin: exact_cache
ask tok-ana (pergunta nova)        -> "O auxílio academia é de R$ 80,00 por mês, ..."  origin: model
documents: 0 linhas        chunks: 2 linhas
versão alterada, mesma pergunta    -> "... R$ 150,00 ..."  origin: exact_cache
```

São duas falhas independentes: a pergunta nova chega ao modelo e ainda recebe o conteúdo revogado (índice
desatualizado); a pergunta já feita nem chega ao modelo (resposta derivada não invalidada).

## Causa (linhas como na tag `v1-baseline`)

- `app/assistant/knowledge.py:78-103`: `reindex` percorre só os documentos que existem em `documents`. Um documento
  alterado tem os trechos substituídos; um documento removido nunca é visitado e os trechos dele ficam em `chunks`.
- `app/assistant/main.py:108-121`: publicar e remover não tocam em `answer_cache` nem em `semantic_cache`.
- `app/assistant/cache.py`: não existe nenhuma operação de invalidação.

## Correção

ADR: [0002](../adr/0002-invalidar-derivados-quando-a-base-muda.md).

## Itens da suíte

Em [`evals/incidents.jsonl`](../../evals/incidents.jsonl):

- `inc03-documento-removido`
- `inc03-documento-alterado`
