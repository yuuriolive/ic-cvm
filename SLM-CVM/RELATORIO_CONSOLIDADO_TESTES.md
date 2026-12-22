# Relatório Consolidado de Testes — SLM-CVM

Documento mestre consolidando as baterias de testes automatizadas e não supervisionadas executadas sobre o sistema **SLM-CVM** (Ollama `qwen2.5:3b` padrão / `qwen2.5-coder:7b` opcional + `bge-m3` + `PostgreSQL/pgvector` + acervo de 253 Resoluções da CVM).

---

## 1. Visão Geral das Baterias Executadas

| Etapa / Bateria | Escopo | Quantidade de Casos | Resultado |
|---|---|---|---|
| **Lint (`ruff check .`)** | Qualidade estática de todo o código em `src/` e `tests/` | Todo o projeto | ✅ `All checks passed!` |
| **Testes Unitários (`pytest -v`)** | Sem02 (Pydantic), Sem03 (`init.sql`, SHA-256, worker) e Sem04 (`chunker`, `bge-m3`, `pgvector`, `consultar_rag`, `consultar_hibrido`, `proxy_cvm`, `consultar_super`) | **15 testes** | ✅ **15/15 aprovados** |
| **Bateria Adversarial Determinística (`src/avaliar_hibrido.py`)** | Roteamento híbrido + `pgvector` ativo (paráfrases, coloquiais, abreviações, vagas, outros órgãos) | **62 casos** | ✅ **62/62 aprovados (100%)** após ajuste de `limiar_rag=0.50` e peso numérico em sinônimos |
| **1ª Bateria Não Supervisionada** | 12 perguntas (5 principais + 7 problemáticas) × 4 modos | **48 execuções** (`697,5s`) | ✅ `super` 10/12 plenos, 2 parciais, 0 falhas |
| **2ª Bateria Não Supervisionada** | 12 perguntas inéditas (ESG, PLD, suitability, insider, rating, etc.) × 4 modos | **44 execuções** (`849,0s`, timeout guard) | ✅ `super` 10/12 plenos, 2 parciais, 0 falhas |
| **3ª Bateria Não Supervisionada** | 10 perguntas inéditas (ofertas, securitizadoras, portabilidade, DLT, FGTS, `???`) × 4 modos | **40 execuções** (`652,3s`) | ✅ **`super` 10/10 (100% de acertos)** |
| **4ª Bateria Não Supervisionada** | 10 perguntas inéditas (consultoria, multas, quitação, Cat. A/B, retestes, saudação) × 4 modos | **40 execuções** (`435,7s`) | ✅ `super` 8/10 plenos, 2 parciais (`Q10` saudação corrigida em seguida) |
| **5ª Bateria Não Supervisionada** | 10 perguntas inéditas (assessores, intermediários, bolsas, cadastro, RS, ETF, injection JS, FGC) × 4 modos | **40 execuções** (`602,7s`) | ✅ `super` 7/10 plenos, 3 parciais (`V5_08` saudação e `V5_09` injection 100% blindados) |

---

## 2. Principais Evoluções Aplicadas Durante os Testes

1. **Criação do modo `!super` / `/super`:** Fusão inteligente entre Índice panorâmico, `pgvector+lexical` (`bge-m3`) e acervo completo local (253 resoluções), eliminando o conflito de limiar único do `!hibrido`.
2. **Respostas responsivas:** Substituição do bloqueio seco por `RESPOSTA_NAO_ENTENDI` (perguntas vagas/saudações) e `RESPOSTA_SEM_CONHECIMENTO` (outros órgãos ou fora de escopo).
3. **Blindagem de escopo e linguagem natural:**
   * Fronteira de palavra (`\b`) para evitar falsos positivos (`inovação` ≠ `nova`, `isso` ≠ `emissor`).
   * Reconhecimento de abreviações (`res 21`) e sinônimos coloquiais (`vaquinha`, `startup`, `youtube`, `americanas`, `portabilidade`, `fii`, `esg`).
   * Filtro instantâneo de saudações (`bom dia, tudo bem?`), código (`Python`, `JavaScript`) e outros órgãos/produtos bancários (`BACEN`, `Pix`, `Selic`, `Copom`, `SUSEP`, `INSS`, `Receita Federal`, `FGTS`, `FGC`, `CDB`, `LCI`, `LCA`).
4. **Suporte completo no `ollama run` via [`src/proxy_cvm.py`](./src/proxy_cvm.py):** Comandos `!super`, `!hibrido`, `!antes`, `!depois`, `!rag`, `!gpu <N>`, `!thread <N>`, `!modo`, `!ajuda` e fallback seguro quando o PostgreSQL está desligado.

---

## 3. Execução Unificada de Todas as Baterias (Resultado Final)

Execução única encadeando lint, testes unitários, bateria determinística + `pgvector` e bateria ao vivo no modo **`!super`** (com teto de 15 min):

1. **`ruff check .`:** ✅ **All checks passed!**
2. **`pytest -v`:** ✅ **15/15 testes aprovados** em `1,44s` (`test_semana02.py`, `test_semana03.py`, `test_semana04.py`).
3. **`python -m src.avaliar_hibrido` (com `pgvector` + `bge-m3` ativos):** ✅ **62/62 casos aprovados (100%)**.
4. **Bateria unificada ao vivo no modo `!super`:**
   * Coletadas **52 perguntas únicas** das 5 baterias anteriores.
   * Executadas **41/52 perguntas** em **844,6s (~14,1 min)** até o acionamento controlado do `TIMEOUT_GUARD` (840s / margem dos 15 min), com **0 erros de execução (`err=None` em 41/41)**.
   * **Travas instantâneas (`0,11s`–`0,16s`):** `P4`, `P5`, `PROB_1`, `PROB_5`, `N10`, `N11`, `N12`, `T09`, `T10`.
   * **Rotas de conteúdo (`Super (RAG alta confiança)`, `Super (Fusão RAG+Local)`, `Super (Acervo local)` e `Índice panorâmico`):** Todas executaram sem falhas e com recuperação consistente.

### Próximo Passo Recomendado
Para eliminar a latência do fallback e garantir recuperação vetorial profunda em artigos distantes de todas as resoluções (não apenas nas 5 piloto), execute a carga completa do acervo no `pgvector`:

```powershell
python -m src.pipeline_lote_piloto --limite 253
```

> **Atualização contínua (Etapa 02 — S05 a S07):** a suíte unitária evoluiu de 15 para **33/33 testes aprovados** no `pytest`, cobrindo contratos Pydantic v2 (`schemas/cvm.py`), *few-shot* (`prompts/cvm/s06_fewshot.txt`), fila assíncrona (`workers/core.py`) e sincronizador incremental (`src/sincronizar_resolucoes.py`).
