"""Embeddings (BAAI/bge-m3 via Ollama) e carga dos chunks no banco híbrido PostgreSQL + pgvector.

Lê os arquivos de data_lake/processed/chunks/ (saída do chunker) e, para cada norma:

1. grava (ou atualiza) a linha em ``documentos_regulatorios``, usando o SHA-256 como chave;
2. gera o embedding de cada chunk com o bge-m3 (1024 dimensões) rodando no Ollama;
3. grava os chunks em ``chunks_regulatorios`` (a coluna ``tsv_lexical`` é gerada pelo Postgres);
4. liga a norma aos seus assuntos em ``documento_temas``.

A carga é idempotente: se os chunks de uma norma no banco já são iguais aos do arquivo, nada é
recalculado. Se o chunking mudou, os chunks antigos da norma são trocados pelos novos. Cada norma é
gravada numa transação própria.

Pré-requisitos::

    docker compose up -d
    docker exec ollama ollama pull bge-m3

Uso::

    python src/carregar_banco.py
    python src/carregar_banco.py --forcar     # recalcula os embeddings de todas as normas
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

from chunker import PASTA_CHUNKS

DSN_PADRAO = os.environ.get(
    "DATABASE_URL", "postgresql://rag_admin:rag_password@localhost:5432/regulatory_db"
)
OLLAMA_URL_PADRAO = os.environ.get("OLLAMA_URL", "http://localhost:11434")
MODELO_EMBEDDING = "bge-m3"
DIMENSOES = 1024  # tamanho da coluna embedding vector(1024)
TAMANHO_LOTE = 32  # chunks por requisição ao Ollama

GeradorEmbeddings = Callable[[list[str]], list[list[float]]]


# ---------------------------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------------------------


def _post_json(url: str, corpo: dict, timeout: float) -> dict:
    requisicao = urllib.request.Request(
        url,
        data=json.dumps(corpo).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
        return json.loads(resposta.read().decode("utf-8"))


def gerar_embeddings_ollama(
    textos: list[str],
    modelo: str = MODELO_EMBEDDING,
    url: str = OLLAMA_URL_PADRAO,
    timeout: float = 600,
) -> list[list[float]]:
    """Devolve um vetor de ``DIMENSOES`` números para cada texto, na mesma ordem."""
    try:
        resposta = _post_json(
            f"{url.rstrip('/')}/api/embed", {"model": modelo, "input": textos}, timeout
        )
    except urllib.error.HTTPError as erro:
        detalhe = erro.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Ollama recusou o pedido ({erro.code}): {detalhe}. "
            f"O modelo foi baixado? docker exec ollama ollama pull {modelo}"
        ) from erro
    except urllib.error.URLError as erro:
        raise RuntimeError(
            f"Ollama fora do ar em {url} ({erro.reason}). Rode: docker compose up -d"
        ) from erro

    vetores = resposta.get("embeddings", [])
    if len(vetores) != len(textos):
        raise RuntimeError(f"Ollama devolveu {len(vetores)} vetores para {len(textos)} textos.")
    for vetor in vetores:
        if len(vetor) != DIMENSOES:
            raise RuntimeError(
                f"O modelo {modelo} gerou {len(vetor)} dimensões; o banco espera {DIMENSOES}."
            )
    return vetores


def em_lotes(itens: Sequence, tamanho: int) -> Iterator[Sequence]:
    """Divide ``itens`` em pedaços de até ``tamanho`` elementos."""
    if tamanho < 1:
        raise ValueError("tamanho do lote deve ser >= 1")
    for inicio in range(0, len(itens), tamanho):
        yield itens[inicio : inicio + tamanho]


def vetor_para_pgvector(vetor: Sequence[float]) -> str:
    """Formato de texto aceito pelo tipo ``vector`` do pgvector: ``[0.1,0.2,...]``."""
    return "[" + ",".join(repr(float(valor)) for valor in vetor) + "]"


# ---------------------------------------------------------------------------------------------
# Carga no banco
# ---------------------------------------------------------------------------------------------


def ler_arquivo_chunks(caminho: Path) -> dict:
    return json.loads(Path(caminho).read_text(encoding="utf-8"))


def _gravar_documento(cursor, documento: dict) -> int:
    cursor.execute(
        """
        INSERT INTO documentos_regulatorios
            (orgao, tipo_norma, numero_norma, status_vigencia, hash_sha256, caminho_arquivo)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (hash_sha256) DO UPDATE SET
            orgao = EXCLUDED.orgao,
            tipo_norma = EXCLUDED.tipo_norma,
            numero_norma = EXCLUDED.numero_norma,
            status_vigencia = EXCLUDED.status_vigencia,
            caminho_arquivo = EXCLUDED.caminho_arquivo
        RETURNING id
        """,
        (
            documento["orgao"],
            documento["tipo_norma"],
            documento["numero_norma"],
            documento["status_vigencia"],
            documento["hash_sha256"],
            documento["caminho_arquivo"],
        ),
    )
    return cursor.fetchone()[0]


def _chunks_no_banco(cursor, documento_id: int) -> list[tuple[str, str, bool]]:
    cursor.execute(
        "SELECT hierarquia_normativa, texto_chunk, embedding IS NOT NULL "
        "FROM chunks_regulatorios WHERE documento_id = %s ORDER BY id",
        (documento_id,),
    )
    return cursor.fetchall()


def _gravar_temas(cursor, documento_id: int, assuntos: list[str]) -> None:
    cursor.execute("SELECT nome, id FROM temas WHERE nome = ANY(%s)", (assuntos,))
    ids = dict(cursor.fetchall())
    faltando = sorted(set(assuntos) - set(ids))
    if faltando:
        raise ValueError(f"Assuntos fora da tabela temas: {faltando}")
    cursor.execute("DELETE FROM documento_temas WHERE documento_id = %s", (documento_id,))
    cursor.executemany(
        "INSERT INTO documento_temas (documento_id, tema_id) VALUES (%s, %s)",
        [(documento_id, ids[nome]) for nome in assuntos],
    )


def carregar_documento(
    conexao,
    dados: dict,
    gerar_embeddings: GeradorEmbeddings,
    tamanho_lote: int = TAMANHO_LOTE,
    forcar: bool = False,
) -> dict:
    """Grava uma norma (saída do chunker) no banco. Não faz commit: isso fica com quem chama."""
    documento = dados["documento"]
    chunks = dados["chunks"]
    novos = [(c["hierarquia_normativa"], c["texto_chunk"]) for c in chunks]

    with conexao.cursor() as cursor:
        documento_id = _gravar_documento(cursor, documento)
        _gravar_temas(cursor, documento_id, documento["assuntos"])

        existentes = _chunks_no_banco(cursor, documento_id)
        inalterado = [(h, t) for h, t, _ in existentes] == novos and all(
            tem_vetor for _, _, tem_vetor in existentes
        )
        if inalterado and not forcar:
            return {
                "norma": documento["norma"],
                "documento_id": documento_id,
                "chunks": len(chunks),
                "status": "inalterado",
            }

        vetores: list[list[float]] = []
        for lote in em_lotes([texto for _, texto in novos], tamanho_lote):
            vetores.extend(gerar_embeddings(list(lote)))
            print(f"[CARGA]   {documento['norma']}: {len(vetores)}/{len(novos)} embeddings")
        if len(vetores) != len(novos):
            raise RuntimeError(f"{len(vetores)} embeddings para {len(novos)} chunks.")

        cursor.execute("DELETE FROM chunks_regulatorios WHERE documento_id = %s", (documento_id,))
        cursor.executemany(
            "INSERT INTO chunks_regulatorios "
            "(documento_id, hierarquia_normativa, texto_chunk, embedding) "
            "VALUES (%s, %s, %s, %s::vector)",
            [
                (documento_id, hierarquia, texto, vetor_para_pgvector(vetor))
                for (hierarquia, texto), vetor in zip(novos, vetores, strict=True)
            ],
        )

    return {
        "norma": documento["norma"],
        "documento_id": documento_id,
        "chunks": len(chunks),
        "status": "atualizado" if existentes else "novo",
    }


def carregar_pasta(
    pasta: Path = PASTA_CHUNKS,
    dsn: str = DSN_PADRAO,
    gerar_embeddings: GeradorEmbeddings = gerar_embeddings_ollama,
    tamanho_lote: int = TAMANHO_LOTE,
    forcar: bool = False,
) -> list[dict]:
    """Carrega todos os ``*.json`` da pasta; cada norma é confirmada (commit) separadamente."""
    import psycopg

    arquivos = sorted(Path(pasta).glob("*.json"))
    if not arquivos:
        raise FileNotFoundError(f"Nenhum arquivo de chunks em {Path(pasta).as_posix()}")

    resumo = []
    with psycopg.connect(dsn, autocommit=True) as conexao:
        for arquivo in arquivos:
            with conexao.transaction():
                resultado = carregar_documento(
                    conexao, ler_arquivo_chunks(arquivo), gerar_embeddings, tamanho_lote, forcar
                )
            resumo.append(resultado)
            print(
                f"[CARGA] {resultado['norma']}: {resultado['chunks']} chunks ({resultado['status']})"
            )

        with conexao.cursor() as cursor:
            cursor.execute(
                "SELECT count(DISTINCT documento_id), count(*), count(embedding) "
                "FROM chunks_regulatorios"
            )
            normas, total, com_vetor = cursor.fetchone()
    print(f"[CARGA] Banco: {normas} normas, {total} chunks, {com_vetor} com embedding.")
    return resumo


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pasta", type=Path, default=PASTA_CHUNKS)
    parser.add_argument("--dsn", default=DSN_PADRAO, help="conexão do Postgres (ou DATABASE_URL)")
    parser.add_argument("--ollama-url", default=OLLAMA_URL_PADRAO)
    parser.add_argument("--modelo", default=MODELO_EMBEDDING)
    parser.add_argument("--lote", type=int, default=TAMANHO_LOTE, help="chunks por requisição")
    parser.add_argument("--forcar", action="store_true", help="recalcula todos os embeddings")
    args = parser.parse_args(argv)

    def gerar(textos: list[str]) -> list[list[float]]:
        return gerar_embeddings_ollama(textos, modelo=args.modelo, url=args.ollama_url)

    carregar_pasta(args.pasta, args.dsn, gerar, args.lote, args.forcar)


if __name__ == "__main__":
    main(sys.argv[1:])
