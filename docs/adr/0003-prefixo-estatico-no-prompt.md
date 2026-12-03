# 0003. Manter o system prompt estático e pôr o que varia na mensagem do usuário

- Status: aceita
- Data: 2026-12-03
- Nível: software

## Contexto

[INC-04](../incidents/INC-04.md): o custo diário foi de US$ 1,59 para US$ 5,43 em 12/08, mesmo volume. Nesse dia a
data e a hora passaram a abrir o system prompt. O provider lê do cache o maior prefixo comum, a partir de 1.024
tokens; com um valor em microssegundos na primeira linha, `cached_tokens` era 0 em toda chamada. A feature precisa
continuar: o modelo recebe data e hora em toda chamada.

## Opções consideradas

1. Remover a data e a hora. Desfaz a feature; proibido.
2. Arredondar para o dia. Mantém o prefixo dentro do dia, perde a hora e quebra uma vez por dia.
3. Data e hora no fim do system prompt. Funciona, mas o system deixa de ser constante e qualquer nova variável ali
   volta a ser um risco.
4. System só com o manual; data e hora na mensagem do usuário, com a pergunta, a empresa e o contexto.

## Decisão

Opção 4 (`app/assistant/prompt.py`). O manual tem 5.759 caracteres, cerca de 1.440 tokens na contagem do provider,
acima do mínimo de 1.024; o prefixo é igual para todas as empresas. A linha `DATA E HORA ATUAL:` fica entre
`QUESTION:` e `CONTEXT:`.

## Consequências

- Medido no provider simulado, duas perguntas seguidas: 1ª com 1.656 tokens de entrada, 0 do cache, US$ 0,00449,
  1.313 ms; 2ª com 1.642 tokens, **1.408 do cache**, US$ 0,001347, 804 ms. (Antes: 0 do cache, cerca de US$ 0,0045.)
- O cache do provider expira em 5 minutos: a primeira chamada depois de um intervalo paga cheio.
- Nada variável pode voltar para o system. O teste `tests/test_prompt_e_gate.py` falha se ele deixar de ser igual
  entre chamadas, ficar abaixo de 4.096 caracteres ou se a data e a hora sumirem da mensagem do usuário.

## Evidência

Itens da suíte: `inc04-prefixo-lido-do-cache` e `inc04-prefixo-entre-empresas` (`cached_tokens >= 1024` na segunda
chamada `answer` de `/admin/calls`). Data e hora: em `development`, o atributo `gen_ai.input.messages` do span
`chat gpt-fake-large` contém `DATA E HORA ATUAL:`.
