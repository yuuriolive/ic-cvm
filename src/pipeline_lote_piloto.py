"""Pipeline de ingestão do lote piloto da CVM (Trilha A: dados, parser e chunking).

Etapas:

1. datalake_manager: quarentena + registro dos arquivos de data_lake/raw/ no manifest.json;
2. separar_estrutura: cada .docx do manifesto vira JSON estruturado em data_lake/processed/;
3. chunker: cada JSON vira chunks em data_lake/processed/chunks/.

A saída da etapa 3 traz, por norma, os campos de ``documentos_regulatorios`` e uma lista de chunks
(``hierarquia_normativa`` + ``texto_chunk``) para ``chunks_regulatorios``. A geração dos embeddings
(BAAI/bge-m3) e a carga no pgvector ficam com a Trilha B.

Uso::

    python src/pipeline_lote_piloto.py
"""

import argparse
import sys
from pathlib import Path

from chunker import PASTA_CHUNKS, TAMANHO_MAXIMO, processar_arquivo
from datalake_manager import atualizar_manifesto
from separar_estrutura import PASTA_SAIDA, processar_docx, salvar_json


def executar_pipeline_piloto(tamanho_maximo: int = TAMANHO_MAXIMO) -> list[dict]:
    """Roda as 3 etapas e devolve um resumo por norma."""
    print("[PIPELINE] 1/3 Atualizando manifesto e quarentena do data lake...")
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
            f"[PIPELINE] 2-3/3 {saida['documento']['norma']}: "
            f"{saida['total_chunks']} chunks -> {PASTA_CHUNKS.as_posix()}/{estruturado.name}"
        )

    total = sum(item["chunks"] for item in resumo)
    print(f"[PIPELINE] {len(resumo)} normas fatiadas em {total} chunks.")
    print("[PIPELINE] Pronto para embeddings e persistência na tabela chunks_regulatorios.")
    return resumo


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tamanho-maximo", type=int, default=TAMANHO_MAXIMO)
    args = parser.parse_args(argv)
    executar_pipeline_piloto(args.tamanho_maximo)


if __name__ == "__main__":
    main(sys.argv[1:])
