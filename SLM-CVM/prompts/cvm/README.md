# Prompts Few-Shot de Extração Regulatória — CVM (`S06`)

Documentação técnica do template versionado [`s06_fewshot.txt`](./s06_fewshot.txt), desenvolvido na **Semana 06 (`UC02`)** para extração estruturada de metadados da Comissão de Valores Mobiliários (CVM) com **Small Language Models (SLMs)** locais.

---

## 1. Objetivo e Papel na Arquitetura

Na etapa anterior (**S05**), definiu-se o contrato estrito [`CVMMetadata`](../../schemas/cvm.py) em **Pydantic v2** (`extra="forbid"`). Nos testes *zero-shot* com o modelo padrão **`qwen2.5:3b`**, o schema garantiu a estrutura sintática do JSON, mas o modelo ainda omitia identificadores, deixava evidências nulas e invertia dígitos de datas.

O template **S06** resolve essa lacuna combinando:
- **Guided Decoding:** envio do schema oficial (`format=CVMMetadata.model_json_schema()`) com `temperature=0`;
- **Few-Shot Prompting:** inclusão de **2 exemplos comentados** (um completo e outro com campos ausentes) que ensinam *o que preencher*, *como formatar* e *quando retornar `null`*.

```text
[URL + Trecho CVM]
        │
        ▼
[prompts/cvm/s06_fewshot.txt]  (Regras + 2 exemplos comentados)
        │
        ▼
[Ollama: qwen2.5:3b]           (format=CVMMetadata.model_json_schema(), temp=0)
        │
        ▼
[CVMMetadata.model_validate_json()]  ──► JSON validado ou ValidationError
```

---

## 2. Anatomia do Template (`s06_fewshot.txt`)

| Seção | Função |
|---|---|
| **Regras Obrigatórias** | Fixa `agency="CVM"`, exige cópia literal de `source_url` e `norm_type`, formato ISO `YYYY-MM-DD` para datas e `null` explícito quando ausente. |
| **Exemplo Few-Shot 1 (Oficial)** | Demonstra extração completa sobre a **Resolução CVM nº 21** (`2021-02-25`), com justificativa campo a campo. |
| **Exemplo Few-Shot 2 (Ilustrativo)** | Demonstra caso sem número, sem data e sem participante regulado, ensinando que `identifier`, `publication_date` e `market_participant` devem ser `null` (sem inferência). |
| **Placeholders** | `{{SOURCE_URL}}` e `{{TEXT}}` (delimitadores duplos para evitar conflito com as chaves `{}` dos JSONs de exemplo). |

---

## 3. Como Executar

### Uso via Linha de Comando

```powershell
# Bateria completa de validação da S06 (5 casos no qwen2.5:3b)
python -m src.extrair_s06_fewshot --bateria

# Extração unitária de um trecho
python -m src.extrair_s06_fewshot `
  --url "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol175.html" `
  --texto "RESOLUÇÃO CVM Nº 175, DE 23 DE DEZEMBRO DE 2022..."
```

### Uso Programático em Python

```python
from src.extrair_s06_fewshot import extrair_metadados_s06

meta = extrair_metadados_s06(
    source_url="https://conteudo.cvm.gov.br/legislacao/resolucoes/resol021.html",
    text="RESOLUÇÃO CVM Nº 21, DE 25 DE FEVEREIRO DE 2021...",
)
print(meta.model_dump_json(indent=2))
```

---

## 4. Comparativo Empírico: *Zero-Shot* (S05) vs. *Few-Shot* (S06)

Resultados medidos localmente no modelo padrão **`qwen2.5:3b`** (`http://127.0.0.1:11434`):

| Critério | *Zero-Shot* (`S05`) | *Few-Shot* (`S06`) |
|---|---|---|
| **Validade sintática (`CVMMetadata`)** | `5/5` JSONs válidos | `5/5` JSONs válidos |
| **Preservação de `identifier`** | Omitia identificadores (`null` indevido) | Extraído corretamente (`"21"`, `"17"`, `"175"`, `"1"`) |
| **Datas (`YYYY-MM-DD`)** | Inversões ocasionais | Extraídas sem inversões (`2021-02-25`, `2022-12-23`, `2024-01-10`) |
| **Preservação de `null` quando ausente** | Preservado | Preservado (`resol017`, minuta sem número e ofício sem participante) |

### Limitações Documentadas
- **Conservadorismo em `market_participant`:** no caso `resol017_sem_data_explicita`, embora `"agente fiduciário"` estivesse presente no trecho, o `qwen2.5:3b` retornou `null` por cautela contra alucinação (falso negativo).
- **Escopo estatístico:** a S06 valida qualidade qualitativa e aderência ao contrato; a medição formal de **TP / FP / FN**, precisão por campo, recall e F1 sobre **50 documentos por espécie** pertence à **Semana 08 (`S08`)**.

---

## 5. Testes Automatizados

A suíte [`tests/test_s06_fewshot.py`](../../tests/test_s06_fewshot.py) valida sem dependência de rede:
- Existência do template e presença dos dois exemplos *few-shot*;
- Substituição correta de `{{SOURCE_URL}}` e `{{TEXT}}`;
- Aceitação de campos preenchidos e campos `null` via `CVMMetadata.model_validate_json()`;
- Rejeição de campos extras (`extra="forbid"`);
- Integração ponta a ponta com cliente Ollama mockado.

```powershell
python -m pytest tests/test_s06_fewshot.py -v
```
