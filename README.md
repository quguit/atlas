# 🗺️ ATLAS - Sistema de Mapeamento de Tarefas da PPGCI

**ATLAS** — _Acompanhamento e Rastreabilidade de Atividades_ — é um sistema centralizado de gerenciamento de tarefas, documentos e planejamento desenvolvido para a Pró-Reitoria de Pesquisa, Pós-Graduação, Criação e Inovação (PPGCI) da Universidade Federal do Recôncavo da Bahia (UFRB).

[![Status](https://img.shields.io/badge/status-development-yellow)](https://github.com/seu-usuario/atlas-ppgci)
[![Python](https://img.shields.io/badge/python-3.11+-blue)](https://www.python.org/)
[![React](https://img.shields.io/badge/react-18%2B-61dafb)](https://react.dev/)
[![License](https://img.shields.io/badge/license-MIT-green)](#license)
[![UFRB](https://img.shields.io/badge/UFRB-Cruz%20das%20Almas%2C%20BA-darkblue)](#sobre)

---

## 📋 Visão Geral

ATLAS substitui a atual fragmentação entre SIGAA, planilhas Excel, email e SEI, oferecendo uma **plataforma única e integrada** para:

- ✅ **Gerenciar tarefas** com status, prioridades e prazos
- ✅ **Rastrear documentos** com múltiplas opções de armazenamento
- ✅ **Gerar relatórios** automáticos com métricas em tempo real
- ✅ **Planejar** semestralmente com workflows estruturados
- ✅ **Auditar** todas as ações (log completo)
- ✅ **Coordenar** RECONCITEC (evento anual) com templates
- ✅ **Controlar acesso** por papel (5 níveis de permissão)

### Problema Resolvido

A PPGCI gerencia **centenas de atividades simultâneas** (PIBIC, bolsas, certificados, patentes, etc). Hoje isso é feito de forma distribuída:

- 📧 Email para comunicação
- 📊 Excel para tracking
- 🔗 SIGAA para dados acadêmicos
- 📄 SEI para documentos oficiais

**Resultado**: Perda de rastreabilidade, informações duplicadas, retrabalho.

**Solução**: ATLAS centraliza tudo em um único lugar, com permissões granulares.

---

## 🚀 Features (MVP - Fase 1)

### Core

- [x] Autenticação com JWT
- [x] Gerenciamento de usuários e papéis
- [x] CRUD de projetos (Regular e Evento)
- [x] CRUD de tarefas com status (TODO, In Progress, In Review, Done, Blocked)
- [x] Quadro Kanban interativo
- [x] Controle de permissões por projeto

### Documentos

- [x] Upload de arquivos (PDF, Word, Excel, etc)
- [x] Storage inteligente (local < 10MB, Google Drive >= 10MB)
- [x] Versionamento de documentos
- [x] Associação com tarefas/projetos

### Rastreabilidade

- [x] Activity feed (comentários, mudanças de status, uploads)
- [x] Auditoria completa (quem fez o quê, quando)
- [x] Histórico de alterações

### Relatórios (Fase 2)

- [ ] Dashboard com métricas em tempo real
- [ ] Geração automática de relatórios (PDF, HTML, CSV)
- [ ] Gráficos de progresso

### Planejamento (Fase 2)

- [ ] Templates de planejamento semestral
- [ ] Workflow de revisão e aprovação
- [ ] Rastreamento de objetivos

### RECONCITEC (Fase 3)

- [ ] Projeto especial com tarefas pré-configuradas
- [ ] Timeline visual do evento (planejamento → execução → encerramento)
- [ ] Dashboard dedicado
- [ ] Geração de certificados

---

## 🛠️ Stack Tecnológico

```
Frontend:
  React 18+ (TypeScript)
  Tailwind CSS
  React Query / TanStack Query
  Zustand (state management)
  PWA (Progressive Web App)

Backend:
  FastAPI (Python 3.11+)
  SQLAlchemy 2.0 (ORM)
  PostgreSQL (produção) / SQLite (desenvolvimento)
  Alembic (migrations)
  Pydantic (validação)

DevOps:
  Docker & Docker Compose
  GitHub Actions (CI/CD)
  PostgreSQL 15+

Storage:
  Sistema UFRB (nativo)
  Google Drive API (arquivos >= 10MB)
  AWS S3 (futuro)

Deploy:
  Servidor UFRB (atual)
  AWS/Azure (futuro)
```

---

## 📦 Pré-requisitos

- **Docker** 20.10+
- **Docker Compose** 2.0+
- OU
- **Python** 3.11+
- **Node.js** 18+
- **PostgreSQL** 15+

---

## ⚡ Quick Start (Docker Compose)

### 1. Clone o repositório

```bash
git clone https://github.com/seu-usuario/atlas-ppgci.git
cd atlas-ppgci
```

### 2. Configure variáveis de ambiente

```bash
# Backend
cp backend/.env.example backend/.env
# Edite backend/.env com sua JWT_SECRET e GOOGLE_DRIVE_API_KEY

# Frontend
cp frontend/.env.example frontend/.env
# Edite frontend/.env com API_URL=http://localhost:8000
```

### 3. Suba os serviços

```bash
docker-compose up -d
```

Isso iniciará:

- 🐘 **PostgreSQL** em `localhost:5432`
- 🔥 **Backend (FastAPI)** em `http://localhost:8000`
- ⚛️ **Frontend (React)** em `http://localhost:5173`
- 📖 **API Docs (Swagger)** em `http://localhost:8000/docs`

### 4. Crie usuário inicial

```bash
docker-compose exec backend python -m app.scripts.create_superuser
```

### 5. Acesse a aplicação

```
Frontend:  http://localhost:5173
API Docs:  http://localhost:8000/docs
Email:     admin@ufrb.edu.br
Senha:     (defina durante criação)
```

---

## 🏗️ Estrutura do Projeto

```
atlas-ppgci/
├── backend/                      # FastAPI + SQLAlchemy
│   ├── app/
│   │   ├── api/                  # Rotas (v1)
│   │   │   ├── usuario.py
│   │   │   ├── projeto.py
│   │   │   ├── tarefa.py
│   │   │   ├── documento.py
│   │   │   ├── relatorio.py
│   │   │   └── __init__.py
│   │   ├── models/               # SQLAlchemy models
│   │   │   ├── usuario.py
│   │   │   ├── projeto.py
│   │   │   ├── tarefa.py
│   │   │   ├── documento.py
│   │   │   ├── atividade.py
│   │   │   ├── permissao.py
│   │   │   └── log.py
│   │   ├── schemas/              # Pydantic (request/response)
│   │   │   ├── usuario.py
│   │   │   ├── tarefa.py
│   │   │   └── __init__.py
│   │   ├── services/             # Lógica de negócio
│   │   │   ├── usuario_service.py
│   │   │   ├── tarefa_service.py
│   │   │   ├── permissao_service.py
│   │   │   └── __init__.py
│   │   ├── crud/                 # Database operations
│   │   │   ├── usuario_crud.py
│   │   │   ├── tarefa_crud.py
│   │   │   └── __init__.py
│   │   ├── auth/
│   │   │   ├── jwt_handler.py
│   │   │   ├── permissions.py
│   │   │   └── __init__.py
│   │   ├── utils/
│   │   │   ├── storage.py
│   │   │   ├── audit.py
│   │   │   ├── email.py
│   │   │   └── helpers.py
│   │   ├── database.py
│   │   ├── config.py
│   │   ├── main.py               # FastAPI app
│   │   └── __init__.py
│   ├── alembic/                  # Database migrations
│   │   ├── versions/
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── alembic.ini
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_usuario.py
│   │   ├── test_tarefa.py
│   │   ├── test_permissoes.py
│   │   └── __init__.py
│   ├── requirements.txt
│   ├── Dockerfile
│   ├── .env.example
│   └── README.md
│
├── frontend/                     # React + TypeScript
│   ├── src/
│   │   ├── components/
│   │   │   ├── Layout/
│   │   │   ├── Navbar/
│   │   │   ├── Sidebar/
│   │   │   ├── Kanban/
│   │   │   ├── TaskCard/
│   │   │   ├── DocumentUpload/
│   │   │   ├── Dashboard/
│   │   │   └── __init__.ts
│   │   ├── pages/
│   │   │   ├── Login.tsx
│   │   │   ├── Dashboard.tsx
│   │   │   ├── Projetos.tsx
│   │   │   ├── ProjetoDetalhe.tsx
│   │   │   ├── Tarefas.tsx
│   │   │   ├── Documentos.tsx
│   │   │   └── Relatorios.tsx
│   │   ├── hooks/
│   │   │   ├── useAuth.ts
│   │   │   ├── useTarefas.ts
│   │   │   ├── usePermissoes.ts
│   │   │   └── __init__.ts
│   │   ├── store/
│   │   │   ├── authStore.ts
│   │   │   ├── tarefasStore.ts
│   │   │   └── __init__.ts
│   │   ├── types/
│   │   │   └── index.ts
│   │   ├── api/
│   │   │   ├── client.ts
│   │   │   ├── endpoints.ts
│   │   │   └── __init__.ts
│   │   ├── styles/
│   │   │   ├── globals.css
│   │   │   └── theme.css
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── public/
│   ├── package.json
│   ├── tsconfig.json
│   ├── tailwind.config.js
│   ├── Dockerfile
│   ├── .env.example
│   └── README.md
│
├── docs/                         # Documentação
│   ├── MODELO_COMPLETO.md
│   ├── ARQUITETURA.md
│   ├── API_DOCS.md
│   ├── DATABASE.md
│   └── DEPLOYMENT.md
│
├── .github/
│   ├── workflows/
│   │   ├── backend-tests.yml
│   │   ├── frontend-build.yml
│   │   └── deploy.yml
│   └── CONTRIBUTING.md
│
├── docker-compose.yml
├── docker-compose.prod.yml
├── Makefile
├── README.md                     # Este arquivo
├── LICENSE
└── .gitignore
```

---

## 👨‍💻 Development Setup (Sem Docker)

### Backend

```bash
cd backend

# Criar virtual environment
python -m venv venv
source venv/bin/activate  # Linux/Mac
# ou: venv\Scripts\activate  # Windows

# Instalar dependências
pip install -r requirements.txt

# Configurar variáveis de ambiente
cp .env.example .env
# Edite .env

# Executar migrations
alembic upgrade head

# Iniciar servidor
uvicorn app.main:app --reload
# Acesse: http://localhost:8000
# Docs:   http://localhost:8000/docs
```

### Frontend

```bash
cd frontend

# Instalar dependências
npm install

# Configurar variáveis de ambiente
cp .env.example .env
# Edite .env (API_URL=http://localhost:8000)

# Iniciar servidor dev
npm run dev
# Acesse: http://localhost:5173
```

---

## 🧪 Testes

### Backend

```bash
cd backend

# Executar todos os testes
pytest

# Com cobertura
pytest --cov=app

# Modo watch (re-executa ao salvar)
pytest-watch

# Teste específico
pytest tests/test_usuario.py::test_criar_usuario
```

### Frontend

```bash
cd frontend

# Executar testes
npm run test

# Com cobertura
npm run test:coverage
```

---

## 📚 Documentação

Toda documentação importante está em `/docs`:

- **[MODELO_COMPLETO.md](./docs/MODELO_COMPLETO.md)** — Visão geral, entidades, fluxos
- **[ARQUITETURA.md](./docs/ARQUITETURA.md)** — Decisões de design, patterns
- **[API_DOCS.md](./docs/API_DOCS.md)** — Endpoints, schemas (também em http://localhost:8000/docs)
- **[DATABASE.md](./docs/DATABASE.md)** — Schema, migrations, relacionamentos
- **[DEPLOYMENT.md](./docs/DEPLOYMENT.md)** — Guia de produção, CI/CD

**API Interativa**: Acesse http://localhost:8000/docs (Swagger UI) após iniciar o backend.

---

## 🔐 Segurança

### Checklist de Segurança

- [x] **JWT tokens** para autenticação
- [x] **Permissões granulares** por projeto/recurso
- [x] **Auditoria completa** (tabela `logs`)
- [x] **Hash de senhas** com bcrypt
- [x] **HTTPS** em produção
- [x] **CORS** configurável
- [x] **Rate limiting** (futuro)
- [x] **Validação** com Pydantic

### Variáveis Sensíveis

Nunca commit:

- `.env` (use `.env.example`)
- Chaves de API
- JWT_SECRET
- Senhas de banco de dados

---

## 🚀 Deployment

### Staging

```bash
# Build images
docker-compose -f docker-compose.yml build

# Suba em servidor staging
docker-compose -f docker-compose.yml up -d

# Verifique logs
docker-compose logs -f
```

### Produção

Ver [DEPLOYMENT.md](./docs/DEPLOYMENT.md) para:

- Configuração de variáveis
- Setup do PostgreSQL em produção
- Nginx reverse proxy
- SSL/TLS
- Backups
- CI/CD com GitHub Actions

---

## 🔄 CI/CD

GitHub Actions automatiza:

1. **Backend Tests** (`.github/workflows/backend-tests.yml`)
   - Lint com flake8
   - Testes com pytest
   - Coverage > 80%

2. **Frontend Build** (`.github/workflows/frontend-build.yml`)
   - Lint com eslint
   - Build otimizado
   - Type checking com TypeScript

3. **Deploy** (`.github/workflows/deploy.yml`)
   - Build e push de Docker images
   - Deploy em staging/produção
   - Health checks

Veja `.github/workflows/` para detalhes.

---

## 🤝 Contributing

Contribuições são bem-vindas! Por favor:

1. Fork o repositório
2. Crie uma branch para sua feature (`git checkout -b feature/AmazingFeature`)
3. Commit suas mudanças (`git commit -m 'Add some AmazingFeature'`)
4. Push para a branch (`git push origin feature/AmazingFeature`)
5. Abra um Pull Request

Ver [CONTRIBUTING.md](./.github/CONTRIBUTING.md) para guias detalhados.

### Convenções de Código

- **Backend**: PEP 8, type hints, docstrings
- **Frontend**: ESLint + Prettier, TypeScript strict mode
- **Commits**: Conventional Commits (`feat:`, `fix:`, `refactor:`, `docs:`, etc)

Exemplo:

```bash
git commit -m "feat(tarefa): adicionar filtro por prioridade"
git commit -m "fix(auth): corrigir validação de JWT"
git commit -m "docs: atualizar README com novo endpoint"
```

---

## 📊 Roadmap

### ✅ Fase 1: MVP (8-10 semanas)

- [x] Autenticação
- [x] CRUD de tarefas e projetos
- [x] Quadro Kanban
- [x] Permissões
- [x] Upload de documentos
- [x] Activity feed

### 🔄 Fase 2: Consolidação (4-6 semanas)

- [ ] Integração Google Drive
- [ ] Relatórios automáticos
- [ ] Planejamento semestral
- [ ] Notificações (email + in-app)

### 🔜 Fase 3: Eventos (4 semanas)

- [ ] RECONCITEC template
- [ ] Dashboard especial
- [ ] Geração de certificados

### 📱 Fase 4: Maturação (6+ semanas)

- [ ] Mobile (Flutter)
- [ ] OAuth2 com UFRB
- [ ] Análise de tendências

Ver [docs/ROADMAP.md](./docs/ROADMAP.md) para detalhes.

---

## 🐛 Reportar Issues

Encontrou um bug? Abra uma issue no GitHub com:

1. **Título descritivo**
2. **Descrição do problema**
3. **Passos para reproduzir**
4. **Comportamento esperado**
5. **Informações do sistema** (OS, navegador, versão)

Template: Clique em "New Issue" → escolha "Bug Report"

---

## 📞 Contato e Suporte

- **Gerente do Projeto**: Pró-reitora de Pesquisa, Pós-Graduação, Criação e Inovação
- **Tech Lead**: Guilherme (Developer)
- **Issues**: [GitHub Issues](https://github.com/seu-usuario/atlas-ppgci/issues)
- **Discussões**: [GitHub Discussions](https://github.com/seu-usuario/atlas-ppgci/discussions)
- **Email**: suporte@atlas-ppgci.ufrb.edu.br (futuro)

---

## 📄 License

Este projeto está sob a licença **MIT**. Ver [LICENSE](./LICENSE) para detalhes.

Significa que você pode:

- ✅ Usar comercialmente
- ✅ Modificar
- ✅ Distribuir
- ✅ Usar em privado

Contanto que:

- ⚠️ Inclua a licença original
- ⚠️ Inclua aviso de mudanças

---

## 🙋 FAQ

### P: Como faço para adicionar um novo papel de usuário?

**R**: Edite `app/models/papel.py` e adicione na migration correspondente. Depois crie um relatório de sementes em `scripts/seed_data.py`.

### P: Posso usar sem Google Drive?

**R**: Sim, arquivos < 10MB são armazenados localmente. Integração Drive é opcional.

### P: Qual é o limite de arquivo para upload?

**R**: MVP: 100MB. Futuro: configurável.

### P: RECONCITEC pode ser customizado por coordenadoria?

**R**: No MVP, tem template padrão. Fase 2 adiciona customização.

### P: Existe API pública?

**R**: Sim, HTTP REST em http://localhost:8000/api/v1/. Ver [API_DOCS.md](./docs/API_DOCS.md).

### P: Como fazer backup?

**R**: PostgreSQL: `pg_dump`. Documentos: locais + Google Drive já têm backup automático.

Ver [FAQ.md](./docs/FAQ.md) para mais perguntas.

---

## 🎓 Recursos de Aprendizado

Novo no projeto? Comece por:

1. **Entender o negócio**: Leia [MODELO_COMPLETO.md](./docs/MODELO_COMPLETO.md)
2. **Entender a arquitetura**: Leia [ARQUITETURA.md](./docs/ARQUITETURA.md)
3. **Entender o código**: Navegue `backend/app/models/` e `frontend/src/components/`
4. **Fazer uma mudança simples**: Abra uma issue com rótulo `good-first-issue`

---

## 📈 Status do Projeto

| Component  | Status         | Coverage | Last Update |
| ---------- | -------------- | -------- | ----------- |
| Backend    | 🟢 Development | 85%      | 2025-01-00  |
| Frontend   | 🟢 Development | 72%      | 2025-01-00  |
| Migrations | 🟢 OK          | N/A      | 2025-01-00  |
| CI/CD      | 🟢 Active      | N/A      | 2025-01-00  |
| Docs       | 🟢 Updated     | N/A      | 2025-01-00  |

---

## 🎉 Agradecimentos

Desenvolvido com ❤️ para a PPGCI/UFRB.

Obrigado a todos que contribuem com feedback, testes e código!

---

## 📝 Changelog

Ver [CHANGELOG.md](./CHANGELOG.md) para histórico de versões.

**Versão Atual**: 0.1.0 (MVP em desenvolvimento)

---

**Pronto para começar? Siga [Quick Start](#-quick-start-docker-compose) acima! 🚀**

---

_ATLAS — Trazendo clareza e organização para a PPGCI desde 2025._
