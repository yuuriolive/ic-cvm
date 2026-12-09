"""Testes de integração do banco híbrido (Postgres + pgvector do docker-compose).

Rodam só quando o container postgres_vector está no ar (são pulados no CI). Cada teste roda dentro
de uma transação com ROLLBACK, então nada fica gravado no banco.

    docker compose up -d
    pytest tests/test_banco_integracao.py
"""

import shutil
import subprocess

import pytest

CONTAINER = "postgres_vector"
PSQL = ["psql", "-U", "rag_admin", "-d", "regulatory_db", "-v", "ON_ERROR_STOP=1", "-At", "-q"]


def _container_no_ar() -> bool:
    if shutil.which("docker") is None:
        return False
    resultado = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", CONTAINER],
        capture_output=True,
        text=True,
    )
    return resultado.stdout.strip() == "true"


pytestmark = pytest.mark.skipif(not _container_no_ar(), reason=f"container {CONTAINER} parado")


def sql(comandos: str) -> list[str]:
    """Executa os comandos numa transação desfeita no final e devolve as linhas de saída."""
    resultado = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, *PSQL],
        input=f"BEGIN;\n{comandos}\nROLLBACK;\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert resultado.returncode == 0, resultado.stderr
    return [linha for linha in resultado.stdout.splitlines() if linha]


DOCUMENTO_DE_TESTE = """
INSERT INTO documentos_regulatorios (orgao, tipo_norma, numero_norma, hash_sha256, caminho_arquivo)
VALUES ('CVM', 'Resolução', '44', repeat('a', 64), 'data_lake/raw/teste.docx');
INSERT INTO chunks_regulatorios (documento_id, hierarquia_normativa, texto_chunk, embedding)
SELECT id, 'Capítulo II > Art. 3º',
       'Cumpre ao Diretor de Relações com Investidores divulgar ato ou fato relevante.',
       array_fill(0.1, ARRAY[1024])::vector
FROM documentos_regulatorios WHERE hash_sha256 = repeat('a', 64);
INSERT INTO chunks_regulatorios (documento_id, hierarquia_normativa, texto_chunk, embedding)
SELECT id, 'Capítulo V > Art. 11',
       'As informações sobre negociações de administradores serão comunicadas à CVM.',
       array_fill(-0.1, ARRAY[1024])::vector
FROM documentos_regulatorios WHERE hash_sha256 = repeat('a', 64);
"""


# O banco pode já ter as normas reais carregadas: as buscas olham só o documento de teste.
SO_DOCUMENTO_DE_TESTE = (
    "documento_id = (SELECT id FROM documentos_regulatorios WHERE hash_sha256 = repeat('a', 64))"
)


def test_extensoes_instaladas():
    extensoes = sql("SELECT extname FROM pg_extension ORDER BY extname;")

    assert {"vector", "unaccent"} <= set(extensoes)


def test_coluna_tsv_lexical_e_gerada():
    (gerada,) = sql(
        "SELECT is_generated FROM information_schema.columns "
        "WHERE table_name = 'chunks_regulatorios' AND column_name = 'tsv_lexical';"
    )

    assert gerada == "ALWAYS"


def test_indices_hnsw_e_gin_existem():
    indices = dict(
        linha.split("|", 1)
        for linha in sql(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'chunks_regulatorios';"
        )
    )

    assert "USING hnsw (embedding vector_cosine_ops)" in indices["idx_chunks_embedding_hnsw"]
    assert "USING gin (tsv_lexical)" in indices["idx_chunks_tsv_gin"]


def test_busca_lexical_ignora_acento_e_flexao():
    linhas = sql(
        DOCUMENTO_DE_TESTE + "SELECT hierarquia_normativa FROM chunks_regulatorios "
        f"WHERE {SO_DOCUMENTO_DE_TESTE} AND "
        "tsv_lexical @@ plainto_tsquery('portuguese', unaccent_imutavel('relacoes investidor'));"
    )

    assert linhas == ["Capítulo II > Art. 3º"]


def test_busca_vetorial_ordena_por_cosseno():
    linhas = sql(
        DOCUMENTO_DE_TESTE + "SELECT hierarquia_normativa FROM chunks_regulatorios "
        f"WHERE {SO_DOCUMENTO_DE_TESTE} ORDER BY embedding <=> array_fill(0.2, ARRAY[1024])::vector LIMIT 1;"
    )

    assert linhas == ["Capítulo II > Art. 3º"]


def test_planejador_usa_os_indices():
    plano_vetorial = sql(
        "SET LOCAL enable_seqscan = off;\n"
        "EXPLAIN SELECT id FROM chunks_regulatorios "
        "ORDER BY embedding <=> array_fill(0.2, ARRAY[1024])::vector LIMIT 5;"
    )
    plano_lexical = sql(
        "SET LOCAL enable_seqscan = off;\n"
        "EXPLAIN SELECT id FROM chunks_regulatorios "
        "WHERE tsv_lexical @@ plainto_tsquery('portuguese', 'fato relevante');"
    )

    assert "idx_chunks_embedding_hnsw" in "\n".join(plano_vetorial)
    assert "idx_chunks_tsv_gin" in "\n".join(plano_lexical)
