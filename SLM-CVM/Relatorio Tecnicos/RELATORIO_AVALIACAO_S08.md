# Relatório de Avaliação Quantitativa — S08 (`cvm-resolucoes:latest`)

- **Modelo (`model_id`):** `cvm-resolucoes:latest`
- **Prompt (`prompt_version`):** `prompts/cvm/s06_fewshot.txt`
- **Schema (`schema_version`):** `CVMMetadata-v1`
- **Dataset (`dataset_version`):** `s08-v1`
- **Documentos avaliados:** 59
- **JSONs válidos (`CVMMetadata`):** 59/59 (100.0%)
- **Micro-agregado:** Precision=0.7042 | Recall=0.5917 | F1=0.6431

## Métricas por Campo

| Campo | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| `agency` | 59 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| `norm_type` | 45 | 14 | 14 | 0.7627 | 0.7627 | 0.7627 |
| `identifier` | 1 | 1 | 48 | 0.5000 | 0.0204 | 0.0392 |
| `publication_date` | 56 | 3 | 0 | 0.9492 | 1.0000 | 0.9739 |
| `title` | 11 | 48 | 48 | 0.1864 | 0.1864 | 0.1864 |
| `subject` | 28 | 18 | 28 | 0.6087 | 0.5000 | 0.5490 |

## Comparativo Empírico: `cvm-resolucoes:latest` vs. `qwen2.5:3b` (Mesma Amostra de 59 Docs)

| Modelo | JSON Válido | Precision (micro) | Recall (micro) | F1 (micro) | `identifier` F1 | `publication_date` F1 |
|---|---:|---:|---:|---:|---:|---:|
| `cvm-resolucoes:latest` *(com prompt Q&A embutido)* | 59/59 (100%) | 0.7042 | 0.5917 | 0.6431 | 0.0392 | 0.9739 |
| `qwen2.5:3b` *(modelo base limpo)* | 59/59 (100%) | 0.7734 | 0.7574 | 0.7653 | 0.6022 | 0.9825 |

> **Conclusão técnica:** o *system prompt* de Q&A embutido em `cvm-resolucoes:latest` compete com as instruções de extração da S06 e derruba o preenchimento de `identifier` (muitos falsos negativos). Para extração estruturada em lote, o modelo base limpo (`qwen2.5:3b`) obteve +0,1222 de F1 micro.

## Exemplos Reais de Erros Observados (`cvm-resolucoes:latest`)
1. **`deliberacoes__deli001.html` (`Deliberação CVM 1`):** extraiu `title="DELIBERAÇÃO CVM Nº 1, DE 23 DE FEVEREIRO DE 1978"`, mas retornou `identifier=null` (esperado `"1"`).
2. **`deliberacoes__deli020.html` (`Deliberação CVM 20`):** extraiu `title="DELIBERAÇÃO CVM Nº 20, DE 15 DE FEVEREIRO DE 1985"` e `subject` correto, mas retornou `identifier=null` (esperado `"20"`).
