# Artigo: ATLAS Mensagens

Artigo da disciplina de Sistemas Distribuídos, no modelo da SBC (`sbc-template.sty` e `sbc.bst`).

| Arquivo | Conteúdo |
|---|---|
| `main.tex` | texto do artigo |
| `referencias.bib` | referências |
| `sbc-template.sty`, `sbc.bst` | modelo oficial da SBC |
| `resultados/` | figuras e tabelas geradas pelos experimentos |

## Colocar os resultados

Depois de rodar os experimentos (ver o README de `mensagens/`), copie as duas pastas geradas para cá:

```
experimentos/resultados/<data-hora>/figuras  →  artigo/resultados/figuras
experimentos/resultados/<data-hora>/tabelas  →  artigo/resultados/tabelas
```

Enquanto esses arquivos não existem, o PDF mostra uma marca vermelha **[PENDENTE: falta o arquivo ...]** no lugar de cada figura e tabela. Também aparecem em vermelho os trechos que ainda dependem dos números medidos. Antes da entrega final, não pode sobrar nenhuma marca **[PENDENTE]**.

## Compilar

No Overleaf: envie esta pasta inteira (como .zip) em **Novo projeto → Enviar projeto**.

Localmente, com TeX Live (pacotes `babel-portuges`, `pgf`, `algorithmicx` e `booktabs`):

```bash
latexmk -pdf main.tex
```
