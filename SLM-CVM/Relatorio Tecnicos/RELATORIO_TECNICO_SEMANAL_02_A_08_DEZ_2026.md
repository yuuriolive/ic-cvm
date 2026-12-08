# Relatório Técnico Semanal — SLM-CVM (02/12/2026 a 08/12/2026)

**Pesquisador:** Kelvin (CVM — Trilha B: IA & RAG)  
**Período coberto:** Quarta-feira (02/12/2026) a Terça-feira (08/12/2026), incluindo fechamento das entregas de 01/12/2026  
**Repositório:** `SLM-CVM`

---

## 1. Resumo Executivo

No período analisado, o projeto avançou da entrega do pipeline vetorial da Etapa 01 (`pgvector` + `bge-m3`) para a consolidação de um **orquestrador multi-estratégia (`!super`)**, validação empírica em **5 baterias não supervisionadas + bateria determinística de 62 casos**, atualização completa da **documentação de execução** e **planejamento estruturado da Etapa 02 (`UC02` — Semanas 05 a 08)** com auditoria da planilha oficial.

---

## 2. O Que Foi Construído e Entregue

### A. Pipeline de Vetorização, Carga Idempotente e Busca Híbrida
* **Fatiamento Normativo ([`src/chunker.py`](../src/chunker.py)):** Implementação de `fatiar_texto_normativo`, dividindo resoluções da CVM preservando `CAPÍTULO`, `Seção`, `Art.`, `§` e `Parágrafo único` dentro do limite de caracteres.
* **Vetorização e Busca Híbrida ([`src/vetorizacao.py`](../src/vetorizacao.py)):**
  * `gerar_embedding` via `bge-m3` validando exatas `1024` dimensões (com suporte a `host` direto para evitar loop com o proxy).
  * `persistir_chunk` e `buscar_chunks_hibrido`, combinando similaridade vetorial (`pgvector <=>`) e busca lexical em português (`tsv_lexical` com `f_unaccent`).
* **Pipeline em Lote ([`src/pipeline_lote_piloto.py`](../src/pipeline_lote_piloto.py)):**
  * Integração ponta a ponta (extração SLM -> `documentos_regulatorios` -> chunking -> `bge-m3` -> `chunks_regulatorios`).
  * **Correção aplicada:** detecção prévia de normas já vetorizadas (retomada automática em `--limite 253`), fallback de cabeçalho caso o JSON do SLM falhe e bypass automático do proxy (`11435` -> `11434`).

### B. Orquestrador `!super`, Guardrails e Proxy Compatível com Ollama
* **Modos de Consulta ([`src/consultar_cvm.py`](../src/consultar_cvm.py)):**
  * **`super` (padrão):** combina trava instantânea de escopo/clarificação, índice panorâmico para perguntas recentes (`251`–`247`), RAG `pgvector+lexical` para alta confiança (`>= 0.52`), **fusão RAG+Local** na faixa intermediária (`0.45`–`0.51`) e acervo completo local (253 resoluções).
  * **`hibrido`, `antes` e `depois`:** calibrados (`limiar_rag = 0.50` no `hibrido`), com expansão de sinônimos coloquiais (`vaquinha`, `startup`, `portabilidade`, `fii`, `esg`) e bloqueio imediato de saudações, código e outros órgãos (`BACEN`, `Pix`, `Selic`, `SUSEP`, `INSS`, `Receita Federal`, `FGTS`, `FGC`, `CDB`, `LCI`, `LCA`).
  * **Respostas responsivas:** substituição do bloqueio seco por `RESPOSTA_NAO_ENTENDI` (clarificação) e `RESPOSTA_SEM_CONHECIMENTO` (fora de escopo).
* **Proxy Ollama ([`src/proxy_cvm.py`](../src/proxy_cvm.py)):**
  * Suporte completo ao `ollama run cvm-resolucoes` (porta `11435`) com comandos `!super`, `!hibrido`, `!antes`, `!depois`, `!rag`, `!gpu <N>`, `!thread <N>`, `!modo` e `!ajuda`.
  * Pass-through automático de chamadas com `format` (JSON Schema) e fallback seguro quando o PostgreSQL está desligado.

### C. Documentação e Guias de Execução
* [`README.md`](../README.md): Seção 8 atualizada com tutorial passo a passo de execução (Docker/pgvector, `cvm-chat.cmd`, `ollama run`, testes).
* [`TUTORIAL_EXECUCAO.md`](../TUTORIAL_EXECUCAO.md): Guia manual detalhado de operação e diagnóstico (`WinError 10013`, parâmetros GPU/threads).
* [`GABARITO_AVALIACAO.md`](../GABARITO_AVALIACAO.md): Base oficial de perguntas e respostas corretas extraídas do acervo.

---

## 3. Validação e Resultados Quantitativos

* **Lint (`ruff check .`):** ✅ `All checks passed!`
* **Testes Unitários (`pytest -v`):** ✅ **20/20 aprovados** ([`tests/test_semana02.py`](../tests/test_semana02.py), [`tests/test_semana03.py`](../tests/test_semana03.py), [`tests/test_semana04.py`](../tests/test_semana04.py), [`tests/test_schema_s05.py`](../tests/test_schema_s05.py)).
* **Bateria Adversarial Determinística (`src/avaliar_hibrido.py` com `pgvector` ativo):** ✅ **62/62 casos aprovados (100%)**.
* **Baterias Não Supervisionadas (5 rodadas + execução unificada):**
  * Relatórios detalhados em [`RELATORIO_COMPARATIVO_MODOS.md`](../RELATORIO_COMPARATIVO_MODOS.md) e [`RELATORIO_CONSOLIDADO_TESTES.md`](../RELATORIO_CONSOLIDADO_TESTES.md).
  * O modo **`!super`** obteve o melhor desempenho geral, alcançando **10/10** na 3ª bateria e **0 erros** na execução unificada de 41 perguntas ao vivo dentro do limite de 15 min (`844,6s`).

---

## 4. Auditoria da Planilha e Planejamento da Etapa 02 (`UC02` — Semanas 05 a 08)

* **Planilha Atualizada:** Aba `Plano - Kelvin (CVM - IA & RAG)` em [`Plano de Trabalho e Acompanhamento`](../Plano%20de%20Trabalho%20e%20Acompanhamento%20-%20Arquitetura%20RAG%20Regulat%C3%B3rio%20(CVM%2C%20ANVISA%2C%20ANS).xlsx) revisada de `S01` a `S28` (com fechamento da `S05`):
  * **15 Concluído** (`S01`–`S05`, `S10`, `S12`, `S13`, `S15`, `S17`, `S19`, `S23`, `S24`, `S27`, `S28`)
  * **8 Em Andamento** (`S06`–`S09`, `S11`, `S14`, `S20`, `S21`)
  * **5 Pendente** (`S16`, `S18`, `S22`, `S25`, `S26`)
* **Backlog e Roteiros das Semanas `UC02`:**
  * [`tasks/pendencias/README.md`](../tasks/pendencias/README.md): consolidação de todas as tarefas em andamento e pendentes, incluindo o registro na **`S21`** da arquitetura híbrida **norma + dado vivo** para a Etapa 6 (RAG `pgvector` para regras normativas, como a Resolução CVM nº 175, + MCP [`Mcp-Brasil/mcp-brasil`](https://github.com/Mcp-Brasil/mcp-brasil) consultando dados cadastrais/numéricos atuais no DuckDB sobre `dados.cvm.gov.br`).
  * [`tasks/sem05/README.md`](../tasks/sem05/README.md): evolução para `schemas/cvm.py` + JSON Schema + exemplos válidos/inválidos + `tests/test_schema_s05.py`.
  * [`tasks/sem06/README.md`](../tasks/sem06/README.md): criação de `prompts/cvm/s06_fewshot.txt` + validação `null` via `model_validate_json`.
  * [`tasks/sem07/README.md`](../tasks/sem07/README.md): criação de `workers/core.py` (`asyncio.Queue`) + `workers/cvm_worker.py` + `tests/test_s07_worker.py`.
  * [`tasks/sem08/README.md`](../tasks/sem08/README.md): avaliação formal em **50 documentos CVM** com URL/SHA-256 e métricas **TP/FP/FN**, precisão por campo, recall, F1 e taxa de JSON válido.


---

## 5. Implementação e Validação da Task 5 (Sem05 — Schemas Pydantic v2)

* **Contratos criados:** [`schemas/common.py`](../schemas/common.py) (`NormativeMetadata` com `extra="forbid"`) e [`schemas/cvm.py`](../schemas/cvm.py) (`CVMMetadata` + `exportar_json_schema()`).
* **Artefatos exportados:** [`schemas/json/cvm.schema.json`](../schemas/json/cvm.schema.json), [`schemas/examples/cvm_valid.json`](../schemas/examples/cvm_valid.json), [`schemas/examples/cvm_invalid.json`](../schemas/examples/cvm_invalid.json) e [`schemas/README.md`](../schemas/README.md).
* **Testes unitários (`tests/test_schema_s05.py`):** **5/5 aprovados** (suíte completa: **20/20 aprovados**; `ruff check .` sem erros).
* **Padronização do Modelo:** confirmação de **`qwen2.5:3b`** como modelo padrão do projeto (`qwen2.5-coder:7b` mantido como opcional) e atualização das documentações correlatas.
* **Bateria com modelo real (`qwen2.5:3b` em `http://127.0.0.1:11434`, zero-shot com `format=CVMMetadata.model_json_schema()`):**
  * **5/5 respostas válidas** no `CVMMetadata.model_validate_json` (0 erros de schema, 0 campos extras, `null` preservado quando ausente).
  * **Diagnóstico empírico:** sem exemplos *few-shot*, o modelo `3b` ainda omite/deixa `null` alguns campos específicos e pode inverter datas, demonstrando que JSON Schema válido não substitui *few-shot* (próximo passo da **Semana 06** em `prompts/cvm/s06_fewshot.txt`).
