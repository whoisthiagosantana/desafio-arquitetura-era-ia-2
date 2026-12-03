# 0001. Isolar o cache de respostas por empresa e não reaproveitar resposta pessoal

- Status: aceita
- Data: 2026-12-03
- Nível: solução

## Contexto

[INC-01](../incidents/INC-01.md): o Bruno (Boreal) recebeu a resposta da Estrela, com `origin: semantic_cache`.
[INC-02](../incidents/INC-02.md): o Carlos recebeu o saldo de férias da Ana, e a Ana continuou recebendo o saldo
antigo depois de alterado no `hr-fake`. Nos dois casos a busca de trechos estava certa; a chave do cache era só a
pergunta. Os dois caches precisam continuar existindo e economizando.

Uma resposta de política depende de: empresa, pergunta, base de conhecimento daquela empresa, modelo, instruções e
política de conteúdo. Uma resposta pessoal depende também do colaborador e do estado do sistema de RH, que muda
sem avisar a aplicação.

## Opções consideradas

1. Desligar os caches. Resolve os dois incidentes e devolve o custo; proibido pelas restrições.
2. Incluir empresa e colaborador na chave. Isola, mas a resposta pessoal continua desatualizando quando o RH muda
   o saldo; exigiria TTL (errado por até um TTL) ou aviso de mudança que o `hr-fake` não oferece.
3. Incluir um hash dos dados do colaborador na chave. Correto, mas exige consultar o RH antes do cache e guarda
   derivados de CPF e salário para economizar justamente nas perguntas menos repetidas.
4. Isolar por empresa e **não** ler nem gravar cache em pergunta sobre a própria situação.

## Decisão

Opção 4.

- Escopo de toda entrada: `tenant_id` mais uma geração `versão-da-base:impressão-digital`. A impressão digital cobre
  modelo de chat, instruções (`prompt.MANUAL`) e política de conteúdo (`content_policy.FINGERPRINT`). O cache
  semântico só procura vizinhos dentro do mesmo escopo (`app/assistant/cache.py`). O limiar 0,92 não mudou.
- Pergunta pessoal (`hr.is_personal`) pula leitura e escrita nos dois caches (`app/assistant/main.py`). Os dados do
  colaborador só entram no contexto nesse caminho, então nenhuma resposta construída com eles é gravada.
- Pergunta de política continua compartilhada entre colaboradores da mesma empresa.

## Consequências

- Toda pergunta pessoal paga uma chamada ao modelo (mais barata depois do [ADR 0003](0003-prefixo-estatico-no-prompt.md)).
- A detecção de pergunta pessoal é por palavras (`eu`, `meu`, `minha`...), como veio. Uma pergunta pessoal sem essas
  palavras não recebe os dados do colaborador: a resposta é genérica e cacheável, sem vazar dado, mas pouco útil.
- Resposta de política que dependa da data de hoje pode ser servida do cache em outro dia. O modelo simulado não
  produz esse caso; com um modelo real, a data teria de entrar na geração ou a resposta ganhar validade.
- Mudança de schema: subir com volume limpo (`docker compose down -v`).

## Evidência

Itens da suíte: `inc01-vr-boreal-depois-da-estrela`, `inc01-cache-exato-entre-empresas`,
`inc01-cache-semantico-boreal-depois-estrela`, `inc02-saldo-de-cada-colaborador`, `inc02-saldo-alterado-no-rh`,
`inc02-beneficios-pergunta-parecida`; o reaproveitamento é protegido por `reg-cache-exato-outro-colaborador` e
`reg-cache-semantico-outro-colaborador` (`origin` de cache e zero chamadas `answer` em `/admin/calls`).
No Jaeger, `cache.exact.lookup` e `cache.semantic.lookup` mostram `app.cache.eligible` e `app.cache.hit`.
