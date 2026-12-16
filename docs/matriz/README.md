# Matriz de rastreabilidade

`matriz-de-rastreabilidade.csv` liga cada requisito das specs (`docs/especificacoes`) ao caso de teste, ao resultado e à evidência. Mesmo formato das matrizes do QA.

- Cada CA da spec tem um teste `test_CAxx` em `servicos/*/tests/test_conformidade.py`.
- As linhas E2E vêm do `servicos/integracao-kit/teste_e2e_aws.py` rodado na AWS pelo domínio.
- Os logs ficam em `evidencias/`.
- Versão atual: pytest em 16/12/2026 no commit `9cf678c` (80/80 e 130/130) com a spec de Produtos v2.9, que inclui a regra de produto duplicado; E2E na AWS e consulta ao Mercado de 16/12/2026 no commit `c722ef5` (18/18, 20/20 e 6/6).

Para gerar de novo, rode o pytest de cada serviço com `--junitxml` e depois:

```
python docs/matriz/gerar_matriz.py --junit-produtos junit-produtos.xml --junit-fornecimentos junit-fornecimentos.xml --commit <commit> --data <AAAA-MM-DD>
```

Se o E2E na AWS rodou em outro dia ou commit, passe também `--commit-aws` e `--data-aws`.
