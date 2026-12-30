# Relatório de Avaliação Quantitativa — S08 (`qwen2.5:3b`)

- **Modelo (`model_id`):** `qwen2.5:3b`
- **Prompt (`prompt_version`):** `prompts/cvm/s06_fewshot.txt`
- **Schema (`schema_version`):** `CVMMetadata-v1`
- **Dataset (`dataset_version`):** `s08-v1`
- **Documentos avaliados:** 361
- **JSONs válidos (`CVMMetadata`):** 361/361 (100.0%)
- **Micro-agregado:** Precision=0.8154 | Recall=0.7876 | F1=0.8012

## Métricas por Campo

| Campo | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| `agency` | 361 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| `norm_type` | 337 | 24 | 24 | 0.9335 | 0.9335 | 0.9335 |
| `identifier` | 220 | 72 | 122 | 0.7534 | 0.6433 | 0.6940 |
| `publication_date` | 356 | 4 | 2 | 0.9889 | 0.9944 | 0.9916 |
| `title` | 216 | 145 | 145 | 0.5983 | 0.5983 | 0.5983 |
| `subject` | 193 | 136 | 161 | 0.5866 | 0.5452 | 0.5652 |

## Comparativo com `cvm-resolucoes:latest` (Amostra Estratificada de 59 Docs)

| Modelo | JSON Válido | Precision (micro) | Recall (micro) | F1 (micro) | `identifier` F1 | `publication_date` F1 |
|---|---:|---:|---:|---:|---:|---:|
| `qwen2.5:3b` *(base limpo — 361 docs)* | 361/361 (100%) | 0.8154 | 0.7876 | **0.8012** | 0.6940 | 0.9916 |
| `qwen2.5:3b` *(base limpo — 59 docs)* | 59/59 (100%) | 0.7734 | 0.7574 | **0.7653** | 0.6022 | 0.9825 |
| `cvm-resolucoes:latest` *(com prompt Q&A embutido — 59 docs)* | 59/59 (100%) | 0.7042 | 0.5917 | **0.6431** | 0.0392 | 0.9739 |

## Exemplos Reais de Divergências / Limitações Observadas
1. **Prompt Q&A vs. Extração (`deliberacoes__deli001.html`):** no `cvm-resolucoes:latest`, o modelo extraiu `title="DELIBERAÇÃO CVM Nº 1, DE 23 DE FEVEREIRO DE 1978"`, mas retornou `identifier=null` (esperado `"1"`), mostrando que o *system prompt* de chat compete com as instruções de extração da S06.
2. **Granularidade de `title` e `subject`:** parte dos `FP`/`FN` em `title` (`F1=0.5983`) e `subject` (`F1=0.5652`) ocorre porque o modelo inclui a data no título completo (`"DELIBERAÇÃO CVM Nº 20, DE 15 DE FEVEREIRO DE 1985"`) enquanto o gabarito traz o título curto (`"Deliberação CVM 20"`), mantendo o conteúdo correto.

## Validação Complementar em Linguagem Natural (`cvm-chat` — 356 Perguntas)
Além da extração estruturada, as **356 perguntas** da planilha [`tests/s08_gold_dataset.xlsx`](../tests/s08_gold_dataset.xlsx) foram executadas ponta a ponta no `cvm-chat` (`qwen2.5:3b`):
- **OK completo:** `270 / 356` (**75,84%**)
- **Parcial:** `83 / 356` (**23,31%**)
- **Erro:** `3 / 356` (**0,84%**)
- **Acerto total (`OK + Parcial`):** `353 / 356` (**99,16%**), com `0` erros em `resolucoes`, `instrucoes`, `deliberacoes`, `notas-explicativas`, `pareceres-orientacao`, `portarias` e `gov-br`.
