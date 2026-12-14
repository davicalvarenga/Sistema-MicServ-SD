# Tratamento de Erros e Mensagens Amigáveis

Centralização dos códigos RFC 7807 e exceções nos serviços **Produtos** e **Fornecimentos** (`app/erros.py` + `adaptadores/postgres.py`) e referência para o front-end ([`servicos/integracao-kit/erros-ui-ux.js`](../servicos/integracao-kit/erros-ui-ux.js)).

| Código (`codigo`) | HTTP | Quando ocorre | Mensagem amigável padrão |
|---|---:|---|---|
| `PRODUTO_DUPLICADO` | 409 | Cadastro ou edição com mesmo nome normalizado na mesma categoria (`POST` / `PUT` ou `UniqueViolation` no banco) | Já existe um produto cadastrado com esse mesmo nome nesta categoria. Use o produto existente ou cadastre com outro nome ou categoria. |
| `PRODUTO_COM_MOVIMENTACAO` | 409 | Tentativa de alterar ou excluir produto com oferta, pedido, demanda ou negociação vinculada | Este produto já tem oferta, pedido, demanda ou negociação vinculada e não pode ser alterado nem excluído. |
| `PRODUTO_DE_OUTRA_EMPRESA` | 403 | Alteração/exclusão em produto de outra empresa quando restrito | Este produto pertence a outra empresa e não pode ser modificado aqui. |
| `PRODUTO_NAO_ENCONTRADO` | 404 | Consulta, edição ou exclusão com ID inexistente ou não-UUID | O produto informado não foi encontrado no catálogo. Atualize a lista e tente novamente. |
| `PRODUTO_INEXISTENTE` | 422 | Oferta criada para produto desconhecido ou já excluído | O produto escolhido ainda não chegou ao serviço de Fornecimentos ou foi excluído. Atualize a tela e tente novamente. |
| `FORNECIMENTO_NAO_ENCONTRADO` | 404 | Consulta ou alteração de oferta inexistente | A oferta informada não foi encontrada ou já foi removida. Atualize a lista e tente novamente. |
| `FORNECIMENTO_DE_OUTRA_EMPRESA` | 403 | `PATCH` em oferta pertencente a outro fornecedor | Esta oferta pertence a outra empresa. Apenas o fornecedor dono pode alterá-la ou encerrá-la. |
| `EMPRESA_NAO_CADASTRADA` | 422 | Oferta criada antes de a empresa existir em `public.empresa` | Sua empresa ainda não foi sincronizada no cadastro compartilhado. Aguarde alguns instantes após o cadastro no Identity e tente novamente. |
| `EMPRESA_SEM_ENDERECO` | 422 | Primeira oferta de empresa sem endereço principal com cidade e UF e sem `origem` no corpo | Sua empresa ainda não tem cidade e UF de origem cadastradas. Informe a origem para concluir o cadastro da oferta. |
| `DADOS_INVALIDOS` | 422 | JSON inválido, campo fora do formato/lista ou limite de coluna/check no Postgres (`StringDataRightTruncation`, `NumericValueOutOfRange`, `CheckViolation`) | Alguns dados enviados são inválidos ou estão fora do padrão esperado (a API detalha exatamente qual campo falhou). |
| `PAGINACAO_INVALIDA` | 422 | `page < 1` ou `size` fora de `1..100` | Os parâmetros de paginação são inválidos (`page >= 1` e `size` entre 1 e 100). |
| `TOKEN_AUSENTE` / `TOKEN_INVALIDO` / `TOKEN_EXPIRADO` | 401 | Sem `Bearer`, assinatura/emissor/audiência inválidos ou expirado | Mensagem orientando o usuário a fazer login novamente. |
| `CONTEXTO_NAO_SELECIONADO` | 403 | Token pré `switch-context` sem empresa/papel | Nenhuma empresa e papel foram selecionados na sessão. |
| `CONTEXTO_DE_GRUPO_NAO_PERMITIDO` | 403 | Escrita usando visão `MACRO_GROUP` | Trocar para o escopo individual da empresa. |
| `PERFIL_NAO_PERMITIDO` | 403 | Escopo sem permissão na rota (ex.: `BUYER` tentando criar oferta, `CARRIER` criando produto) | Seu perfil atual não tem permissão para realizar esta operação. |
| `CADASTRO_INDISPONIVEL` | 503 | Schema/tabela/permissão ausente no Postgres (`UndefinedTable`, `InvalidSchemaName`, `InsufficientPrivilege`) | As tabelas necessárias ainda não estão disponíveis no banco de dados. |
| `DEPENDENCIA_INDISPONIVEL` | 503 | Banco (`OperationalError`/`InterfaceError`), Kafka ou JWKS fora do ar | Serviço de apoio temporariamente indisponível; tentar novamente em instantes. |
| `ERRO_INTERNO` | 500 | Falha inesperada não mapeada | Falha inesperada no servidor, com `correlationId` para rastreio. |
