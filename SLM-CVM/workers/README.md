# Serviço de Fila e Workers Assíncronos — CVM (`S07`)

Documentação técnica do pacote [`workers/`](./), desenvolvido na **Semana 07 (`UC02`)** para processar lotes de documentos da CVM de forma assíncrona, concorrente e resiliente a falhas individuais.

---

## 1. Objetivo e Papel na Arquitetura

Antes da **S07**, o processamento em lote era síncrono e sequencial: uma falha de rede ou um JSON inválido interrompia o lote inteiro e bloqueava o fluxo de execução.

O pacote `workers/` resolve isso separando a infraestrutura genérica de fila do adaptador específico da CVM:
- **[`workers/core.py`](./core.py):** motor genérico reutilizável baseado em `asyncio.Queue` (mesmo contrato adotado entre trilhas).
- **[`workers/cvm_worker.py`](./cvm_worker.py):** adaptador da CVM que conecta **S05** ([`CVMMetadata`](../schemas/cvm.py)) + **S06** ([`extrair_metadados_s06`](../src/extrair_s06_fewshot.py)) + **Ollama** (`qwen2.5:3b`).

```text
[Lista de Documentos / JobSpec]
              │
              ▼
    [asyncio.Queue]  (concurrency configurável)
        │       │
        ▼       ▼
  [Worker 1] [Worker 2]  ──► asyncio.to_thread (não trava o event loop)
        │       │
        ├──► Sucesso ──────────────────► JobResult(status="completed", output, duration_ms)
        └──► Erro / ValidationError ───► JobResult(status="failed", error)  [fila continua]
```

---

## 2. Garantias de Concorrência e Persistência

| Mecanismo | Comportamento Implementado |
|---|---|
| **Isolamento de falhas** | Exceções de validação (`ValidationError`) ou negócio (`ValueError`) marcam apenas o job atual como `failed`; os demais itens continuam normalmente. |
| **Prevenção de deadlock** | `queue.task_done()` é executado sempre no bloco `finally`; `queue.join()` e as tarefas dos workers são coordenados via `asyncio.wait(..., return_when=asyncio.FIRST_COMPLETED)` (sem marcadores `None` que travariam em cancelamentos). |
| **Cancelamento limpo** | `asyncio.CancelledError` nunca é engolido e é propagado imediatamente. |
| **Chamada síncrona segura** | O cliente Ollama roda dentro de `asyncio.to_thread`, evitando bloquear o *event loop*. |
| **Persistência em memória** | A `asyncio.Queue` vive em memória; se o processo encerrar antes de concluir, jobs pendentes são perdidos (durabilidade entre reinícios requer persistência em PostgreSQL/broker). |

---

## 3. Como Executar

### Demonstração Local (com erro controlado e delay visual)

```powershell
# Executa 2 jobs válidos + 1 job com JSON inválido (delay de 0.5s por item)
python -m workers.cvm_worker --demo --delay 0.5 --concurrency 1
```

### Amostra Real com Ollama (`qwen2.5:3b`)

```powershell
# Executa N casos reais da bateria S06 através da fila assíncrona
python -m workers.cvm_worker --amostra 3 --concurrency 2 --delay 0
```

### Uso Programático em Python

```python
import asyncio
from workers.cvm_worker import processar_lote_cvm

docs = [
    {
        "id": "resol175",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol175.html",
        "text": "RESOLUÇÃO CVM Nº 175, DE 23 DE DEZEMBRO DE 2022...",
    }
]
resultados = asyncio.run(processar_lote_cvm(docs, concurrency=2))
for r in resultados:
    print(r.job_id, r.status, r.duration_ms, r.error)
```

---

## 4. Testes Automatizados

A suíte [`tests/test_s07_worker.py`](../tests/test_s07_worker.py) valida:
- Execução com ao menos 2 jobs terminando `completed`;
- Job com `ValueError` e job com JSON inválido (`extra="forbid"`) terminando `failed` sem derrubar os demais itens da fila;
- Integração de `processar_lote_cvm` com cliente Ollama mockado;
- Propagação explícita de `asyncio.CancelledError` sem deadlock.

```powershell
python -m pytest tests/test_s07_worker.py -v
```
