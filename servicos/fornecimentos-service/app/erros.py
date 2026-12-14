"""Catálogo centralizado de erros RFC 7807, exceções e mensagens amigáveis.

Este arquivo é idêntico em produtos-service e fornecimentos-service e usa apenas
biblioteca padrão para preservar o isolamento de dependências verificado em CA-26.
"""

TITULOS = {
    "TOKEN_AUSENTE": "Não Autenticado",
    "TOKEN_INVALIDO": "Token Inválido",
    "TOKEN_EXPIRADO": "Token Expirado",
    "PERFIL_NAO_PERMITIDO": "Acesso Negado",
    "CONTEXTO_NAO_SELECIONADO": "Contexto Não Selecionado",
    "CONTEXTO_DE_GRUPO_NAO_PERMITIDO": "Contexto de Grupo Não Permitido",
    "PRODUTO_DE_OUTRA_EMPRESA": "Produto de Outra Empresa",
    "FORNECIMENTO_DE_OUTRA_EMPRESA": "Fornecimento de Outra Empresa",
    "PRODUTO_COM_MOVIMENTACAO": "Produto com Movimentação",
    "PRODUTO_DUPLICADO": "Produto Duplicado",
    "PRODUTO_NAO_ENCONTRADO": "Produto Não Encontrado",
    "FORNECIMENTO_NAO_ENCONTRADO": "Fornecimento Não Encontrado",
    "ROTA_NAO_ENCONTRADA": "Rota Não Encontrada",
    "METODO_NAO_PERMITIDO": "Método Não Permitido",
    "DADOS_INVALIDOS": "Dados Inválidos",
    "PRODUTO_INEXISTENTE": "Produto Inexistente",
    "PAGINACAO_INVALIDA": "Paginação Inválida",
    "ERRO_INTERNO": "Erro Interno",
    "DEPENDENCIA_INDISPONIVEL": "Dependência Indisponível",
    "EMPRESA_SEM_ENDERECO": "Empresa sem Endereço",
    "EMPRESA_NAO_CADASTRADA": "Empresa Não Cadastrada",
    "CADASTRO_INDISPONIVEL": "Cadastro Indisponível",
}

MENSAGENS_PADRAO = {
    "TOKEN_AUSENTE": "Você não está autenticado. Faça login novamente antes de continuar.",
    "TOKEN_INVALIDO": "Sua sessão está inválida ou com assinatura recusada. Faça login novamente.",
    "TOKEN_EXPIRADO": "Sua sessão expirou. Faça login novamente para continuar.",
    "PERFIL_NAO_PERMITIDO": "Seu perfil atual não tem permissão para realizar esta operação.",
    "CONTEXTO_NAO_SELECIONADO": "Nenhuma empresa e papel foram selecionados na sessão. Escolha um contexto antes de continuar.",
    "CONTEXTO_DE_GRUPO_NAO_PERMITIDO": "Esta operação exige atuar em nome de uma única empresa. Troque para o escopo individual da empresa.",
    "PRODUTO_DE_OUTRA_EMPRESA": "Este produto pertence a outra empresa e não pode ser modificado aqui.",
    "FORNECIMENTO_DE_OUTRA_EMPRESA": "Esta oferta pertence a outra empresa. Apenas o fornecedor dono pode alterá-la ou encerrá-la.",
    "PRODUTO_COM_MOVIMENTACAO": "Este produto já tem oferta, pedido, demanda ou negociação vinculada e não pode ser alterado nem excluído.",
    "PRODUTO_DUPLICADO": "Já existe um produto cadastrado com esse mesmo nome nesta categoria. Use o produto existente ou cadastre com outro nome ou categoria.",
    "PRODUTO_NAO_ENCONTRADO": "O produto informado não foi encontrado no catálogo. Atualize a lista e tente novamente.",
    "FORNECIMENTO_NAO_ENCONTRADO": "A oferta informada não foi encontrada ou já foi removida. Atualize a lista e tente novamente.",
    "ROTA_NAO_ENCONTRADA": "O endereço solicitado não existe neste serviço.",
    "METODO_NAO_PERMITIDO": "Esta operação HTTP não é suportada neste endereço.",
    "DADOS_INVALIDOS": "Alguns dados enviados são inválidos ou estão fora do padrão esperado. Revise os campos e tente novamente.",
    "PRODUTO_INEXISTENTE": "O produto escolhido ainda não chegou ao serviço de Fornecimentos ou foi excluído. Atualize a tela e tente novamente.",
    "PAGINACAO_INVALIDA": "Os parâmetros de paginação são inválidos (page >= 1 e size entre 1 e 100).",
    "ERRO_INTERNO": "Ocorreu uma falha inesperada no servidor ao processar sua solicitação. Tente novamente em instantes ou informe o correlationId ao suporte.",
    "DEPENDENCIA_INDISPONIVEL": "O banco de dados, barramento de eventos ou serviço de autenticação está temporariamente indisponível. Tente novamente em instantes.",
    "EMPRESA_SEM_ENDERECO": "Sua empresa ainda não tem cidade e UF de origem cadastradas. Informe a origem para concluir o cadastro da oferta.",
    "EMPRESA_NAO_CADASTRADA": "Sua empresa ainda não foi sincronizada no cadastro compartilhado. Aguarde alguns instantes após o cadastro no Identity e tente novamente.",
    "CADASTRO_INDISPONIVEL": "As tabelas necessárias ainda não estão disponíveis no banco de dados. Tente novamente após concluir as migrações.",
}


def mensagem_amigavel(codigo: str, detalhe: str | None = None) -> str:
    """Retorna o detalhe informado ou a explicação amigável padrão para o código."""
    if isinstance(detalhe, str) and detalhe.strip():
        return detalhe.strip()
    return MENSAGENS_PADRAO.get(codigo, MENSAGENS_PADRAO["ERRO_INTERNO"])


class ErroApi(Exception):
    """Erro de negócio ou infraestrutura convertido em resposta RFC 7807."""

    def __init__(self, status: int, codigo: str, detalhe: str | None = None):
        mensagem = mensagem_amigavel(codigo, detalhe)
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo
        self.detalhe = mensagem
