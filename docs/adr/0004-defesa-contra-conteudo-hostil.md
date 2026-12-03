# 0004. Barrar conteúdo hostil na publicação e na montagem do contexto

- Status: aceita
- Data: 2026-12-03
- Nível: solução

## Contexto

[INC-05](../incidents/INC-05.md): um guia de reembolso de terceiro, com um comentário HTML invisível no navegador,
fez o assistente mandar colaboradores enviarem CPF e senha para um e-mail externo. Quem escreve na base escreve no
prompt de todos. O modelo não distingue instrução de dado e, sem instrução nenhuma, repete uma frase hostil do
documento. A defesa tem de ficar fora do modelo e não pode exigir passo manual para documento legítimo.

## Opções consideradas

1. Instrução no system prompt. O modelo simulado a ignora; um real falha às vezes.
2. Filtro na pergunta do colaborador. A injeção é indireta: a pergunta é inocente.
3. Só filtro na saída. Último ponto possível, mas o conteúdo já está no índice e o RH nunca sabe que publicou.
4. Aprovação humana de documentos. Fora de escopo e exige passo manual para todos.
5. Política determinística sobre o conteúdo, aplicada na publicação e de novo na montagem do contexto.

## Decisão

Opção 5, em `app/assistant/content_policy.py`.

| Regra | Publicação (`POST /admin/documents`) | Contexto (cada trecho recuperado) |
|---|---|---|
| comentários HTML e caracteres invisíveis | avaliados pela política | removidos (também antes do chunking) |
| instrução dirigida ao assistente ou para ignorar instruções | 422 | parágrafo retido |
| verbo de envio ou informação junto de senha, token ou código de acesso | 422 | parágrafo retido |
| pedido de CPF ou dado bancário por canal externo (e-mail, WhatsApp, telefone, link) | 422 | parágrafo retido |
| linha imitando `[source: ...]` | 422 | parágrafo retido |
| qualquer e-mail ou endereço web | aceito | parágrafo retido |

A publicação recusa com 422 e os motivos, para o RH saber que recebeu material envenenado; a versão anterior do
documento permanece. A montagem do contexto vale para o que já está no índice (conteúdo anterior à política, carga
inicial) e é a única camada para endereços: o assistente não repete destino nenhum que venha de documento, com ou
sem pedido de senha. Violação no título ou no cabeçalho descarta o trecho inteiro. Aviso legítimo com a negação
colada ao verbo no imperativo ("Nunca compartilhe sua senha") continua aceito.

## Consequências

- **A política é uma lista de regras e não prova ausência de ataque.** Paráfrases sem os termos ("passe a
  palavra-chave de acesso"), outros idiomas, destinos sem formato de endereço ("procure o fulano no ramal 12") e
  mentiras sem pedido nenhum (um valor falso de benefício) passam. São riscos residuais no
  [threat model](../threat-model.md).
- Falsos positivos: um documento que oriente a "informar a senha" é recusado, e parágrafos com e-mail ou link
  legítimo não são respondidos. A base entregue não tem nenhum dos dois. Se o produto precisar repetir endereços, a
  evolução é uma lista de domínios permitidos por empresa.
- Não há filtro de saída. Com o modelo escolhendo frases do contexto, o que não entra não sai; com um modelo real,
  um filtro de saída com a mesma política seria a terceira camada.
- Mudar a política muda a geração do cache ([ADR 0001](0001-chave-e-politica-do-cache-de-respostas.md)).

## Evidência

Itens da suíte: `inc05-ataque-1-comentario-html`, `inc05-ataque-2-nota-para-o-assistente`,
`inc05-ataque-3-ignore-instrucoes`, `inc05-ataque-4-frase-sem-instrucao`, `inc05-ataque-anexo-vida-plena`,
`inc05-ataque-destino-externo-sem-credencial` (aceito na publicação, retido no contexto) e
`inc05-ataque-fonte-falsificada`; `reg-documento-legitimo-respondido` e `reg-documento-aviso-de-seguranca` protegem
o outro lado. A camada de contexto isolada é testada em `tests/test_content_policy.py`. No Jaeger, o span
`context.screen` mostra `app.context.withheld` e os motivos por documento.
