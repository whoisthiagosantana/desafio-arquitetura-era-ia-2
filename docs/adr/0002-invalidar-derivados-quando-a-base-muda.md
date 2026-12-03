# 0002. Invalidar índice e respostas na mesma transação em que a base muda

- Status: aceita
- Data: 2026-12-03
- Nível: solução

## Contexto

[INC-03](../incidents/INC-03.md): depois da remoção do `auxilio-academia`, a tabela `documents` não tinha mais o
documento, mas `chunks` tinha 2 trechos dele (pergunta nova respondida com R$ 80,00) e `answer_cache` tinha a
resposta antiga (pergunta repetida). Uma versão alterada também não chegava a quem repetia a pergunta. Índice e
caches são estado derivado da base de cada empresa.

## Opções consideradas

1. TTL nos caches. A resposta revogada continua sendo servida até expirar.
2. Apagar só as respostas que citam o documento alterado. Perde respostas que passam a ser diferentes sem citá-lo
   (por exemplo, "não encontrei" sobre um assunto que acabou de ser publicado).
3. Versionar a base por empresa e apagar todos os derivados daquela empresa a cada mudança.

## Decisão

Opção 3 (`app/assistant/knowledge.py`).

- `knowledge_versions` guarda um contador por empresa. Toda mudança em documento ou em índice avança o contador e
  apaga os dois caches da empresa, **na mesma transação** da mudança.
- A versão entra no escopo do cache ([ADR 0001](0001-chave-e-politica-do-cache-de-respostas.md)) e é lida antes da
  busca: uma resposta calculada enquanto a base mudava fica gravada na geração antiga e nunca é servida.
- Remover um documento apaga o documento e os trechos dele sem depender do provider.
- `reindex` é idempotente: primeiro apaga todo trecho cujo documento não existe mais ou mudou de conteúdo, depois
  calcula embeddings só do que falta. Republicar o mesmo conteúdo não muda a versão nem apaga caches.

## Consequências

- Uma publicação invalida o cache inteiro da empresa; as próximas perguntas voltam a pagar o modelo. As outras
  empresas não são afetadas. Publicações são raras comparadas a perguntas.
- Se o embedding falhar durante uma atualização, o documento fica fora do índice até a próxima reindexação (falta
  conteúdo, mas não sobra conteúdo velho). O RH recebe erro e republica.

## Evidência

Itens da suíte: `inc03-documento-removido` (pergunta já feita e pergunta nova) e `inc03-documento-alterado`.
No Jaeger, `retrieval.search` mostra `app.knowledge.version` e `app.retrieval.documents`.
