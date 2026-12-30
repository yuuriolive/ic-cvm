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
