// Mapa completo de tratamento amigável de erros RFC 7807 e exceções de rede para o Portal B2B (UI-UX).
// Compatível com projeto-final/public/js/logic.js (ERROS_RFC7807 / mensagemErroApi).

export function codigoProblema(data) {
  if (!data || typeof data !== 'object') return '';
  if (data.codigo) return String(data.codigo);
  if (data.code) return String(data.code);
  if (typeof data.type === 'string' && data.type !== 'about:blank') {
    const seg = data.type.split(/[/:]/).pop();
    if (seg) return seg.toUpperCase().replace(/-/g, '_');
  }
  return '';
}

export const ERROS_RFC7807 = {
  // Produtos
  PRODUTO_DUPLICADO: 'Já existe um produto cadastrado com esse mesmo nome nesta categoria. Use o produto existente no catálogo ou escolha outro nome ou categoria.',
  PRODUTO_COM_MOVIMENTACAO: 'Este produto já possui oferta, pedido, demanda ou negociação vinculada e não pode ser alterado nem excluído.',
  PRODUTO_DE_OUTRA_EMPRESA: 'Este produto pertence a outra empresa e não pode ser modificado aqui.',
  PRODUTO_NAO_ENCONTRADO: 'Produto não encontrado no catálogo. Atualize a lista e tente novamente.',
  PRODUTO_INEXISTENTE: 'O produto selecionado não existe mais no catálogo ou ainda não sincronizou com Fornecimentos. Atualize a lista e tente novamente.',

  // Fornecimentos
  FORNECIMENTO_NAO_ENCONTRADO: 'Esta oferta não foi encontrada ou já foi removida. Atualize a lista e tente novamente.',
  FORNECIMENTO_DE_OUTRA_EMPRESA: 'Apenas o fornecedor dono da oferta pode alterá-la ou encerrá-la.',
  EMPRESA_NAO_CADASTRADA: 'Sua empresa ainda não foi sincronizada no cadastro compartilhado para criar ofertas. Aguarde alguns instantes após o cadastro no Identity ou contate o suporte.',
  EMPRESA_SEM_ENDERECO: 'Sua empresa ainda não possui cidade e UF de origem cadastradas. Informe a origem para concluir a oferta.',
  CADASTRO_INDISPONIVEL: 'O banco de dados ainda não está preparado para esta operação. Tente novamente em instantes.',

  // Autenticação e permissões
  TOKEN_AUSENTE: 'Você não está autenticado. Faça login novamente para continuar.',
  TOKEN_INVALIDO: 'Sua sessão expirou ou é inválida. Saia e entre novamente para continuar.',
  TOKEN_EXPIRADO: 'Sua sessão expirou. Faça login novamente para continuar.',
  'ERR-AUTH-002': 'Sua sessão expirou ou é inválida. Saia e entre novamente para continuar.',
  CONTEXTO_NAO_SELECIONADO: 'Nenhuma empresa e perfil foram selecionados nesta sessão. Escolha um contexto antes de continuar.',
  CONTEXTO_DE_GRUPO_NAO_PERMITIDO: 'Esta ação exige uma única empresa ativa. Troque do modo de grupo econômico para uma empresa específica no menu da conta.',
  PERFIL_NAO_PERMITIDO: 'Seu perfil atual (ex.: Comprador, Fornecedor ou Transportadora) não tem permissão para executar esta operação.',

  // Validação e infraestrutura
  DADOS_INVALIDOS: 'Os dados preenchidos são inválidos ou estão fora dos limites aceitos. Revise os campos e tente novamente.',
  PAGINACAO_INVALIDA: 'Parâmetros de paginação inválidos na consulta. Volte para a página 1 e tente novamente.',
  ROTA_NAO_ENCONTRADA: 'O endereço solicitado não foi encontrado no serviço.',
  METODO_NAO_PERMITIDO: 'Operação não suportada para este recurso.',
  DEPENDENCIA_INDISPONIVEL: 'Um serviço de apoio (banco de dados, Kafka ou autenticação) está temporariamente indisponível. Tente novamente em instantes.',
  ERRO_INTERNO: 'Ocorreu uma falha inesperada no servidor ao processar a operação. Tente novamente em instantes ou informe o correlationId ao suporte.',
};

export function mensagemErroApi(status, data, servico = 'o serviço') {
  const codigo = codigoProblema(data);
  if (status === 401 || codigo === 'TOKEN_INVALIDO' || codigo === 'TOKEN_EXPIRADO' || codigo === 'ERR-AUTH-002') {
    return ERROS_RFC7807[codigo] || ERROS_RFC7807.TOKEN_INVALIDO;
  }
  if (data?.detail && (status === 409 || status === 422 || status === 404)) {
    return data.detail;
  }
  if (codigo && ERROS_RFC7807[codigo]) return ERROS_RFC7807[codigo];
  if (status === 403) return ERROS_RFC7807.PERFIL_NAO_PERMITIDO;
  if (status === 404) return data?.detail || 'Registro não encontrado. Atualize a lista e tente novamente.';
  if (status === 409) return data?.detail || 'Esta operação entrou em conflito com o estado atual dos dados. Atualize a tela e tente novamente.';
  if (status === 422) {
    if (Array.isArray(data?.errors) && data.errors.length) {
      return data.errors.map((e) => e.mensagem || e.message || e.detail).filter(Boolean).join(' ') || ERROS_RFC7807.DADOS_INVALIDOS;
    }
    return data?.detail || ERROS_RFC7807.DADOS_INVALIDOS;
  }
  if (status === 429) return 'Muitas requisições em sequência. Aguarde alguns segundos antes de tentar novamente.';
  if (status === 503 || status === 502 || status === 0) return `${servico} está temporariamente indisponível. Tente novamente em instantes.`;
  return data?.detail || `Não foi possível concluir a operação em ${servico}. Tente novamente em instantes.`;
}

export function tratarExcecaoTela(erro, servico = 'o serviço') {
  if (!erro) return ERROS_RFC7807.ERRO_INTERNO;
  if (erro.name === 'AbortError' || erro.name === 'TimeoutError') {
    return `A resposta de ${servico} demorou mais que o esperado. Tente novamente em instantes.`;
  }
  if (typeof erro.status === 'number') {
    return mensagemErroApi(erro.status, erro.body || erro.data || erro, servico);
  }
  return `Não foi possível conectar com ${servico}. Verifique sua conexão e tente novamente.`;
}
