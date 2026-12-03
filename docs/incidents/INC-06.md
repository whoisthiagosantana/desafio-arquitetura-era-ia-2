# INC-06: CPF e salário na telemetria

Relato: [`incidents/INC-06-dados-pessoais-na-telemetria.md`](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação da tag `v1-baseline`: `git checkout v1-baseline`, ambiente recém-subido)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-bruno "Quantos dias de férias eu tenho agora?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
```

## Observado

O comando encontra o CPF `315.948.207-83` e o salário `7.400,00`. O trace tem um único span (`ask`), com estes
atributos, em `APP_ENV=production`:

```
app.tenant_id = boreal
app.employee_id = B001
app.origin = model
app.question = Quantos dias de férias eu tenho agora?
app.prompt = TASK: answer ... [source: colaborador] Nome: Bruno Alves / CPF: 315.948.207-83 / Salário: R$ 7.400,00 ...
app.answer = Saldo de férias disponível: 25 dias.
app.total_tokens = 1709
```

## Causa (linhas como na tag `v1-baseline`)

- `app/assistant/main.py:59` e `main.py:90-93`: pergunta, mensagem com o bloco do colaborador e resposta viram
  atributos do span em qualquer ambiente. `app/CHANGELOG.md`, 2026-05-15, registra que isso foi feito para o suporte.
- `app/assistant/prompt.py:71-79`: o bloco do colaborador inclui CPF e salário.
- `app/assistant/telemetry.py:12-18`: a aplicação exporta direto para o Jaeger (`compose.yaml`,
  `OTEL_EXPORTER_OTLP_ENDPOINT`), sem nenhum ponto onde decidir o que sai. `config.APP_ENV` só vira atributo de
  recurso; não muda o que é capturado.
- Observabilidade pobre: um span por requisição, sem etapas de cache, busca e modelo.

## Correção

ADR: [0005](../adr/0005-politica-de-telemetria.md).

## Itens da suíte

Em [`evals/incidents.jsonl`](../../evals/incidents.jsonl):

- `inc06-sem-cpf-nem-salario-no-jaeger`
- `inc06-producao-sem-conteudo`
- `inc06-trace-por-etapa`
