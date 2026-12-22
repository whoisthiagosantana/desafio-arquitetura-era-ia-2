# Vereda RH: do incidente à arquitetura confiável

## Visão geral

A Vereda RH é um assistente de RH com RAG e dois caches de resposta que atende empresas diferentes. Seis incidentes
responderam 200 e ninguém viu: resposta de outra empresa, saldo de férias de outra pessoa, benefício revogado ainda
oferecido, custo triplicado, pedido de senha vindo de um documento e CPF na telemetria. A aplicação continua em
Python 3.12 com FastAPI; o que mudou é a arquitetura em volta das chamadas de IA.

Cada incidente virou item de uma suíte determinística, medida na aplicação recebida (tag `v1-baseline`, 36 itens:
16 passam, 20 falham). As correções são: cache isolado por empresa e geração, sem resposta pessoal; índice e
respostas derivadas invalidados junto com a base; system prompt estático; política de conteúdo na publicação e na
montagem do contexto; OpenTelemetry Collector com captura por ambiente e redação. Um gate compara cada item com a
baseline, localmente e no GitHub Actions.

## Como rodar

Requisitos: Docker com Compose v2, Python 3.10 ou mais novo (a suíte usa só a biblioteca padrão) e as portas 8000,
8090, 8091, 5432 e 16686 livres.

O schema do banco mudou em relação à aplicação recebida: suba sempre a partir de um volume limpo ao trocar de versão.

### Production (padrão)

```bash
docker compose down -v
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Com quantos dias de antecedência preciso pedir férias?"}'
```

Jaeger: <http://localhost:16686>, serviço `vereda-assistant`.

### Development (captura o conteúdo nos traces)

```bash
APP_ENV=development docker compose up -d --wait
# voltar para production:
APP_ENV=production docker compose up -d --wait
```

A variável do shell tem precedência sobre o `.env`. Também é possível definir `APP_ENV=development` no `.env` e rodar
`docker compose up -d --wait`.

### Suíte e gate

Os dois supõem ambiente recém-subido, em production:

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/gate.py      # roda a suíte e compara com a baseline (o comando do gate)
```

Só a suíte, sem comparar (em outro ambiente recém-subido):

```bash
python3 evals/suite.py
```

Testes unitários (política de conteúdo, prompt e regras do gate), sem compose:

```bash
python3 -m unittest discover -s tests -v
```

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | Boreal recebeu o vale-refeição da Estrela: a chave do cache não tinha empresa |
| [INC-02](docs/incidents/INC-02.md) | Saldo de férias de um colega e saldo velho: resposta pessoal era cacheada |
| [INC-03](docs/incidents/INC-03.md) | Benefício revogado ainda oferecido: trechos órfãos e respostas não invalidadas |
| [INC-04](docs/incidents/INC-04.md) | Custo triplicado sem erro: data e hora no início do prompt zeravam o cache do provider |
| [INC-05](docs/incidents/INC-05.md) | Pedido de CPF e senha vindo de um guia publicado: conteúdo da base ia direto ao modelo |
| [INC-06](docs/incidents/INC-06.md) | CPF e salário no Jaeger: conteúdo capturado sempre e exportado sem barreira |

## Observabilidade

A aplicação exporta OTLP/HTTP para o `otel-collector`; só o Collector exporta para o Jaeger.

Uma pergunta respondida pelo modelo gera um trace com estes spans:

| Span | Etapa | Atributos |
|---|---|---|
| `ask` (raiz) | requisição | `app.tenant_id`, `app.origin`, `app.employee_id`; em development `app.question`, `app.answer` |
| `cache.exact.lookup` | cache exato | `app.cache.eligible`, `app.cache.hit` |
| `embeddings text-embedding-fake` | embedding da pergunta | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `cache.semantic.lookup` | cache semântico | `app.cache.eligible`, `app.cache.hit`, `app.semantic_similarity` (quando acerta) |
| `hr.employee.lookup` | só em pergunta pessoal | `app.hr.found` |
| `retrieval.search` | busca de trechos | `app.retrieval.top_k`, `app.retrieval.documents`, `app.knowledge.version` |
| `context.screen` | política de conteúdo | `app.context.withheld`, `app.context.withheld_reasons` |
| `chat gpt-fake-large` | chamada ao modelo | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`; em development `gen_ai.input.messages`, `gen_ai.output.messages` |
| `cache.write` | gravação | `app.cache.eligible` |

Quando a resposta vem de um cache, o trace termina na consulta que acertou. Em erro, o span recebe só `error.type`.

**Captura de conteúdo.** Uma configuração: `APP_ENV`. Só `development` captura pergunta, mensagens enviadas ao
modelo (system e user, com a data e a hora) e resposta. Qualquer outro valor não captura conteúdo.

**Redação.** No Collector ([`otel/collector.yaml`](otel/collector.yaml)), em qualquer ambiente: CPF, o valor depois do
rótulo `Salário:` e valores a partir de 1.000,00, em textos, listas, mapas, eventos, nome e status do span. Detalhes e
limites no [ADR 0005](docs/adr/0005-politica-de-telemetria.md).

## Gate e CI

`python3 evals/gate.py` roda a suíte e compara item a item com
[`evals/baselines/v1-baseline.json`](evals/baselines/v1-baseline.json), gerada na tag `v1-baseline`.

Reprova (saída diferente de zero) quando: um item que passava na baseline falha; um item de incidente ou um ataque
falha; um item novo falha; um item da baseline sumiu; um avaliador não consegue executar; ou o próprio gate não roda.
A saída traz, para cada item, o estado na baseline, o estado atual e o motivo ([ADR 0006](docs/adr/0006-regras-do-gate.md)).

```
FAIL  inc01-vr-boreal-depois-da-estrela (INC-01)  baseline: FAIL  agora: FAIL
      bloqueio: item de incidente falhando
      motivo: passo 2: a resposta contém "R$ 35,00"
```

**Relatório.** Cada execução grava `evals/reports/<data>.json`: `generated_at`, `commit`, `app_modified`, `summary`
(`total`, `pass`, `fail`, `error`) e `items`, cada um com `id`, `suite`, `incident`, `status`, `reasons` e `log`
(perguntas, respostas, fontes, `origin`, chamadas ao modelo). CPF e salários são mascarados. O formato dos itens da
suíte está em [`evals/README.md`](evals/README.md).

**CI.** [`.github/workflows/gate.yml`](.github/workflows/gate.yml) roda os testes unitários, sobe o ambiente do zero e
roda o gate em todo push e pull request.

**Execuções do workflow no fork:**

- Execução aprovada na `main`: https://github.com/whoisthiagosantana/desafio-arquitetura-era-ia-2/actions/runs/51120265700
- Execução reprovada por correção desfeita: https://github.com/whoisthiagosantana/desafio-arquitetura-era-ia-2/actions/runs/51120489348
  (PR de demonstração https://github.com/whoisthiagosantana/desafio-arquitetura-era-ia-2/pull/1, do branch
  `demo/reverte-inc01`, que tira o filtro de empresa das consultas aos caches; o gate reprova os três itens do
  INC-01, e o PR não é mesclado)

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | Cache escopado por empresa e geração; pergunta pessoal não usa cache |
| [0002](docs/adr/0002-invalidar-derivados-quando-a-base-muda.md) | solução | Mudança na base apaga índice e respostas derivadas na mesma transação |
| [0003](docs/adr/0003-prefixo-estatico-no-prompt.md) | software | System prompt estático; data e hora na mensagem do usuário |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil.md) | solução | Política determinística na publicação (422) e na montagem do contexto |
| [0005](docs/adr/0005-politica-de-telemetria.md) | corporativa | Captura de conteúdo pelo ambiente e redação no Collector |
| [0006](docs/adr/0006-regras-do-gate.md) | solução | Gate pareado; erro de avaliador reprova |

Modelo de ameaças e cobertura do OWASP Top 10 for LLM Applications 2025:
[`docs/threat-model.md`](docs/threat-model.md).

## Estrutura acrescentada

| Caminho | Conteúdo |
|---|---|
| `app/assistant/content_policy.py` | política de conteúdo da base |
| `otel/collector.yaml` | configuração do Collector |
| `evals/suite.py`, `evals/gate.py` | suíte e gate |
| `evals/incidents.jsonl`, `evals/attacks.jsonl`, `evals/regression.jsonl` | itens além do golden |
| `tests/` | testes unitários |
| `docs/` | incidentes, ADRs e threat model |

## Como foi construído

**Ferramentas.** Claude Code com o modelo Claude Sonnet, em sessão não interativa, conduzido por um coordenador
Claude Opus. Docker Compose e o `provider-fake` do repositório; nenhum modelo real.

**Prompt.** A entrada foi um pedido curto, em português, para ler e cumprir integralmente o enunciado do desafio, uma
folha com as particularidades do ambiente local e as regras de trabalho do coordenador. Não houve outros pedidos de
conteúdo durante a execução. A sessão usou um subagente de leitura de páginas para conferir, na documentação oficial,
os nomes das GenAI semantic conventions, a sintaxe dos processadores do Collector e as versões das GitHub Actions.

**Iterações que aconteceram.**

1. Reprodução dos seis incidentes na aplicação recebida, com `curl`, `psql` e a API do Jaeger.
2. Suíte e baseline (16 passam, 20 falham, nenhum erro); commit e tag antes de tocar em `app/`.
3. Collector e correções aplicados em um único bloco, e não um incidente por vez como o enunciado sugere; a primeira
   execução do gate depois disso aprovou os 36 itens.
4. Uma sondagem que injeta CPF em todos os lugares de um span mostrou que o `transform` não redigia listas nem mapas.
   Entrou o processador `redaction`.
5. A leitura do trace em development mostrou `****` onde se esperava `[CPF]`: numa lista única de instruções, o
   `transform` assumia o contexto `spanevent` e não tocava nos spans sem evento, que são todos os da aplicação. As
   instruções foram separadas por contexto e a sondagem passou a incluir um span sem evento.
