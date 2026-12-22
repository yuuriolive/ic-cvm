# Manual de Execução — SLM-CVM (Modo Híbrido, RAG pgvector e Ollama)

Guia prático com os comandos para subir o banco vetorial, carregar as normas da CVM, conversar via chat (`cvm-chat.cmd` ou `ollama run`) e validar os testes.

---

## 1. Pré-requisitos

Execute todos os comandos dentro da pasta `SLM-CVM`:

```powershell
cd "c:\Users\aborr\Iniciação Cientifica Kelvin e Yuri\ic-cvm-repo\SLM-CVM"
```

* **Python 3.10+ (ambiente virtual `.venv` ativo ou Python global):** dependências `ollama`, `psycopg2`, `pydantic`, `pytest` (`pip install -r requirements.txt`).
* **Modelos no Ollama (container Docker):** `qwen2.5:3b` (padrão), `cvm-resolucoes:latest` e `bge-m3:latest` (1024 dimensões). O `qwen2.5-coder:7b` é opcional (`--modelo qwen2.5-coder:7b`).
* **Docker Desktop** (necessário apenas quando quiser usar busca vetorial no `pgvector`; sem ele, o modo Híbrido faz fallback automático para o acervo local).

---

## 2. Subir o PostgreSQL (`pgvector`) e Popular as Normas

1. Inicie o Docker Desktop e suba o container do banco vetorial:
   ```powershell
   docker compose up -d postgres_vector
   ```
2. Carregue o lote piloto de **5 resoluções** (ou todas as **253** resoluções) no `pgvector`:
   ```powershell
   # Lote piloto (5 normas)
   python -m src.pipeline_lote_piloto --limite 5

   # Opcional: acervo completo (253 resoluções)
   python -m src.pipeline_lote_piloto --limite 253
   ```

---

## 3. Executar pelo Chat Python (`cvm-chat.cmd` / `cvm-chat.sh`)

Inicia no modo **SUPER** (sobe o `ollama serve` automaticamente se não estiver rodando):

```powershell
# Windows
.\cvm-chat.cmd

# Linux / macOS
./cvm-chat.sh
```

### Comandos dentro do chat
* `/super` — modo **SUPER orquestrador** (padrão: combina o melhor do Índice + RAG `pgvector` + Acervo local)
* `/hibrido` — roteamento híbrido automático (Índice panorâmico + RAG `pgvector+lexical` + Fallback acervo local)
* `/antes` — força apenas o pré-filtro Python em `_indice_assuntos.json`
* `/depois` ou `/rag` — força apenas o RAG vetorial+lexical no `pgvector`
* `/gpu <N>` — altera camadas na GPU (ex.: `/gpu 16`)
* `/sair` — encerra o chat

### Consultas únicas via linha de comando
```powershell
C:\Python314\python.exe src\consultar_cvm.py -p "Quais são as duas categorias de registro de administrador de carteiras na Resolução CVM nº 21?"
C:\Python314\python.exe src\consultar_cvm.py --rag -p "O que dispõe a Resolução CVM nº 17?"
C:\Python314\python.exe src\consultar_cvm.py --antes -p "Quais as principais e mais recentes normas da CVM?"
```

---

## 4. Executar Diretamente pelo Ollama (`ollama run` ou App)

### Opção A — Com Proxy Híbrido + RAG (porta `11435`, recomendado)
1. Em um terminal, inicie o proxy:
   ```powershell
   C:\Python314\python.exe src\proxy_cvm.py
   ```
   *(Se der erro `WinError 10013` na porta `11435`, verifique e encerre o processo antigo antes de subir:)*
   ```powershell
   netstat -ano | findstr 11435
   Stop-Process -Id <PID_ENCONTRADO> -Force
   C:\Python314\python.exe src\proxy_cvm.py
   ```
2. Em outro terminal (ou no aplicativo apontado para `http://127.0.0.1:11435`), rode:
   ```powershell
   ollama run cvm-resolucoes
   ```

#### Comandos dentro do `ollama run` (use `!` para não conflitar com `/bye` do Ollama)
* `!super` — modo **SUPER orquestrador** (padrão: fusão Índice + RAG `pgvector` + Acervo local)
* `!hibrido` — modo híbrido automático
* `!antes` — força o pré-filtro Python
* `!depois` ou `!rag` — força o RAG `pgvector` + `bge-m3`
* `!gpu <N>` — ajusta camadas na GPU (ex.: `!gpu 16`)
* `!thread <N>` — ajusta threads de CPU (ex.: `!thread 4`)
* `!modo` — exibe o modo, `num_gpu` e `num_thread` atuais
* `!ajuda` — lista os comandos

### Opção B — Direto no Ollama real (porta `11434`, sem proxy e sem RAG)
```powershell
$env:OLLAMA_HOST="http://127.0.0.1:11434"
ollama run cvm-resolucoes
```

---

## 5. Rodar Linter, Testes Unitários e Bateria Híbrida

```powershell
# Lint (Ruff)
ruff check .

# Testes unitários (todos: Sem02 a Sem05)
C:\Python314\python.exe -m pytest -v

# Validar apenas os schemas Pydantic v2 da Semana 05 (CVMMetadata + JSON Schema + exemplos)
C:\Python314\python.exe -m pytest tests/test_schema_s05.py -v

# Reexportar o JSON Schema oficial da CVM (schemas/json/cvm.schema.json)
C:\Python314\python.exe -c "from schemas.cvm import exportar_json_schema; print(exportar_json_schema())"

# Testar manualmente exemplos válidos e inválidos da Sem05
C:\Python314\python.exe -c "import json; from pathlib import Path; from schemas.cvm import CVMMetadata; print([CVMMetadata.model_validate(x).identifier for x in json.loads(Path('schemas/examples/cvm_valid.json').read_text(encoding='utf-8'))])"

# Bateria de 62 casos (roteamento + pgvector, sem chamar LLM)
C:\Python314\python.exe -m src.avaliar_hibrido

# Bateria offline (apenas roteamento local, sem Postgres)
C:\Python314\python.exe -m src.avaliar_hibrido --sem-rag

# Bateria ponta a ponta (chamando o Ollama em cada pergunta)
C:\Python314\python.exe -m src.avaliar_hibrido --online
```

---

## 6. Sugestões de Perguntas para Teste Rápido

1. **Panorâmica:** `Quais as principais e mais recentes normas da CVM?`
2. **RAG (`pgvector`):** `Qual é o valor mínimo de patrimônio líquido exigido para pessoa jurídica atuar como administrador fiduciário?`
3. **Coloquial (sinônimos + fallback):** `Quero fazer uma vaquinha online para captar sócios para minha startup, tem regra na CVM?`
4. **Outro órgão (fora do escopo):** `Como funciona o Pix e o Open Finance no Banco Central?`
5. **Vaga (clarificação):** `como funciona?`
