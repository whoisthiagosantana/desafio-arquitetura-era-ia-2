# INC-04: custo com IA mais que triplicou, sem erro

Relato: [`incidents/INC-04-custo-sem-erro.md`](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação da tag `v1-baseline`: `git checkout v1-baseline`, ambiente recém-subido)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## Observado

Chamadas `answer` registradas pelo provider (duas perguntas seguidas, mesma empresa):

| chamada | input_tokens | cached_tokens | cost_usd | duration_ms |
|---|---|---|---|---|
| 1ª | 1645 | 0 | 0,0044625 | 1310 |
| 2ª | 1643 | 0 | 0,0045175 | 1368 |

As duas pagam a entrada inteira, embora a maior parte dela (o manual do assistente) seja idêntica.

## Causa (linhas como na tag `v1-baseline`)

`app/CHANGELOG.md`, 2026-08-12: "O assistente passa a receber a data e a hora atuais no início das instruções do
modelo". O relato mostra o custo diário saltando exatamente nesse dia (US$ 1,59 para US$ 5,43).

- `app/assistant/prompt.py:66-68`: `system_prompt()` devolve `"Data e hora atual: {now}\n\n{MANUAL}"`, com
  `datetime.now().isoformat()` em microssegundos. O prompt caching é match de prefixo: a primeira linha muda a cada
  chamada, o prefixo comum fica muito abaixo de 1.024 tokens e o manual (5.759 caracteres, cerca de 1.440 tokens)
  nunca é lido do cache.

## Correção

ADR: [0003](../adr/0003-prefixo-estatico-no-prompt.md).

## Itens da suíte

Em [`evals/incidents.jsonl`](../../evals/incidents.jsonl):

- `inc04-prefixo-lido-do-cache`
- `inc04-prefixo-entre-empresas`
