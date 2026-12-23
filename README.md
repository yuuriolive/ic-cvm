# IC CVM — Data Lake, Banco Híbrido e Busca nas Normas da CVM

[![CI - Lint e Testes](https://github.com/yuuriolive/ic-cvm/actions/workflows/ci.yml/badge.svg)](https://github.com/yuuriolive/ic-cvm/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12-blue)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-336791)
![Code Style](https://img.shields.io/badge/style-ruff%20%2B%20black-000000)
![Testes](https://img.shields.io/badge/testes-160%20passando-brightgreen)

Projeto de **Iniciação Científica** sobre recuperação inteligente (**RAG**) no acervo normativo da **CVM (Comissão de Valores Mobiliários)**. Este repositório reúne a **Trilha A — Dados & Banco Vetorial**: coleta das normas, governança do Data Lake com rastreabilidade por SHA-256, estruturação hierárquica dos textos, fatiamento regulatório (*chunking*), banco híbrido PostgreSQL + `pgvector` com os embeddings do BAAI/bge-m3, busca híbrida (semântica + lexical) e uma interface web para fazer perguntas às normas.

---

## 👥 Equipe e Trilhas de Pesquisa

Por orientação do professor, cada trilha é desenvolvida como um projeto independente, e os dois serão integrados ao final.

| Pesquisador | Trilha | Onde está |
|---|---|---|
| **Yuri** | **Trilha A — Dados & Banco Vetorial**: Data Lake, manifesto, quarentena, parser estrutural, chunker, banco híbrido com embeddings, busca híbrida e interface. | Branch `main` (este README) |
| **Kelvin** | **Trilha B — IA & SLMs**: inferência local via Ollama, extração estruturada com Pydantic e modelo com trava de domínio. | Branch `kelvin`, pasta `SLM-CVM/` |

---

## 🔄 Visão Geral do Pipeline

```text
Portal da CVM (conteudo.cvm.gov.br)
        │  PDF + DOCX consolidados
        ▼
data_lake/raw/ ──► datalake_manager.py ──► data_lake/manifest.json   (catálogo por SHA-256)
        │                    └──────────► data_lake/quarantine/      (arquivos inválidos)
        ▼
separar_estrutura.py ──► data_lake/processed/<norma>.json            (capítulo > artigo > § > inciso)
        ▼
chunker.py ──► data_lake/processed/chunks/<norma>.json               (chunks com cabeçalho da norma)
        ▼
carregar_banco.py ──► Ollama (BAAI/bge-m3) ──► embedding de 1024 números por chunk
        ▼
PostgreSQL + pgvector ── índice HNSW (vetorial) + índice GIN (lexical)
        ▼
buscar.py ──► pergunta em linguagem comum ──► trechos de norma mais relevantes
        ▼
interface.py ──► página no navegador (Streamlit) para fazer as perguntas
```

Da coleta até o banco, tudo roda com um comando: `python src/pipeline_lote_piloto.py`. Depois, as perguntas são feitas pelo `buscar.py`, no terminal, ou pela interface (`streamlit run src/interface.py`).

---

## 📚 Lote Piloto

O corpus segue os **32 assuntos oficiais** do portal da CVM (ver [`docs/topicos.md`](./docs/topicos.md)). O lote piloto cobre os 6 assuntos marcados como núcleo, com **13 resoluções vigentes**, que viram **1.933 chunks**:

| Resolução CVM | Assunto(s) | Tema | Chunks |
|---|---|---|---:|
| 175/2022 | Fundos de Investimento | Marco regulatório dos fundos de investimento | 865 |
| 82/2022 | Fundos de Investimento | FI-FGTS | 47 |
| 44/2021 | Companhias Abertas | Ato ou fato relevante | 45 |
| 80/2022 | Companhias Abertas | Registro e informações periódicas dos emissores | 248 |
| 232/2025 | Companhias Abertas, Ofertas Públicas | Regime FÁCIL | 111 |
| 160/2022 | Ofertas Públicas | Ofertas públicas de distribuição | 282 |
| 161/2022 | Ofertas Públicas | Registro de coordenadores de ofertas | 40 |
| 35/2021 | Intermediários | Intermediação de operações | 119 |
| 36/2021 | Intermediários | Corretoras de mercadorias | 23 |
| 37/2021 | Intermediários | Ordens pulverizadas de venda de ações | 16 |
| 50/2021 | Cadastro de Investidores e PLD/FTP | Prevenção à lavagem de dinheiro | 91 |
| 225/2024 | Cadastro de Investidores e PLD/FTP | Cadastro de Acesso (experimental) | 22 |
| 30/2021 | Suitability | Adequação ao perfil do cliente | 24 |

A lista de normas, com URLs de origem e status de vigência, fica em [`data_lake/manifesto.csv`](./data_lake/manifesto.csv).

---

## 📁 Estrutura do Repositório

```text
ic-cvm/
├── .github/workflows/
│   └── ci.yml                    # CI: Ruff + Black + Pytest (Python 3.11 e 3.12)
├── .streamlit/
│   └── config.toml               # Interface: só localhost, sem estatísticas de uso
├── data_lake/
│   ├── manifesto.csv             # Lote piloto: normas, assuntos, URLs e vigência
│   ├── manifest.json             # Catálogo dos arquivos do raw (chave = SHA-256)
│   ├── raw/                      # Normas originais (PDF + DOCX) e dados cadastrais
│   ├── processed/                # Normas estruturadas (JSON hierárquico)
│   │   └── chunks/               # Chunks que o carregar_banco.py grava no PostgreSQL
│   ├── quarantine/               # Arquivos vazios ou corrompidos
│   └── silo/                     # Zona reservada (ainda sem uso)
├── db/
│   ├── init.sql                  # Schema completo (banco criado do zero)
│   └── migrations/               # Migrações idempotentes para bancos existentes
├── docs/
│   ├── topicos.md                # Taxonomia: os 32 assuntos oficiais da CVM
│   ├── mapeamento_fontes.md      # Fontes oficiais e formatos disponíveis
│   └── img/interface.png         # Captura de tela da interface
├── src/
│   ├── gerar_hash.py             # SHA-256 dos arquivos do raw
│   ├── datalake_manager.py       # Manifesto + quarentena
│   ├── separar_estrutura.py      # Parser hierárquico dos .docx
│   ├── chunker.py                # Chunking regulatório
│   ├── carregar_banco.py         # Embeddings bge-m3 (Ollama) + carga no PostgreSQL
│   ├── buscar.py                 # Busca híbrida: vetorial + lexical, fundidas por RRF
│   ├── interface.py              # Página de busca (Streamlit)
│   └── pipeline_lote_piloto.py   # Orquestra manifesto → parser → chunker → carga
├── tests/                        # 160 testes automatizados
├── docker-compose.yml            # PostgreSQL 16 + pgvector e Ollama
├── pyproject.toml                # Configuração de Ruff, Black e Pytest
├── requirements.txt              # Dependências do projeto (psycopg, streamlit)
└── requirements-dev.txt          # requirements.txt + lint e teste
```

---

## 🚀 Como Executar e Validar

**Pré-requisitos:** Python 3.11+ e Docker Desktop.

### 1. Ambiente Python
```powershell
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
```

### 2. Banco de dados (Docker)
```bash
docker compose up -d
```
Na primeira subida, o Postgres executa o `db/init.sql` e cria tudo. Se o volume do banco já existia de antes, aplique as migrações. Elas podem rodar mais de uma vez sem erro:
```bash
docker exec -i postgres_vector psql -U rag_admin -d regulatory_db < db/migrations/001_temas.sql
docker exec -i postgres_vector psql -U rag_admin -d regulatory_db < db/migrations/002_busca_hibrida.sql
```
Baixe também o modelo de embeddings no Ollama (uma vez só, cerca de 1,2 GB):
```bash
docker exec ollama ollama pull bge-m3
```

### 3. Pipeline do lote piloto
```bash
python src/pipeline_lote_piloto.py              # do data lake até o banco, com os embeddings
python src/pipeline_lote_piloto.py --sem-banco  # para no chunking (sem Docker)
```
Ou cada script separadamente:
```bash
python src/datalake_manager.py                              # manifest.json + quarentena
python src/separar_estrutura.py data_lake/raw/*.docx        # JSON estruturado
python src/chunker.py                                       # chunks (padrão: 1500 caracteres)
python src/chunker.py --tamanho-maximo 1200                 # outro tamanho de chunk
python src/carregar_banco.py                                # embeddings + carga no PostgreSQL
python src/carregar_banco.py --forcar                       # recalcula todos os embeddings
```

### 4. Buscar nas normas
```bash
python src/buscar.py "Quando a companhia deve divulgar fato relevante?"
python src/buscar.py "FI-FGTS" --modo lexical --k 3
python src/buscar.py "perfil do investidor" --assunto Suitability
```

### 5. Interface no navegador
```bash
streamlit run src/interface.py
```
A página abre sozinha em http://localhost:8501. Para fechar, aperte `Ctrl+C` no terminal.

### 6. Qualidade e testes
```bash
ruff check .
black --check .
pytest
```
> Os testes de integração com o banco (`tests/test_banco_integracao.py` e partes de `tests/test_carregar_banco.py`, `tests/test_buscar.py` e `tests/test_interface.py`) só rodam com o container `postgres_vector` no ar, e os testes com o bge-m3 só rodam com o Ollama no ar e o modelo baixado. Sem eles, como no CI, são pulados automaticamente. Esses testes não alteram o banco: ou só leem, ou rodam numa transação desfeita no final.

---

## 🗄️ Data Lake e Manifesto

O [`datalake_manager.py`](./src/datalake_manager.py) mantém o **`manifest.json`**, o "livro de registro" do lake. Cada arquivo válido é registrado com o seu **SHA-256 como chave**, e os metadados da norma vêm do `manifesto.csv`:

```json
"b6f0d6b751860e9937870e57173dd663495b15ef50f22f440224f2f2881c2977": {
  "nome_arquivo": "resol044consolid.pdf",
  "caminho": "data_lake/raw/resol044consolid.pdf",
  "formato": "pdf",
  "tamanho_bytes": 345944,
  "orgao": "CVM",
  "tipo_norma": "Resolução",
  "numero": "44",
  "ano": "2021",
  "assuntos": ["Companhias Abertas"],
  "status_vigencia": "VIGENTE",
  "url_origem": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol044.html",
  "registrado_em": "2026-12-01T21:59:14"
}
```

**Regras de quarentena** (o arquivo é movido para `data_lake/quarantine/` e não entra no catálogo):

| Situação | Exemplo |
|---|---|
| Arquivo vazio ou com menos de 100 bytes | download interrompido |
| PDF sem a assinatura `%PDF-` | página de erro HTML salva como `.pdf` |
| DOCX que não é zip ou não tem `word/document.xml` | arquivo truncado |

O registro é **idempotente**: rodar de novo não duplica entradas nem altera a data de quem já está no catálogo, e cópias idênticas com nomes diferentes são registradas uma única vez.

---

## 🧱 Banco Híbrido (PostgreSQL + pgvector)

| Tabela | Conteúdo |
|---|---|
| `documentos_regulatorios` | Uma linha por norma (órgão, tipo, número, vigência, SHA-256, caminho) |
| `chunks_regulatorios` | Fragmentos com `hierarquia_normativa`, `texto_chunk`, `tsv_lexical` e `embedding vector(1024)` |
| `temas` / `documento_temas` | Os 32 assuntos oficiais e a relação N:N com as normas |

Dois índices sustentam a **busca híbrida**:

| Índice | Tipo | Para quê |
|---|---|---|
| `idx_chunks_embedding_hnsw` | HNSW (`vector_cosine_ops`, `m=16`, `ef_construction=64`) | Busca semântica por similaridade de cosseno (embeddings BAAI/bge-m3, 1024 dimensões) |
| `idx_chunks_tsv_gin` | GIN sobre `tsv_lexical` | Busca exata por termos, siglas e números de artigo, em português e sem acento |

> [!NOTE]
> A coluna `tsv_lexical` é gerada com `to_tsvector('portuguese', unaccent_imutavel(texto_chunk))`. O wrapper `unaccent_imutavel` é necessário porque `unaccent()` não é `IMMUTABLE`, e o Postgres recusa funções assim em colunas geradas (`generation expression is not immutable`).

Exemplos de consulta:
```sql
-- Lexical: acha "Relações com Investidores" mesmo digitando sem acento
SELECT hierarquia_normativa FROM chunks_regulatorios
WHERE tsv_lexical @@ plainto_tsquery('portuguese', unaccent_imutavel('relacoes investidor'));

-- Vetorial: os 5 chunks mais próximos de um embedding de consulta
SELECT hierarquia_normativa FROM chunks_regulatorios
ORDER BY embedding <=> '[...]'::vector LIMIT 5;
```

---

## ✂️ Chunking Regulatório

O [`chunker.py`](./src/chunker.py) parte da estrutura extraída pelo [`separar_estrutura.py`](./src/separar_estrutura.py) e respeita a lógica do texto normativo:

- **A unidade de corte é o artigo**: caput, parágrafos, incisos e alíneas ficam juntos enquanto couberem no limite (1.500 caracteres por padrão).
- **Todo chunk começa com um cabeçalho** que traz a norma e o caminho hierárquico, com o título do capítulo ou seção.
- **Artigos longos** são divididos entre dispositivos, nunca no meio de um inciso, e os pedaços seguintes repetem o caput para não perder o contexto.
- **Trechos gigantes**, como as tabelas dos anexos, são quebrados por linha e, se preciso, por frase.
- **Redação revogada** (texto tachado no `.docx`) e dispositivos `REVOGADO` são descartados. As notas de alteração vão para o campo `notas`.
- **A ementa vira um chunk próprio**, o que ajuda em perguntas do tipo "qual norma trata de X?".

Exemplo real (Resolução CVM 44/2021):
```json
{
  "ordem": 3,
  "hierarquia_normativa": "Capítulo I > Art. 1º",
  "num_caracteres": 531,
  "texto_chunk": "Resolução CVM nº 44/2021 | CAPÍTULO I – ÂMBITO E FINALIDADE > Art. 1º\nArt. 1º Esta Resolução dispõe sobre:\nI – a divulgação de informações sobre ato ou fato relevante;\nII – a negociação de valores mobiliários na pendência de ato ou fato relevante não divulgado; e\nIII – a divulgação de informações sobre a negociação de valores mobiliários.\nParágrafo único. Esta Resolução não se aplica às companhias securitizadoras ...",
  "trechos": [3, 4, 5, 6, 7],
  "notas": ["Parágrafo único incluído pela Resolução CVM nº 60, de 23 de dezembro de 2021."]
}
```

Cada arquivo em `data_lake/processed/chunks/` traz também um bloco `"documento"` com os campos de `documentos_regulatorios` (órgão, tipo, número, vigência, assuntos, SHA-256 e caminho do arquivo), que o `carregar_banco.py` usa na carga.

---

## 🧮 Embeddings e Carga no Banco

O [`carregar_banco.py`](./src/carregar_banco.py) é o último passo do pipeline. Para cada norma em `data_lake/processed/chunks/`:

1. grava a norma em `documentos_regulatorios`, usando o SHA-256 como chave;
2. gera o **embedding** de cada chunk com o **BAAI/bge-m3** no Ollama. O embedding é uma lista de 1.024 números que representa o sentido do texto, e textos de sentido parecido ficam com números parecidos;
3. grava os chunks e os vetores em `chunks_regulatorios`. A coluna `tsv_lexical` é preenchida pelo próprio Postgres;
4. liga a norma aos seus assuntos em `documento_temas`.

A carga é **idempotente**. Se os chunks no banco já são iguais aos do arquivo, nada é recalculado: a primeira carga das 13 normas leva cerca de 10 minutos em CPU, e as seguintes levam cerca de 1 segundo. Se o chunking mudar, os chunks antigos da norma são trocados pelos novos. Cada norma é gravada numa transação própria.

Resultado do lote piloto: **13 normas, 1.933 chunks, 1.933 com embedding.** Teste rápido de busca semântica, com perguntas que não usam as palavras da norma:

| Pergunta | 1º resultado |
|---|---|
| Quando a empresa tem que avisar o mercado sobre um acontecimento importante? | Res. CVM 44 › Capítulo III › Art. 5º (fato relevante) |
| Quais cuidados a corretora deve ter para saber se o investimento combina com o perfil do cliente? | Res. CVM 30 › Capítulo II › Art. 3º (suitability) |
| O que fazer para prevenir lavagem de dinheiro? | Res. CVM 50 › Capítulo I › Art. 1º (PLD/FTP) |

---

## 🔎 Busca Híbrida

O [`buscar.py`](./src/buscar.py) recebe uma pergunta e devolve os `k` trechos mais relevantes, com a norma, o caminho hierárquico, os assuntos e de qual busca cada trecho veio.

| Modo | Como funciona | Bom para |
|---|---|---|
| `vetorial` | Embedding da pergunta (bge-m3) comparado com o dos chunks por cosseno, via índice HNSW | Perguntas em linguagem comum, com palavras diferentes das da norma |
| `lexical` | Palavras da pergunta, sem acento e reduzidas ao radical, procuradas no `tsv_lexical` via índice GIN, ordenadas por `ts_rank_cd` | Termos exatos, siglas e nomes técnicos ("FI-FGTS", "formulário de referência") |
| `hibrida` (padrão) | As duas listas juntadas pela **Reciprocal Rank Fusion**: cada trecho soma `peso / (60 + posição)` em cada lista | Uso geral |

Filtros: `--assunto` restringe a busca a um ou mais assuntos (tabela `temas`), e por padrão só entram normas vigentes (`--incluir-revogadas` muda isso).

Na fusão, a busca lexical entra com **peso 0,5**. Num teste com 23 perguntas sobre o lote piloto (15 em linguagem comum e 8 com termos exatos), medindo se a norma certa vem em 1º lugar:

| Busca | Acertos em 1º lugar | Norma certa entre os 3 primeiros |
|---|---|---|
| Só vetorial | 22/23 | 23/23 |
| Só lexical | 15/23 | 19/23 |
| Híbrida, pesos iguais | 20/23 | 23/23 |
| **Híbrida, lexical com peso 0,5** | **22/23** | **23/23** |

Com pesos iguais, trechos longos que repetem palavras comuns da pergunta ("mercado", "empresa") passam na frente. O bge-m3 já acerta bem sozinho neste lote, e a parte lexical fica como reforço para termos exatos. Esse teste mede só a norma, não o artigo exato.

Artigos longos ficam divididos em vários chunks com a mesma hierarquia. Por isso, cada resultado informa qual parte do artigo ele é ("parte 2 de 3"), e a interface mostra isso no título.

---

## 🖥️ Interface

O [`interface.py`](./src/interface.py) é uma página feita com **Streamlit**, que usa o `buscar.py` por baixo. A pessoa digita a pergunta e vê os trechos mais relevantes:

![Interface de busca nas normas da CVM](./docs/img/interface.png)

- Cada resultado mostra a **norma**, o **artigo** (com o capítulo e a seção), o **assunto**, o texto do trecho e um link para a página oficial da norma no site da CVM, que vem do `manifest.json`.
- A última linha de cada resultado diz em qual busca ele apareceu e em que posição, por exemplo "busca por sentido (1º lugar, similaridade 0,73) e busca por palavras (2º lugar)".
- Na barra lateral, dá para escolher o tipo de busca (híbrida, por sentido ou por palavras), quantos trechos mostrar, filtrar por assunto e incluir normas não vigentes.
- A pergunta fica no endereço da página (`?pergunta=...`). Assim, atualizar a página não perde a busca, e o link de uma pesquisa pode ser guardado.
- Se o banco ou o Ollama estiverem fora do ar, a página explica o que fazer. Sem o Ollama, a busca por palavras continua funcionando.

O [`.streamlit/config.toml`](./.streamlit/config.toml) deixa a página acessível só neste computador e desliga o envio de estatísticas de uso ao Streamlit.

---

## ⚙️ Integração Contínua (CI)

O pipeline do **GitHub Actions** ([`.github/workflows/ci.yml`](./.github/workflows/ci.yml)) roda em todo `push` e `pull_request` para a `main`:

| Job | Ferramentas |
|---|---|
| **`lint`** | `ruff check`, `black --check` |
| **`testes`** | `pytest` em Python 3.11 e 3.12 |

| Arquivo de teste | O que valida |
|---|---|
| `test_gerar_hash.py` | Cálculo do SHA-256 |
| `test_manifesto.py` | Consistência do `manifesto.csv` (assuntos oficiais, arquivos baixados) |
| `test_datalake_manager.py` | Quarentena, registro por hash, metadados e idempotência |
| `test_separar_estrutura.py` | Hierarquia, redação revogada, notas, ementa e assinatura |
| `test_chunker.py` | Regras de corte e cobertura total das 13 normas reais |
| `test_temas_sql.py` | Seed dos 32 assuntos oficiais |
| `test_busca_hibrida_sql.py` | Igualdade entre `init.sql` e a migração 002 |
| `test_banco_integracao.py` | Extensões, índices, busca lexical, busca vetorial e uso dos índices pelo Postgres |
| `test_carregar_banco.py` | Chamada ao Ollama, carga de uma norma real, temas, idempotência, recarga após novo chunking e proximidade semântica do bge-m3 |
| `test_buscar.py` | Fusão RRF com pesos, busca vetorial, lexical (acento e siglas), filtro por assunto, modo híbrido, partes de artigos divididos e perguntas reais com o bge-m3 |
| `test_interface.py` | Formatação do texto das normas, link oficial e a página inteira rodando no `AppTest` do Streamlit (busca, opções, exemplos, erros), com busca falsa e com o banco real |
