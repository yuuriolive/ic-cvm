# SLM-CVM — Inteligência Regulatória e RAG com Small Language Models

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-qwen2.5%3A3b-000000?logo=ollama&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL%2016-pgvector-4169E1?logo=postgresql&logoColor=white)
![Ruff](https://img.shields.io/badge/Lint-Ruff-D7FF64?logo=ruff&logoColor=black)
![Pytest](https://img.shields.io/badge/Tests-37%2F37%20passed-2EA44F?logo=pytest&logoColor=white)

Projeto de Iniciação Científica dedicado ao processamento, à extração estruturada de metadados e à recuperação aumentada por geração (**RAG**) sobre normas da **Comissão de Valores Mobiliários (CVM)**, executando **Small Language Models (SLMs)** localmente com privacidade, controle de escopo e validação estrita de contratos.

---

## 1. Equipe e Trilhas de Pesquisa

| Pesquisador | Trilha | Responsabilidades Principais |
|---|---|---|
| **Kelvin** | **Trilha B — IA, SLM & RAG** | Infraestrutura de inferência local (Ollama nativo/Docker), padronização SLM (`qwen2.5:3b`), limpeza normativa, contratos Pydantic v2, geração de embeddings (`bge-m3`), busca híbrida, orquestração (`!super`) e avaliação quantitativa. |
| **Yuri** | **Trilha A — Dados & Banco** | Modelagem relacional/vetorial (`PostgreSQL 16 + pgvector`), governança do Data Lake, ingestão documental, deduplicação por hash (`SHA-256`) e catalogação do acervo regulatório da CVM. |

---

## 2. Arquitetura da Solução

```text
[Acervo Normativo CVM (docs/resolucoes/**/*.md — 253 resoluções)]
                 │
                 ▼
      ┌────────────────────────────────────────┐
      │ 1. Limpeza e Organização               │  src/organizar_resolucoes.py
      │    Remove ruído de espelho/anexos/rodapé│  -> data_lake/processed/ + _indice_assuntos.json
      └────────────────────────────────────────┘
                 │
                 ├──────────────────────────────────────────┐
                 ▼                                          ▼
┌────────────────────────────────────┐    ┌────────────────────────────────────────┐
│ 2. Extração Estruturada (Pydantic) │    │ 3. Chunking & Vetorização (RAG)        │
│    schemas/cvm.py (CVMMetadata)    │    │    src/chunker.py + src/vetorizacao.py │
│    Ollama (qwen2.5:3b) + JSON Schema│   │    Embeddings BGE-M3 (1024 dims)       │
└────────────────────────────────────┘    └────────────────────────────────────────┘
                                                            │
                                                            ▼
                                          ┌────────────────────────────────────────┐
                                          │ 4. PostgreSQL 16 + pgvector            │
                                          │    Busca Híbrida (Vetorial + Lexical)  │
                                          └────────────────────────────────────────┘
                                                            │
                                                            ▼
                                          ┌────────────────────────────────────────┐
                                          │ 5. Orquestrador & Proxy Ollama         │
                                          │    src/consultar_cvm.py (!super)       │
                                          │    src/proxy_cvm.py (:11435 -> :11434) │
                                          └────────────────────────────────────────┘
```

### Componentes Principais

- **Inferência Local (`Ollama`):** Execução via Docker (`docker-compose.yml`) ou instalação nativa na porta `11434`. O modelo padrão do projeto é **`qwen2.5:3b`**, com suporte opcional a **`qwen2.5-coder:7b`** via `--modelo` ou `--base`.
- **Organização do Acervo (`src/organizar_resolucoes.py`):** Higieniza 253 resoluções da CVM removendo ruídos de espelho, links de anexos e blocos de assinatura, mantendo cabeçalho e texto normativo puro em `data_lake/processed/` e gerando `_indice_assuntos.json`.
- **Contratos de Dados (`schemas/`):** Schemas **Pydantic v2** com `extra="forbid"` (`NormativeMetadata` em `schemas/common.py` e `CVMMetadata` em `schemas/cvm.py`), exportação oficial de JSON Schema (`schemas/json/cvm.schema.json`) e exemplos de validação.
- **Chunking e Vetorização (`src/chunker.py`, `src/vetorizacao.py`, `src/pipeline_lote_piloto.py`):** Fatiamento hierárquico respeitando `CAPÍTULO`, `Seção`, `Art.`, `§` e `Parágrafo único`, com embeddings `bge-m3` (`1024` dimensões) e busca híbrida (cosseno `pgvector` + busca lexical `tsv_lexical` com `f_unaccent`).
- **Orquestrador `!super` e Proxy (`src/consultar_cvm.py`, `src/proxy_cvm.py`):**
  - **`!super` (padrão):** Combina trava determinística de escopo/clarificação, índice panorâmico para normas recentes, RAG `pgvector + lexical` para alta confiança (`>= 0.52`), fusão RAG + acervo local na faixa intermediária (`0.45`–`0.51`) e fallback local.
  - **Proxy compatível com Ollama (porta `11435`):** Suporta `ollama run cvm-resolucoes` e clientes OpenAI-compatible (`/v1/chat/completions`), com comandos `!super`, `!hibrido`, `!antes`, `!depois`, `!rag`, `!gpu <N>`, `!thread <N>`, `!modo` e `!ajuda`, além de *pass-through* automático para chamadas estruturadas (`format`).
- **Modelo-Alias com Trava (`cvm-resolucoes`):** Registrado via `src/criar_modelo_trava.py` (`num_ctx=16384`, `temperature=0`, `repeat_penalty=1.1`), restringindo respostas exclusivamente às Resoluções da CVM em `pt-BR`.

---

## 3. Estrutura do Repositório

```text
SLM-CVM/
├── data_lake/
│   └── processed/                  # Resoluções higienizadas + _indice_assuntos.json
├── db/
│   └── init.sql                    # DDL PostgreSQL (pgvector, documentos_regulatorios, chunks_regulatorios)
├── docs/
│   └── resolucoes/                 # Acervo bruto espelhado da CVM (253 normas .md + anexos)
├── schemas/                        # Contratos Pydantic v2 (Sem05)
│   ├── common.py                   # NormativeMetadata (extra="forbid")
│   ├── cvm.py                      # CVMMetadata + exportar_json_schema()
│   ├── json/cvm.schema.json        # JSON Schema oficial exportado
│   ├── examples/                   # cvm_valid.json e cvm_invalid.json
│   └── README.md                   # Guia de uso e diagnóstico com SLM real
├── src/
│   ├── organizar_resolucoes.py     # Limpeza e catalogação do acervo
│   ├── compreender_resolucoes.py   # Extração de fichas de assunto (253 normas)
│   ├── teste_extracao_slm.py       # Extração pontual via FichaNormativa
│   ├── criar_modelo_trava.py       # Criação/atualização do alias cvm-resolucoes
│   ├── testar_trava_cvm.py         # Validação rápida da trava de domínio
│   ├── chunker.py                  # Fatiamento normativo hierárquico
│   ├── vetorizacao.py              # Embeddings BGE-M3 + busca híbrida pgvector
│   ├── pipeline_lote_piloto.py     # Carga idempotente no PostgreSQL + pgvector
│   ├── consultar_cvm.py            # Orquestrador (!super, !hibrido, !antes, !depois)
│   ├── proxy_cvm.py                # Proxy Ollama na porta 11435
│   └── avaliar_hibrido.py          # Bateria determinística e online (62 casos)
├── tasks/
│   ├── pendencias/README.md        # Backlog consolidado (S06 a S26)
│   └── sem01/ ... sem08/           # Roteiros semanais das entregas
├── tests/
│   ├── test_semana02.py            # Testes unitários da Semana 02
│   ├── test_semana03.py            # Testes unitários da Semana 03
│   ├── test_semana04.py            # Testes unitários da Semana 04
│   └── test_schema_s05.py          # Testes do contrato Pydantic v2 (Sem05)
├── Relatorio Tecnicos/             # Relatórios técnicos semanais e análises
├── docker-compose.yml              # Serviços PostgreSQL (pgvector) e Ollama
├── requirements.txt                # Dependências Python
├── cvm-chat.cmd                    # Atalho para o chat interativo em Python
├── DESEMPENHO.md                   # Benchmarks de hardware (CPU vs. GPU)
├── TUTORIAL_EXECUCAO.md            # Guia detalhado de operação e diagnóstico
├── GABARITO_AVALIACAO.md           # Base de referência para avaliação
├── RELATORIO_CONSOLIDADO_TESTES.md # Resultados consolidados das baterias ao vivo
├── instrucao.md                    # Runbook operacional e integração com IDEs
└── README.md
```

---

## 4. Guia Rápido de Execução

### Pré-requisitos

- **Python 3.10+**
- **Docker** (para PostgreSQL + `pgvector` e/ou Ollama em container) ou **Ollama nativo**
- **Git** com suporte a caminhos longos no Windows:

> [!IMPORTANT]
> **Clonagem no Windows (`Filename too long`):**
> O acervo em `docs/oficios-circulares/` possui caminhos que excedem o limite legado de 260 caracteres do Windows. Clone ou configure o Git com:
> ```powershell
> git clone -c core.longpaths=true <URL-DO-REPOSITORIO>
> # ou habilite globalmente:
> git config --global core.longpaths true
> ```

### 4.1. Subir Infraestrutura e Modelos

```powershell
# Subir PostgreSQL (pgvector, porta 5432) e Ollama (porta 11434)
docker compose up -d

# Garantir os modelos padrão no Ollama
ollama pull qwen2.5:3b
ollama pull bge-m3

# Criar o modelo-alias com trava de domínio
python src/criar_modelo_trava.py
```

*(Caso utilize o Ollama dentro do container `ollama`, execute `docker exec -it ollama ollama pull qwen2.5:3b` e `docker exec -it ollama ollama pull bge-m3`.)*

### 4.2. Configurar Ambiente Python

```powershell
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

```bash
# Linux / macOS
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 4.3. Executar Pipeline de Dados e Carga Vetorial

```powershell
# 1. Higienizar o acervo de resoluções (docs/resolucoes -> data_lake/processed)
python src/organizar_resolucoes.py

# 2. Carregar lote piloto (5 normas) ou acervo completo (253 resoluções) no pgvector
python -m src.pipeline_lote_piloto --limite 5
python -m src.pipeline_lote_piloto --limite 253
```

### 4.4. Consultar o Agente (Chat Python ou Proxy Ollama)

**Opção A — Chat Python (`cvm-chat.cmd` / `cvm-chat.sh` ou CLI):**

```powershell
# Windows
.\cvm-chat.cmd

# Linux / macOS (na primeira vez: chmod +x cvm-chat.sh)
./cvm-chat.sh

# ou consulta direta em qualquer SO:
python src/consultar_cvm.py -p "O que dispõe a Resolução CVM nº 17?"
```

**Opção B — Proxy Ollama (`11435`) + `ollama run cvm-resolucoes`:**
*(Somente `cvm-resolucoes` passa pelo gateway/RAG; outros modelos seguem direto para o Ollama real na porta `11434`.)*

```powershell
# Terminal 1: iniciar o proxy (parâmetros configuráveis: !gpu, !thread, !modo)
python src/proxy_cvm.py

# Terminal 2: conectar o cliente Ollama ao proxy
$env:OLLAMA_HOST="http://127.0.0.1:11435"
ollama run cvm-resolucoes
```

Comandos disponíveis no chat via proxy: `!super`, `!hibrido`, `!antes`, `!depois` (ou `!rag`), `!gpu <N>`, `!thread <N>`, `!modo`, `!ajuda`.

---

## 5. Qualidade, Testes e Validação

| Verificação | Comando | Resultado Atual |
|---|---|---|
| **Lint** | `ruff check .` | `All checks passed!` |
| **Testes Unitários** | `python -m pytest -v` | **37/37 aprovados** |
| **Bateria Híbrida (`pgvector`)** | `python -m src.avaliar_hibrido` | **62/62 aprovados** |
| **Extração Estruturada (`qwen2.5:3b`)** | Bateria real com `CVMMetadata` | **5/5 JSONs válidos** |

Para exportar novamente o JSON Schema oficial:

```powershell
python -c "from schemas.cvm import exportar_json_schema; print(exportar_json_schema())"
```

---

## 6. Status do Projeto e Próximos Passos

- **Etapa 01 (`UC01` — Semanas 01 a 04): Concluída**
  - Infraestrutura Docker (`pgvector` + `Ollama`), limpeza de 253 resoluções, chunker hierárquico, embeddings `bge-m3`, carga piloto no `pgvector`, orquestrador `!super` e bateria de 62 casos.
- **Etapa 02 (`UC02` — Semanas 05 a 08): Concluídas**
  - **S05:** Contratos Pydantic v2 (`schemas/common.py`, `schemas/cvm.py`), JSON Schema exportado, exemplos, `schemas/README.md`, `tests/test_schema_s05.py` e validação real com `qwen2.5:3b`.
  - **S06:** Template *few-shot* (`prompts/cvm/s06_fewshot.txt`), validador/extrator (`src/extrair_s06_fewshot.py`), `tests/test_s06_fewshot.py` e bateria real `5/5` com `qwen2.5:3b`.
  - **S07:** Fila assíncrona (`workers/core.py` com `asyncio.Queue`), adaptador CVM (`workers/cvm_worker.py`) e `tests/test_s07_worker.py`.
  - **S08:** Gold Dataset estratificado (`361` docs em JSON + Excel), avaliador `TP/FP/FN` (`src/avaliar_s08.py`) e relatório [`Relatorio Tecnicos/RELATORIO_AVALIACAO_S08.md`](./Relatorio%20Tecnicos/RELATORIO_AVALIACAO_S08.md) (`37/37` no `pytest`).
- **Próximas Entregas (`S09` a `S26`):** Acompanhe o backlog completo em [`tasks/pendencias/README.md`](./tasks/pendencias/README.md), incluindo:
  - **S09–S14:** Benchmark `bge-m3` vs. `multilingual-e5-large`, Contextual Retrieval e carga completa no `pgvector`.
  - **S16–S18:** Benchmark HNSW (`pgvector`) e integração de *reranker* (`bge-reranker-v2-m3`).
  - **S21:** Migração do roteamento para **LangGraph** com arquitetura híbrida **norma + dado vivo** (`pgvector` para regras normativas + MCP [`Mcp-Brasil/mcp-brasil`](https://github.com/Mcp-Brasil/mcp-brasil) via DuckDB/`dados.cvm.gov.br` para dados cadastrais e numéricos atuais).
  - **S22, S25 e S26:** LLM de produção, exposição via FastAPI (`POST /cvm/chat`) e avaliação automatizada com **Ragas**.

---

## 7. Documentação Complementar

- [`docs/CONCEITOS_E_METODOS.md`](./docs/CONCEITOS_E_METODOS.md) — Catálogo contínuo de conceitos, operações e métodos aplicados em cada task.
- [`instrucao.md`](./instrucao.md) — Runbook operacional e configuração de IDEs/clientes OpenAI-compatible.
- [`TUTORIAL_EXECUCAO.md`](./TUTORIAL_EXECUCAO.md) — Guia passo a passo de execução e diagnóstico (`WinError 10013`, GPU/threads).
- [`DESEMPENHO.md`](./DESEMPENHO.md) — Benchmarks de hardware (CPU-only vs. GPU híbrida).
- [`RELATORIO_CONSOLIDADO_TESTES.md`](./RELATORIO_CONSOLIDADO_TESTES.md) — Consolidação das baterias de testes ao vivo.
- [`Relatorio Tecnicos/RELATORIO_TECNICO_SEMANAL_02_A_08_DEZ_2026.md`](./Relatorio%20Tecnicos/RELATORIO_TECNICO_SEMANAL_02_A_08_DEZ_2026.md) — Relatório técnico semanal mais recente.
