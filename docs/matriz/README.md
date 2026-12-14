# Matriz de rastreabilidade

`matriz-de-rastreabilidade.csv` liga cada requisito das specs (`docs/especificacoes`) ao caso de teste, ao resultado e à evidência. Mesmo formato das matrizes do QA.

- Cada CA da spec tem um teste `test_CAxx` em `servicos/*/tests/test_conformidade.py`.
- As linhas E2E vêm do `servicos/integracao-kit/teste_e2e_aws.py` rodado na AWS pelo domínio.
- Os logs ficam em `evidencias/`.

Para gerar de novo, rode o pytest de cada serviço com `--junitxml` e depois:

```
python docs/matriz/gerar_matriz.py --junit-produtos junit-produtos.xml --junit-fornecimentos junit-fornecimentos.xml --commit <commit> --data <AAAA-MM-DD>
```
