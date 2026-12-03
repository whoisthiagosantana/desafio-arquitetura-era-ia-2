# 0005. Decidir a captura de conteúdo pelo ambiente e redigir no OpenTelemetry Collector

- Status: aceita
- Data: 2026-12-03
- Nível: corporativa

## Contexto

[INC-06](../incidents/INC-06.md): CPF e salário nos traces de produção, acessíveis a toda a engenharia por semanas.
A aplicação anexava pergunta, mensagens e resposta ao span em qualquer ambiente e exportava direto para o Jaeger. O
suporte precisa ver o que o assistente recebeu; o DPO precisa que CPF e salário não se espalhem. Além disso, um span
por requisição não mostrava em qual etapa uma resposta errada nascia.

## Opções consideradas

1. Parar de capturar conteúdo em todo lugar. Protege e deixa o suporte cego.
2. Redigir só na aplicação. Não protege do atributo que alguém acrescentar amanhã, nem de outro serviço.
3. Redigir no backend. O dado já saiu e depende de cada backend.
4. Aplicação decide **o que** capturar; Collector decide **o que sai** e para onde.

## Decisão

Opção 4.

- A aplicação exporta só para o `otel-collector`; só o Collector exporta para o Jaeger. Serviço `vereda-assistant`.
- Uma configuração: `APP_ENV`. Só `development` captura conteúdo (`app.question`, `app.answer`,
  `gen_ai.input.messages`, `gen_ai.output.messages`); qualquer outro valor se comporta como `production`. Todo
  conteúdo passa por `telemetry.set_content`. Erros registram só o tipo da exceção.
- O Collector (`otel/collector.yaml`) redige em qualquer ambiente, em duas passadas: `transform` mascara o trecho
  sensível em textos (atributos, nome e status do span, eventos, recurso, escopo), com um grupo por contexto OTTL, e
  `redaction` com `redact_all_types` cobre listas, mapas e outros tipos. Se o `transform` falhar, o lote é
  descartado (`error_mode: propagate`).
- Regras: CPF com ou sem pontuação; valor depois do rótulo `Salário:`; qualquer valor a partir de 1.000,00.
- Um span por etapa, com os atributos das GenAI semantic conventions na chamada ao modelo (nomes no README).

## Consequências

- Valores de benefício a partir de R$ 1.000,00 também aparecem mascarados nos traces.
- A redação é por formato. Nome do colaborador, saldo de férias e benefícios aparecem em `development`; salário
  escrito por extenso, ou abaixo de 1.000,00 fora do rótulo, não é reconhecido. `development` não é lugar para dado
  real sem controle de acesso.
- `app.employee_id` fica no span raiz para o suporte achar o caso.
- O Collector passa a ser componente a operar: fora do ar, perdem-se traces, não respostas.
- A regra do ambiente e a redação no Collector valem para outros serviços que mandem telemetria à plataforma, por
  isso o nível corporativo.

## Evidência

Itens da suíte: `inc06-sem-cpf-nem-salario-no-jaeger`, `inc06-producao-sem-conteudo`, `inc06-trace-por-etapa`.
Development: `APP_ENV=development docker compose up -d --wait`, perguntar o saldo de férias e abrir o span
`chat gpt-fake-large`: as mensagens aparecem com `CPF: [CPF]` e `Salário: R$ [SALARIO]`.
