"""Pipeline de ingestão do lote piloto da CVM (Trilha A: dados, parser, chunking e carga).

Etapas:

1. datalake_manager: quarentena + registro dos arquivos de data_lake/raw/ no manifest.json;
2. separar_estrutura: cada .docx do manifesto vira JSON estruturado em data_lake/processed/;
3. chunker: cada JSON vira chunks em data_lake/processed/chunks/;
4. carregar_banco: embeddings BAAI/bge-m3 (Ollama) e carga das normas, chunks e assuntos no
   PostgreSQL + pgvector.

A etapa 4 precisa do docker-compose no ar e do modelo baixado (``docker exec ollama ollama pull
bge-m3``). Use ``--sem-banco`` para rodar só as etapas 1 a 3.

Uso::

    python src/pipeline_lote_piloto.py
    python src/pipeline_lote_piloto.py --sem-banco
"""

import argparse
import sys
from pathlib import Path

from carregar_banco import carregar_pasta
from chunker import PASTA_CHUNKS, TAMANHO_MAXIMO, processar_arquivo
from datalake_manager import atualizar_manifesto
from separar_estrutura import PASTA_SAIDA, processar_docx, salvar_json


def executar_pipeline_piloto(
    tamanho_maximo: int = TAMANHO_MAXIMO, carregar_no_banco: bool = True
) -> list[dict]:
    """Roda as etapas e devolve um resumo por norma."""
    total_etapas = 4 if carregar_no_banco else 3
    print(f"[PIPELINE] 1/{total_etapas} Atualizando manifesto e quarentena do data lake...")
    manifesto = atualizar_manifesto()
    docx = sorted(
        Path(entrada["caminho"]) for entrada in manifesto.values() if entrada["formato"] == "docx"
    )
    print(
        f"[PIPELINE] {len(manifesto)} arquivos válidos no manifesto; {len(docx)} .docx de normas."
    )

    resumo = []
    for caminho_docx in docx:
        if not caminho_docx.is_file():
            print(f"[PIPELINE] Aviso: {caminho_docx.as_posix()} está no manifesto, mas não no raw.")
            continue
        documento = processar_docx(caminho_docx)
        estruturado = salvar_json(documento, PASTA_SAIDA)
        _, saida = processar_arquivo(estruturado, PASTA_CHUNKS, tamanho_maximo)
        resumo.append(
            {
                "norma": saida["documento"]["norma"],
                "trechos": documento["total_trechos"],
                "chunks": saida["total_chunks"],
            }
        )
        print(
            f"[PIPELINE] 2-3/{total_etapas} {saida['documento']['norma']}: "
            f"{saida['total_chunks']} chunks -> {PASTA_CHUNKS.as_posix()}/{estruturado.name}"
        )

    total = sum(item["chunks"] for item in resumo)
    print(f"[PIPELINE] {len(resumo)} normas fatiadas em {total} chunks.")

    if carregar_no_banco:
        print("[PIPELINE] 4/4 Gerando embeddings (bge-m3) e carregando no PostgreSQL...")
        carga = {item["norma"]: item["status"] for item in carregar_pasta(PASTA_CHUNKS)}
        for item in resumo:
            item["carga"] = carga.get(item["norma"])
    else:
        print("[PIPELINE] Carga no banco pulada (--sem-banco).")
    return resumo


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tamanho-maximo", type=int, default=TAMANHO_MAXIMO)
    parser.add_argument(
        "--sem-banco", action="store_true", help="para no chunking, sem embeddings nem carga"
    )
    args = parser.parse_args(argv)
    executar_pipeline_piloto(args.tamanho_maximo, carregar_no_banco=not args.sem_banco)


if __name__ == "__main__":
    main(sys.argv[1:])
