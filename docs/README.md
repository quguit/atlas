**PPGCI da UFRB**, a sigla significa **Pró-Reitoria de Pesquisa, Pós-Graduação, Criação e Inovação**, ou seja, é um órgão administrativo da universidade responsável por coordenar toda a política de pesquisa, pós-graduação e inovação. ([UFRB][1])

Ela é responsável por atividades como:

- gerenciamento dos Programas de Pós-Graduação;
- acompanhamento de bolsas;
- editais internos;
- iniciação científica (PIBIC/PIBITI);
- produção científica;
- inovação tecnológica;
- propriedade intelectual;
- apoio aos pesquisadores;
- acompanhamento dos programas CAPES;
- qualificação docente;
- prestação de contas de projetos. ([UFRB][1])

---

# O problema

O que normalmente existe hoje é uma mistura de:

- SIGAA
- planilhas Excel
- e-mail
- SEI
- documentos PDF

## Isso faz com que acompanhar tarefas seja bastante difícil.

# Objetivo inicial é criar um sistema parecido com Jira + Trello + SIGAA

usando essa arquitetura.

```
React
      │
FastAPI
      │
SQLAlchemy
      │
PostgreSQL
```

---

# O sistema pode ser dividido em módulos

## 1. Gestão de Demandas

Cada solicitação vira uma tarefa.

Exemplo:

```
Solicitação

↓

Análise

↓

Em andamento

↓

Aguardando documentos

↓

Concluído
```

Cada tarefa possui:

- responsável
- prioridade
- prazo
- anexos
- observações
- histórico

---

## 2. Programas de Pós-graduação

Cadastro de

- Programa
- Coordenador
- Centro
- Nota CAPES

Exemplo

```
PPG Educação

PPG Energia

PPG Comunicação

PPG Saúde
```

---

## 3. Editais

Cadastro de

- edital
- data
- período
- situação

Cada edital gera tarefas automaticamente.

Exemplo

```
Abrir edital

↓

Receber inscrições

↓

Homologar

↓

Resultado parcial

↓

Recursos

↓

Resultado final
```

---

## 4. Projetos de Pesquisa

Cadastro

- coordenador
- centro
- financiamento
- agência

Situação

```
Em andamento

Prestação de contas

Finalizado
```

---

## 5. Bolsas

Controle

- PIBIC
- PIBITI
- CAPES
- FAPESB

Cada bolsa possui

- aluno
- professor
- vigência
- pagamentos
- pendências

---

## 6. Produção Científica

Cadastrar

- artigos
- livros
- capítulos
- patentes
- eventos

---

## 7. Gestão de Documentos

Cada tarefa pode possuir documentos

```
PDF

DOCX

Planilha

Imagem
```

---

## 8. Dashboard

Exemplo

```
120 tarefas

35 pendentes

18 atrasadas

67 concluídas
```

Gráficos por

- setor
- servidor
- programa
- centro

---

# Sequencia de execução do projeto

Primeiro

DER

↓

Depois

SQLAlchemy

↓

Depois

Rules (Services)

↓

Depois

API

↓

Depois

React

---

# O DER

```
Usuario
--------
id
nome
email
senha

Setor
------
id
nome

Cargo
------
id
nome

UsuarioSetor
--------------
usuario_id
setor_id

Programa
---------
id
nome
centro
nota_capes

Projeto
--------
id
programa_id
titulo
responsavel

Tarefa
-------
id
titulo
descricao
status
prioridade
prazo
usuario_responsavel
setor
projeto

Comentario
-----------
id
tarefa_id
usuario
texto

Anexo
------
id
tarefa_id
arquivo

Historico
----------
id
tarefa_id
usuario
acao
data
```

---

# As regras de negócio

Exemplo

```python
TaskService

criar_tarefa()

atribuir_responsavel()

mover_status()

concluir()

cancelar()

adicionar_comentario()

adicionar_anexo()

listar_atrasadas()
```

Depois

```python
ProjetoService

criar()

encerrar()

listar_pendencias()
```

Depois

```python
EditalService

abrir()

homologar()

encerrar()

gerar_tarefas()
```

---

## sugestão

**Gestão de Processos da PPGCI**, onde a tarefa seria apenas uma parte do sistema. A entidade central deixaria de ser a tarefa e passaria a ser um **Processo** (como um edital, projeto de pesquisa, bolsa ou solicitação administrativa). Cada processo possuiria um fluxo próprio composto por tarefas, responsáveis, documentos, comentários e prazos.

[1]: https://www.ufrb.edu.br/ppgci/institucional/2-uncategorised/47-apresentacao-ppgci "Apresentação"
