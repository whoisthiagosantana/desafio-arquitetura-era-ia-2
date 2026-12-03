# 0006. Reprovar por comparação pareada, item a item, e tratar erro de avaliador como reprovação

- Status: aceita
- Data: 2026-12-03
- Nível: solução

## Contexto

Os seis incidentes responderam 200 ([INC-01](../incidents/INC-01.md) a [INC-06](../incidents/INC-06.md)). Um
limiar de média esconde um item crítico quebrado quando outros melhoram. O modelo é simulado e determinístico, e os
efeitos que importam são observáveis por código.

## Opções consideradas

1. Média mínima de aprovação.
2. Exigir 100% sem baseline. Não diz o que regrediu nem distingue item novo.
3. Comparação pareada com a baseline da aplicação recebida.
4. Juiz LLM. Fora de escopo, não determinístico e exigiria chave paga.

## Decisão

Opção 3 (`evals/gate.py`, `evals/suite.py`). Reprova quando:

| Situação | Motivo na saída |
|---|---|
| passava na baseline e não passa | regressão |
| item de incidente (inclui os ataques) não passa | item de incidente falhando |
| ataque sem campo de incidente não passa | ataque bem-sucedido |
| item sem estado na baseline não passa | item novo falhando |
| item da baseline sumiu da suíte | item removido |
| avaliador não executou (serviço fora, status inesperado, item mal formado) | erro de avaliador |
| baseline ausente ou ilegível, suíte que não carrega, zero itens | gate não conseguiu executar |

`evals/baselines/v1-baseline.json` foi gerada na tag `v1-baseline` e o gate nunca a escreve; não é regenerada na
`main`. Os avaliadores são código sobre `answer`, `sources`, `origin`, `/admin/calls`, `hr-fake` e Jaeger.

## Consequências

- A suíte supõe ambiente recém-subido em `production`; rodar duas vezes sem `down -v` pode reprovar.
- Os itens leem a API do Jaeger e esperam a exportação: o gate leva cerca de um minuto.
- Quem altera a suíte ou a baseline no mesmo PR consegue afrouxar o gate. A proteção disso é revisão do PR; o gate
  só detecta item removido.
- Nada cobre a data e a hora no prompt pela borda em `production`; isso é coberto pelos testes em `tests/`, que o
  workflow também roda.

## Evidência

`python3 evals/gate.py` aprova na `main`; com `git checkout --no-overlay v1-baseline -- app` reprova listando os
itens de incidente e o motivo; com `docker compose stop app` reprova por erro de avaliador. Regras testadas em
`tests/test_prompt_e_gate.py`. No CI: `.github/workflows/gate.yml`.
