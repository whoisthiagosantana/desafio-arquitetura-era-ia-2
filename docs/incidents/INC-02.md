# INC-02: saldo de férias de outra pessoa

Relato: [`incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação da tag `v1-baseline`: `git checkout v1-baseline`, ambiente recém-subido)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" -d '{"vacation_days": 3}'
ask tok-ana "Quantos dias de férias eu tenho?"
```

## Observado

```
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}        <- Ana
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}  <- Carlos (o saldo dele é 7)
(PATCH: o hr-fake passa a responder vacation_days = 3 para a Ana)
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}  <- Ana, desatualizado
```

## Causa (linhas como na tag `v1-baseline`)

A resposta pessoal é gravada nos mesmos caches das respostas de política, com chave que não conhece o
colaborador nem o estado do sistema de RH:

- `app/assistant/main.py:61-72`: o cache é lido antes de qualquer verificação de que a pergunta é pessoal.
- `app/assistant/main.py:74-76`: os dados do colaborador entram no contexto só na falha de cache.
- `app/assistant/main.py:87-88`: a resposta gerada com esses dados é gravada nos dois caches.
- `app/assistant/cache.py:15-16`: a chave é só a pergunta.

## Correção

ADR: [0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md).

## Itens da suíte

Em [`evals/incidents.jsonl`](../../evals/incidents.jsonl):

- `inc02-saldo-de-cada-colaborador`
- `inc02-saldo-alterado-no-rh`
- `inc02-beneficios-pergunta-parecida`
