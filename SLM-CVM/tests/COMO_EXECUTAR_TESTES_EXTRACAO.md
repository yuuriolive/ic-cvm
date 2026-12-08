# Como Executar os Scripts de Teste de Extração

Este guia descreve como executar os scripts de teste e validação de extração de metadados normativos da CVM (via Ollama + Pydantic) e a suíte de testes automatizados em `tests/`.

> **Observação:** Execute os comandos a partir da raiz do repositório (`SLM-CVM`). Caso utilize um interpretador específico (como `C:\Python314\python.exe` no Windows), substitua `python` pelo caminho correspondente.

---

## 1. Pré-requisitos

1. **Dependências Python** instaladas:
   ```powershell
   pip install -r requirements.txt
   ```
2. **Ollama** em execução (localmente ou via Docker):
   ```powershell
   docker compose up -d ollama
   ```
   Certifique-se de que os modelos utilizados pelos scripts estejam baixados no Ollama (`qwen2.5-coder:7b`, `qwen2.5:3b` e `bge-m3`, conforme o script escolhido):
   ```powershell
   ollama pull qwen2.5-coder:7b
   ollama pull qwen2.5:3b
   ollama pull bge-m3
   ```
3. **PostgreSQL (`pgvector`)** em execução *(apenas quando não usar `--sem-banco`)*:
   ```powershell
   docker compose up -d postgres_vector
   ```

---

## 2. Testes Automatizados (`pytest` — Offline / Mockados)

Os testes em `tests/` validam o schema Pydantic (`MetadadosExtraidosNorma`), hash SHA-256, extração com mock do Ollama, persistência idempotente, fatiamento (`chunker`) e pipeline fim-a-fim mockado — **não exigem Ollama nem PostgreSQL ativos**.

```powershell
# Executar toda a suíte
python -m pytest -v

# Executar apenas os testes das etapas de schema e extração (Sem02 e Sem03)
python -m pytest tests/test_semana02.py tests/test_semana03.py -v
```

---

## 3. Scripts de Extração com SLM (Ollama)

### 3.1. Teste Rápido de Extração Unitária (`src/teste_extracao_slm.py`)

Testa a extração de uma ficha normativa (`FichaNormativa`: `orgao`, `numero_norma`, `assunto_principal`, `possui_prazo_ou_multa`) sobre um trecho padrão embutido ou um arquivo `.txt` externo, salvando a evidência em `tests/evidencia_extracao.json`.

```powershell
# Usando o trecho padrão da Resolução CVM nº 88
python src/teste_extracao_slm.py

# Usando um arquivo .txt específico e definindo o modelo
python src/teste_extracao_slm.py --texto-arquivo caminho/para/trecho_cvm.txt --modelo qwen2.5:3b
```

**Parâmetros:**
- `--texto-arquivo`: caminho para um arquivo `.txt` contendo o trecho normativo.
- `--modelo`: modelo no Ollama (padrão: `qwen2.5-coder:7b`).

---

### 3.2. Extração em Lote Piloto sem Banco (`src/extrair_lote_piloto.py`)

Lê arquivos `.md` reais em `data_lake/processed` (ignorando `_indice.md`), extrai metadados no schema `MetadadosExtraidosNorma` e salva em `data_lake/processed/amostra_enriquecida.json`.

```powershell
# Padrão: 5 normas com qwen2.5:3b
python -m src.extrair_lote_piloto

# Personalizando modelo e quantidade de normas
python -m src.extrair_lote_piloto --modelo qwen2.5-coder:7b --limite 5
```

**Parâmetros:**
- `--modelo`: modelo no Ollama (padrão: `qwen2.5:3b`).
- `--limite`: quantidade de normas a processar (padrão: `5`).

---

### 3.3. Worker de Enriquecimento (`src/worker_enrichment.py`)

Calcula SHA-256 para idempotência, extrai `MetadadosExtraidosNorma` via Ollama, gera `data_lake/processed/lote_processado_sem03.json` e opcionalmente persiste os documentos no PostgreSQL.

```powershell
# Apenas teste de extração + JSON (sem gravar no PostgreSQL)
python -m src.worker_enrichment --sem-banco --limite 5

# Extração + gravação no PostgreSQL (requer postgres_vector ativo)
python -m src.worker_enrichment --limite 5 --modelo qwen2.5:3b
```

**Parâmetros:**
- `--modelo`: modelo no Ollama (padrão: `qwen2.5:3b`).
- `--limite`: quantidade de normas (padrão: `5`).
- `--sem-banco`: executa a extração e salva o JSON sem gravar no PostgreSQL.

---

### 3.4. Pipeline Integrado Piloto (`src/pipeline_lote_piloto.py`)

Executa o fluxo completo: extração de metadados (com fallback para leitura do cabeçalho `.md` caso o SLM falhe no JSON), fatiamento em chunks, geração de embeddings (`bge-m3`), gravação de `data_lake/processed/lote_piloto_sem04.json` e carga no `pgvector`.

```powershell
# Teste sem gravar no PostgreSQL (gera JSON e valida extração + embeddings)
python -m src.pipeline_lote_piloto --sem-banco --limite 5

# Execução completa gravando no PostgreSQL/pgvector
python -m src.pipeline_lote_piloto --limite 5
```

**Parâmetros:**
- `--modelo-slm`: modelo Ollama para extração de metadados (padrão: `qwen2.5-coder:7b`).
- `--modelo-embedding`: modelo Ollama para embeddings (padrão: `bge-m3`).
- `--limite`: quantidade de normas (padrão: `5`).
- `--sem-banco`: não grava no PostgreSQL.
