# Schemas Regulatórios Pydantic v2 (`schemas/`)

Contratos de dados em **Pydantic v2** para extração estruturada de metadados regulatórios da Etapa 02 (`UC02` — Semanas 05 a 08).

## 1. Estrutura da Pasta

* [`common.py`](./common.py): Define `Agency` (`"ANS"`, `"CVM"`, `"ANVISA"`) e a classe base `NormativeMetadata` com `ConfigDict(extra="forbid", str_strip_whitespace=True)`.
* [`cvm.py`](./cvm.py): Define `CVMMetadata(NormativeMetadata)` com `market_participant: str | None` e a função `exportar_json_schema()`.
* [`json/cvm.schema.json`](./json/cvm.schema.json): JSON Schema oficial exportado via `CVMMetadata.model_json_schema()`.
* [`examples/cvm_valid.json`](./examples/cvm_valid.json) e [`examples/cvm_invalid.json`](./examples/cvm_invalid.json): Exemplos de referência para testes positivos e negativos.

---

## 2. Quando Usar (e Quando NÃO Usar)

### Use `schemas/cvm.py` quando:
* **Extrair metadados estruturados com SLM/Ollama (Sem06 / Sem07):** passando `CVMMetadata.model_json_schema()` no parâmetro `format=` do Ollama e validando a resposta com `CVMMetadata.model_validate_json(raw)`.
* **Auditar e avaliar extrações (Sem08):** garantindo que campos ausentes no texto virem `null` (sem chute) e que campos inventados pelo modelo sejam rejeitados por `extra="forbid"`.
* **Integrar pipelines assíncronos:** validar contratos antes de gravar no PostgreSQL ou gerar relatórios de métricas (`TP/FP/FN`).

### NÃO precisa usar `schemas/cvm.py` quando:
* Estiver usando o **chat interativo** (`cvm-chat.cmd`, `ollama run cvm-resolucoes`, `src/consultar_cvm.py` ou `src/proxy_cvm.py`), que responde perguntas em texto livre com base no RAG/`pgvector`.

---

## 3. Como Usar na Prática

### A. Validar um JSON ou dicionário em Python
```python
from schemas.cvm import CVMMetadata

norma = CVMMetadata.model_validate({
    "agency": "CVM",
    "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol021.html",
    "norm_type": "Resolução",
    "identifier": "21",
    "publication_date": "2021-02-25",
    "title": "RESOLUÇÃO CVM Nº 21, DE 25 DE FEVEREIRO DE 2021",
    "subject": "Dispõe sobre o exercício profissional de administração de carteiras.",
    "evidence_excerpt": "Art. 1º Esta Resolução dispõe sobre a administração profissional de carteiras.",
    "market_participant": "Administrador de carteiras de valores mobiliários",
})
```

> **Regra do `null`:** `publication_date=None` significa *"não identificado no trecho analisado"*, e **não** que a norma não possui data juridicamente.

### B. Usar com o Ollama (`structured outputs`)
```python
import ollama
from schemas.cvm import CVMMetadata

resp = ollama.chat(
    model="qwen2.5:3b",  # padrão (qwen2.5-coder:7b é opcional)
    messages=[{"role": "user", "content": "..."}],
    format=CVMMetadata.model_json_schema(),
    options={"temperature": 0},
)
validado = CVMMetadata.model_validate_json(resp["message"]["content"])
```

### C. Reexportar o JSON Schema após alterações
```powershell
C:\Python314\python.exe -c "from schemas.cvm import exportar_json_schema; print(exportar_json_schema())"
```

### D. Rodar os testes do contrato
```powershell
C:\Python314\python.exe -m pytest tests/test_schema_s05.py -v
```

---

## 4. Comportamento Observado em Teste Real (Ollama `qwen2.5:3b`)

Em bateria de validação executada com o modelo real `qwen2.5:3b` (zero-shot, apenas com `format=CVMMetadata.model_json_schema()`, sem *few-shot*) sobre 4 trechos (`resol021.md`, `resol017.md`, `resol009.md` e um caso sintético sem data):

* **Conformidade estrutural:** **4/4 válidos** pelo `CVMMetadata.model_validate_json` (zero chaves inventadas; respeitou `null` no caso sem data/participante).
* **Limitação factual sem *few-shot* (justificando a Sem06):** Em zero-shot, o modelo `3b` deixou `identifier`, `market_participant` e `evidence_excerpt` como `None` mesmo quando presentes no texto e converteu `25/02/2021` / `27/10/2020` para `2502-02-20` / `2710-10-20` (datas sintaticamente válidas no Pydantic, mas erradas). Isso confirma na prática a importância dos **exemplos *few-shot* (`prompts/cvm/s06_fewshot.txt`) na Semana 06** e da avaliação de precisão factual na **Semana 08**.
