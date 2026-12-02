"""Verificação estática do SQL da busca híbrida (roda no CI, sem banco)."""

import re

import pytest

from conftest import INIT_SQL, MIGRACAO_BUSCA_HIBRIDA


def _sql_sem_comentarios(arquivo) -> str:
    texto = re.sub(r"--[^\n]*", "", arquivo.read_text(encoding="utf-8"))
    return re.sub(r"\s+", " ", texto)


def _trecho(sql: str, padrao: str) -> str:
    m = re.search(padrao, sql, re.I)
    assert m, f"não encontrado: {padrao}"
    return m.group(0)


TRECHOS = {
    "extensão unaccent": r"CREATE EXTENSION IF NOT EXISTS unaccent;",
    "função imutável": r"CREATE OR REPLACE FUNCTION unaccent_imutavel\(.*?\);",
    "coluna tsv_lexical": r"tsv_lexical tsvector GENERATED ALWAYS AS \(.*?\) STORED",
    "índice HNSW": r"CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw .*?;",
    "índice GIN": r"CREATE INDEX IF NOT EXISTS idx_chunks_tsv_gin .*?;",
    "índice documento_id": r"CREATE INDEX IF NOT EXISTS idx_chunks_documento .*?;",
}


@pytest.mark.parametrize("nome", TRECHOS)
def test_init_sql_e_migracao_002_sao_iguais(nome):
    padrao = TRECHOS[nome]

    assert _trecho(_sql_sem_comentarios(INIT_SQL), padrao) == _trecho(
        _sql_sem_comentarios(MIGRACAO_BUSCA_HIBRIDA), padrao
    )


def test_funcao_e_declarada_imutavel():
    funcao = _trecho(_sql_sem_comentarios(INIT_SQL), TRECHOS["função imutável"])

    assert "IMMUTABLE" in funcao
    assert "'public.unaccent'::regdictionary" in funcao


def test_coluna_lexical_usa_portugues_sem_acento():
    coluna = _trecho(_sql_sem_comentarios(INIT_SQL), TRECHOS["coluna tsv_lexical"])

    assert "to_tsvector('portuguese', unaccent_imutavel(texto_chunk))" in coluna


def test_hnsw_usa_cosseno_com_parametros_do_projeto():
    indice = _trecho(_sql_sem_comentarios(INIT_SQL), TRECHOS["índice HNSW"])

    assert "USING hnsw (embedding vector_cosine_ops)" in indice
    assert "WITH (m = 16, ef_construction = 64)" in indice


def test_embedding_tem_1024_dimensoes():
    assert "embedding vector(1024)" in _sql_sem_comentarios(INIT_SQL)


def test_funcao_e_criada_antes_da_tabela_que_a_usa():
    sql = _sql_sem_comentarios(INIT_SQL)

    assert sql.index("FUNCTION unaccent_imutavel") < sql.index("CREATE TABLE IF NOT EXISTS chunks")


def test_migracao_002_e_transacional_e_idempotente():
    sql = _sql_sem_comentarios(MIGRACAO_BUSCA_HIBRIDA)

    assert sql.strip().startswith("BEGIN;") and sql.strip().endswith("COMMIT;")
    assert "ADD COLUMN IF NOT EXISTS tsv_lexical" in sql
    assert "CREATE INDEX " not in sql.replace("CREATE INDEX IF NOT EXISTS", "")
