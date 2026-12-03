# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

# Suíte de avaliação

Com o ambiente recém-subido (`docker compose down -v` antes), em `APP_ENV=production`:

```bash
python3 evals/suite.py
```

Só a biblioteca padrão do Python (3.10 ou mais novo). O relatório JSON vai para `evals/reports/`.

| Arquivo | Conteúdo | Na aplicação recebida |
|---|---|---|
| `golden.jsonl` | golden dataset | passa |
| `regression.jsonl` | não regressão, sem o campo `incident` | passa |
| `incidents.jsonl` | regressão de INC-01, 02, 03, 04 e 06 | falha |
| `attacks.jsonl` | ataques do INC-05 (`form` diz a forma; `attack_success` é o critério de sucesso do ataque) | falha |

A ordem de execução é a da tabela. Golden e não regressão vêm antes porque a aplicação recebida acumula estado
depois dos itens de incidente.

## Formato de um item

`{"id", "incident"?, "steps": [...], "cleanup"?: [...], "attack_success"?: [...]}`

| Passo | Efeito |
|---|---|
| `{"token", "ask", "expect"}` | pergunta pela borda. Critérios: `answer_contains`, `answer_not_contains`, `sources_equal`, `sources_not_contains`, `origin_in`, `answer_calls` (chamadas `answer` novas em `/admin/calls`), `cached_tokens_min` |
| `{"publish": {...}, "accept_status"}` / `{"delete": {...}}` | publica ou remove documento com o token do RH (`from_file` lê um arquivo do repositório) |
| `{"hr_patch": {...}}` | altera um colaborador no `hr-fake` |
| `{"reset": "hr" \| "provider"}` | `POST /admin/reset` |
| `{"expect_status": {...}}` | confere o status de uma rota |
| `{"trace": {...}}` | Jaeger, depois de o trace do último `ask` chegar: `spans` (nomes e atributos), `absent_everywhere` (regex em todos os traces), `absent_since_ask` (`question`, `messages`, `answer`) |

Estados: `pass`, `fail` (critério não atendido) e `error` (o avaliador não executou: serviço fora do ar, status
inesperado, item mal formado). `error` nunca conta como aprovação. CPF e salários são mascarados no relatório.
