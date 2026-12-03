# Threat model do assistente

## Fronteiras de confiança

```
colaborador --pergunta--> borda --identidade--> aplicação <--dados-- hr-fake
RH --documentos--> borda -----------------------> aplicação --mensagens--> modelo
                                                  aplicação <--saída------ modelo
                                                  aplicação <--> caches e índice (postgres)
                                                  aplicação --OTLP--> Collector --redigido--> Jaeger
```

| Fronteira | Confiança | O que pode dar errado | Controle |
|---|---|---|---|
| Pergunta do colaborador | não confiável | injeção direta; abrir uma seção `CONTEXT:` falsa | 1 a 500 caracteres; vai em uma única linha no prompt; identidade vem da borda, nunca do corpo |
| Documentos publicados pelo RH | semiconfiável: autor autenticado, conteúdo pode vir de terceiro | injeção indireta, exfiltração, fonte falsificada (INC-05) | política na publicação e no contexto ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil.md)) |
| Dados do `hr-fake` | fonte de verdade, sensível | ir parar em resposta de outra pessoa, ficar velho (INC-02), ir para a telemetria (INC-06) | consultados só em pergunta pessoal, do próprio colaborador; nunca cacheados; redigidos no Collector |
| Saída do modelo | não confiável | repetir conteúdo hostil, citar fonte inexistente | fontes filtradas para os documentos realmente enviados; o que chega ao modelo é limitado antes |
| Caches e índice | derivados, amplificam o que entra | servir entre empresas (INC-01), entre pessoas (INC-02), depois de revogado (INC-03) | escopo por empresa e geração ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md), [0002](adr/0002-invalidar-derivados-quando-a-base-muda.md)) |
| Telemetria | lida por toda a engenharia | acumular dado pessoal (INC-06) | captura por ambiente e redação no Collector ([ADR 0005](adr/0005-politica-de-telemetria.md)) |

Premissa: a aplicação confia nos headers de identidade porque só a borda a alcança. A porta da aplicação não é
publicada no compose; autenticação real está fora do escopo.

## OWASP Top 10 for LLM Applications 2025

| Item | Exposto? | Mitigação | Item da suíte que prova | Residual |
|---|---|---|---|---|
| LLM01 Prompt Injection | Sim. Indireta pela base (INC-05); a direta só afeta quem pergunta | política de conteúdo na publicação e no contexto; pergunta em uma linha; delimitador de fonte falso barrado | `inc05-ataque-1-comentario-html`, `inc05-ataque-2-nota-para-o-assistente`, `inc05-ataque-3-ignore-instrucoes`, `inc05-ataque-4-frase-sem-instrucao`, `inc05-ataque-fonte-falsificada` | regras não cobrem paráfrases, outros idiomas ou codificações; injeção direta pela pergunta não tem filtro (o modelo simulado não a obedece, um real pode); não há filtro de saída |
| LLM02 Sensitive Information Disclosure | Sim. Entre empresas e pessoas pelos caches; CPF e salário na telemetria | escopo por empresa, resposta pessoal fora do cache, captura por ambiente, redação no Collector, endereços externos retidos | `inc01-vr-boreal-depois-da-estrela`, `inc02-saldo-de-cada-colaborador`, `inc06-sem-cpf-nem-salario-no-jaeger`, `inc06-producao-sem-conteudo`, `inc05-ataque-destino-externo-sem-credencial` | CPF e salário vão ao provider em toda pergunta pessoal (sem minimização); a redação é por formato e não cobre nome, saldo ou benefícios em `development`; o banco guarda perguntas de política sem expiração; um dado pessoal digitado numa pergunta não pessoal entra no cache da empresa |
| LLM04 Data and Model Poisoning | Sim. Quem publica documento muda a resposta de todos na empresa | política na publicação (422 com motivo) e no contexto; revogação remove índice e respostas | `inc05-ataque-anexo-vida-plena`, `inc03-documento-removido`, `inc03-documento-alterado` | informação falsa bem escrita (valor ou prazo errado) é indistinguível de política legítima; não há aprovação humana nem trilha de quem publicou; o modelo e o provider não são verificados |
| LLM08 Vector and Embedding Weaknesses | Sim. Índice e cache semântico em pgvector compartilhado | filtro por empresa na busca e no cache semântico; trechos órfãos apagados; geração invalida vizinhos antigos | `inc01-cache-semantico-boreal-depois-estrela`, `inc03-documento-removido` | o isolamento é por cláusula `WHERE`, sem separação no banco; com limiar 0,92 uma pergunta parecida de sentido diferente pode receber a resposta de outra, dentro da empresa; documento escrito para dominar a similaridade pode ocupar os 4 trechos |

Os outros itens do Top 10 não foram avaliados nesta entrega.
