# Conceitos, Operações e Métodos Aplicados — SLM-CVM

Registro técnico contínuo dos conceitos, métodos de engenharia e operações implementados em cada etapa/task do projeto.  
**Regra de manutenção:** ao final de cada nova task concluída (`S08` em diante), este documento deve ser atualizado com os novos métodos e conceitos aplicados.

---

## 1. Higienização e Organização do Acervo (`S01`–`S02`)
- **Módulo:** [`src/organizar_resolucoes.py`](../src/organizar_resolucoes.py)
- **Conceitos e métodos:**
  - **Normalização documental:** extração apenas do corpo normativo (`## Texto completo`), removendo ruídos de espelhamento HTML, links de anexos (`PDF`/`DOC`), rodapés e blocos de assinatura eletrônica.
  - **Prevenção de colisão por subpasta:** uso da subpasta de origem para evitar sobrescrita quando normas com mesmo número possuem múltiplas tags.
  - **Catalogação (`_indice_assuntos.json`):** geração de índice estruturado com órgão, norma, data, tag, ementa e caminho limpo para busca rápida e fallback local.

---

## 2. Banco Vetorial, Deduplicação e Busca Híbrida (`S03`–`S04`)
- **Módulos:** [`db/init.sql`](../db/init.sql), [`src/chunker.py`](../src/chunker.py), [`src/vetorizacao.py`](../src/vetorizacao.py), [`src/pipeline_lote_piloto.py`](../src/pipeline_lote_piloto.py)
- **Conceitos e métodos:**
  - **Deduplicação idempotente (`SHA-256`):** hash do conteúdo bruto impede reprocessamento e duplicação de normas em `documentos_regulatorios`.
  - **Chunking hierárquico normativo (`fatiar_texto_normativo`):** fatiamento respeitando a estrutura jurídica (`CAPÍTULO > Seção > Art. > § > Parágrafo único`) dentro do limite `max_chars=1200`.
  - **Embeddings densos (`bge-m3`):** representação vetorial de `1024` dimensões persistida em `chunks_regulatorios` (`vector(1024)`).
  - **Busca híbrida (Vetorial + Lexical):** combinação de distância cosseno (`pgvector <=>`) com busca textual em português (`tsv_lexical` + `f_unaccent`) e índices HNSW/GIN.

---

## 3. Orquestração `!super`, Travas e Proxy Seletivo
- **Módulos:** [`src/consultar_cvm.py`](../src/consultar_cvm.py), [`src/proxy_cvm.py`](../src/proxy_cvm.py)
- **Conceitos e métodos:**
  - **Travas determinísticas pré-LLM:** bloqueio imediato de temas fora do escopo CVM (ex.: `Pix`, `Selic`, código) e pedido de clarificação para perguntas vagas, reduzindo alucinação e latência.
  - **Orquestração multi-estratégia (`!super`):** roteamento por faixa de confiança entre RAG `pgvector` (`score >= 0.52`), fusão RAG + acervo local (`0.45`–`0.51`) e índice panorâmico.
  - **Proxy compatível com Ollama/OpenAI (`:11435`):** suporte a *streaming* (`NDJSON`/`SSE`), comandos em tempo de execução (`!super`, `!hibrido`, `!gpu`, `!thread`) e **roteamento seletivo por modelo** (`_eh_modelo_interceptado` intercepta apenas `cvm-resolucoes`, encaminhando outros modelos via `_proxy_post_stream_passthrough`).
  - **Rota operacional oculta/inativa:** `POST /internal/sync-cvm` retorna `404` por padrão e só responde quando `CVM_ENABLE_SYNC_ROUTE=1` (com token opcional `CVM_SYNC_TOKEN`).

---

## 4. Contratos de Dados Estritos com Pydantic v2 (`S05`)
- **Módulos:** [`schemas/common.py`](../schemas/common.py), [`schemas/cvm.py`](../schemas/cvm.py), [`schemas/json/cvm.schema.json`](../schemas/json/cvm.schema.json)
- **Conceitos e métodos:**
  - **Contrato compartilhado (`NormativeMetadata`) e especializado (`CVMMetadata`):** validação tipada (`HttpUrl`, `date`, `Literal`) para metadados regulatórios.
  - **`ConfigDict(extra="forbid", str_strip_whitespace=True)`:** rejeita qualquer campo extra alucinado pelo modelo.
  - **Ausência explícita (`None` / `null`):** campos opcionais aceitam `null` quando a informação não consta na fonte, evitando preenchimento inventado.
  - **Exportação de JSON Schema (`exportar_json_schema`):** gera o contrato oficial consumido pelo Ollama via `format`.

---

## 5. Engenharia de Prompt *Few-Shot* e *Guided Decoding* (`S06`)
- **Módulos:** [`prompts/cvm/s06_fewshot.txt`](../prompts/cvm/s06_fewshot.txt), [`src/extrair_s06_fewshot.py`](../src/extrair_s06_fewshot.py), [`tests/test_s06_fewshot.py`](../tests/test_s06_fewshot.py)
- **Conceitos e métodos:**
  - ***Guided Decoding*:** uso de `format=CVMMetadata.model_json_schema()` com `temperature=0` no `qwen2.5:3b` para restringir a geração ao formato JSON esperado.
  - ***Few-Shot Prompting* com exemplo positivo e negativo:** 2 exemplos comentados ensinam o SLM a preservar `norm_type`/`identifier`, converter datas para `YYYY-MM-DD` sem inverter dígitos e retornar `null` quando ausente.
  - **Revisão qualitativa (limitações):** observou-se conservadorismo em `market_participant` (falso negativo por cautela), a ser medido quantitativamente na **S08**.

---

## 6. Concorrência e Filas Assíncronas (`S07`)
- **Módulos:** [`workers/core.py`](../workers/core.py), [`workers/cvm_worker.py`](../workers/cvm_worker.py), [`tests/test_s07_worker.py`](../tests/test_s07_worker.py)
- **Conceitos e métodos:**
  - **Fila produtor-consumidor (`asyncio.Queue`):** processamento concorrente com `concurrency` configurável e ordem preservada na saída (`JobSpec` -> `JobResult`).
  - **Isolamento de falhas por job:** exceções de negócio ou `ValidationError` marcam o item como `failed` sem interromper o restante da fila.
  - **Prevenção de deadlock e cancelamento limpo:** `queue.task_done()` no `finally`, propagação explícita de `asyncio.CancelledError` e coordenação via `asyncio.wait(..., return_when=asyncio.FIRST_COMPLETED)` (sem depender de marcadores `None` que causariam deadlock em cancelamentos).
  - **Ponte assíncrona (`asyncio.to_thread`):** isola chamadas HTTP síncronas ao Ollama para não bloquear o *event loop*.
  - **Trade-off de persistência:** fila em memória (`asyncio.Queue`) não sobrevive a reinícios; durabilidade de longo prazo exige persistência de estado em banco.

---

## 7. Sincronização Incremental de Normas CVM
- **Módulo:** [`src/sincronizar_resolucoes.py`](../src/sincronizar_resolucoes.py), [`tests/test_sync_resolucoes.py`](../tests/test_sync_resolucoes.py)
- **Conceitos e métodos:**
  - **Detecção incremental por *slug* (`resolNNN`):** compara links coletados em `conteudo.cvm.gov.br/legislacao/resolucoes.html` contra o acervo local (`docs/resolucoes/` + `_indice_assuntos.json`), processando apenas documentos inéditos.
  - **Reaproveitamento de pipeline:** executa limpeza (`organizar_resolucoes.limpar_arquivo`), atualização do `_indice_assuntos.json` e geração de chunks (`chunker.fatiar_texto_normativo`) exclusivamente para as novas resoluções.
  - **Modo `--dry-run`:** permite auditar novidades antes de gravar qualquer arquivo.

---

## 8. Avaliação Quantitativa Estruturada (`S08`)
- **Módulos:** [`src/gerar_gold_s08.py`](../src/gerar_gold_s08.py), [`src/avaliar_s08.py`](../src/avaliar_s08.py), [`tests/test_s08_avaliacao.py`](../tests/test_s08_avaliacao.py)
- **Conceitos e métodos:**
  - **Amostragem estratificada (Gold Dataset):** seleção uniforme de até **50 documentos por espécie normativa** (**361 docs** no total) com URL oficial, hash `SHA-256` e exportação simultânea para JSON e planilha Excel (`.xlsx`) para validação manual complementar.
  - **Auditoria de saída bruta vs. validada:** o pipeline `S07 + S06 + S05` registra separadamente a string bruta gerada pelo modelo e o objeto validado por `CVMMetadata`, contabilizando falhas de schema sem descartar casos difíceis.
  - **Métricas de extração (`TP` / `FP` / `FN`):** cálculo reprodutível de *Precision*, *Recall*, *F1* por campo e micro-agregado, além da taxa de JSON válido (`100%` em 59 documentos testados em `cvm-resolucoes:latest` e `qwen2.5:3b`).
