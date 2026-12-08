"""
UC01 Sem04 — Kelvin (Trilha B: Vetorização & Carga) — CVM
Pipeline integrado do lote piloto (5 normas CVM):
extração de metadados -> fatiamento -> embeddings bge-m3 -> PostgreSQL/pgvector.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

import ollama
import psycopg2

try:
    from src.chunker import fatiar_texto_normativo
    from src.schemas_regulatorios import MetadadosExtraidosNorma, StatusVigencia, TipoNormaCVM
    from src.vetorizacao import (
        MODELO_EMBEDDING_PADRAO,
        gerar_embedding,
        persistir_chunk,
    )
    from src.worker_enrichment import (
        PROCESSED_DIR,
        calcular_sha256,
        conectar_postgres,
        extrair_metadados_norma,
        listar_normas_cvm,
        persistir_documento,
    )
except ModuleNotFoundError:
    from chunker import fatiar_texto_normativo
    from schemas_regulatorios import MetadadosExtraidosNorma, StatusVigencia, TipoNormaCVM
    from vetorizacao import (
        MODELO_EMBEDDING_PADRAO,
        gerar_embedding,
        persistir_chunk,
    )
    from worker_enrichment import (
        PROCESSED_DIR,
        calcular_sha256,
        conectar_postgres,
        extrair_metadados_norma,
        listar_normas_cvm,
        persistir_documento,
    )

OUTPUT_PILOTO_JSON = PROCESSED_DIR / "lote_piloto_sem04.json"


def _obter_documento_id(conn, hash_sha256: str) -> int | None:
    """Busca o id de um documento já existente pelo hash SHA-256."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM documentos_regulatorios WHERE hash_sha256 = %s;",
            (hash_sha256,),
        )
        row = cur.fetchone()
    return int(row[0]) if row else None


def _contar_chunks_documento(conn, documento_id: int) -> int:
    """Conta quantos chunks já estão persistidos para um documento_id."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM chunks_regulatorios WHERE documento_id = %s;",
            (documento_id,),
        )
        row = cur.fetchone()
    return int(row[0]) if row else 0


def _resolver_ollama_real_host() -> str | None:
    """Evita passar pelo proxy da porta 11435 durante extração JSON / embeddings em lote."""
    real = os.getenv("OLLAMA_REAL_HOST")
    if real:
        return real
    atual = os.getenv("OLLAMA_HOST", "")
    if ":11435" in atual:
        return "http://127.0.0.1:11434"
    return None


def _metadados_fallback_cabecalho(texto: str, caminho_rel: str) -> MetadadosExtraidosNorma:
    """Constrói metadados mínimos a partir do cabeçalho .md se o SLM falhar no JSON."""
    m_norma = re.search(r"-\s*Norma:\s*(.+)", texto)
    m_data = re.search(r"-\s*Data:\s*.*?(\d{4})", texto)
    m_assunto = re.search(r"-\s*Assunto\s*\(ementa\):\s*(.+)", texto)
    nome = m_norma.group(1).strip() if m_norma else caminho_rel
    ano = f"/{m_data.group(1)}" if m_data else ""
    resumo = m_assunto.group(1).strip()[:300] if m_assunto else f"Norma {nome}."
    return MetadadosExtraidosNorma(
        orgao="CVM",
        tipo_norma=TipoNormaCVM.RESOLUCAO,
        tipo_e_numero=f"{nome}{ano}"[:50],
        status_vigencia=StatusVigencia.VIGENTE,
        entidades_citadas=[],
        normas_revogadas_ou_alteradas=[],
        resumo_tecnico=resumo,
    )


def executar_pipeline_piloto(
    modelo_slm: str = "qwen2.5:3b",
    modelo_embedding: str = MODELO_EMBEDDING_PADRAO,
    limite: int = 5,
    salvar_no_banco: bool = True,
    max_chars_chunk: int = 1200,
) -> list[dict]:
    """Executa o pipeline completo para o lote piloto de normas da CVM."""
    arquivos = listar_normas_cvm(limite=limite)
    if not arquivos:
        raise FileNotFoundError(f"Nenhuma norma .md encontrada em {PROCESSED_DIR}")

    ollama_host = _resolver_ollama_real_host()
    conn = conectar_postgres() if salvar_no_banco else None
    resultados: list[dict] = []

    try:
        for arquivo in arquivos:
            texto_completo = arquivo.read_text(encoding="utf-8", errors="ignore")
            file_hash = calcular_sha256(arquivo)
            caminho_rel = str(arquivo).replace("\\", "/")

            doc_id = _obter_documento_id(conn, file_hash) if conn is not None else None
            if doc_id is not None and _contar_chunks_documento(conn, doc_id) > 0:
                print(f"[PILOTO] Pulando (já vetorizado): {caminho_rel}")
                continue

            print(f"[PILOTO] Processando {caminho_rel}...")
            try:
                norma = (
                    extrair_metadados_norma(
                        texto_completo[:1200], modelo=modelo_slm, host=ollama_host
                    )
                    if ollama_host
                    else extrair_metadados_norma(texto_completo[:1200], modelo=modelo_slm)
                )
            except (json.JSONDecodeError, ValueError, ollama.ResponseError):
                norma = _metadados_fallback_cabecalho(texto_completo, caminho_rel)

            chunks = fatiar_texto_normativo(texto_completo, max_chars=max_chars_chunk)

            chunks_inseridos = 0
            if conn is not None:
                if doc_id is None:
                    doc_id = persistir_documento(conn, norma, file_hash, caminho_rel)
                if doc_id is None:
                    doc_id = _obter_documento_id(conn, file_hash)

                if doc_id is not None and _contar_chunks_documento(conn, doc_id) == 0:
                    for chunk in chunks:
                        emb = (
                            gerar_embedding(
                                chunk["texto_chunk"], modelo=modelo_embedding, host=ollama_host
                            )
                            if ollama_host
                            else gerar_embedding(chunk["texto_chunk"], modelo=modelo_embedding)
                        )
                        persistir_chunk(
                            conn,
                            doc_id,
                            chunk["hierarquia_normativa"],
                            chunk["texto_chunk"],
                            emb,
                        )
                        chunks_inseridos += 1
            else:
                for chunk in chunks:
                    if ollama_host:
                        gerar_embedding(
                            chunk["texto_chunk"], modelo=modelo_embedding, host=ollama_host
                        )
                    else:
                        gerar_embedding(chunk["texto_chunk"], modelo=modelo_embedding)
                    chunks_inseridos += 1

            item = norma.model_dump(mode="json")
            item["hash_sha256"] = file_hash
            item["caminho_arquivo"] = caminho_rel
            item["documento_id"] = doc_id
            item["total_chunks"] = len(chunks)
            item["chunks_vetorizados"] = chunks_inseridos
            resultados.append(item)
    finally:
        if conn is not None:
            conn.close()

    OUTPUT_PILOTO_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PILOTO_JSON.write_text(
        json.dumps(resultados, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[SUCESSO] Lote piloto concluído ({len(resultados)} normas) -> {OUTPUT_PILOTO_JSON}")
    return resultados


def main() -> int:
    ap = argparse.ArgumentParser(description="Pipeline Piloto CVM (Sem04)")
    ap.add_argument(
        "--modelo-slm",
        default="qwen2.5:3b",
        help="Modelo Ollama para metadados (padrão: qwen2.5:3b)",
    )
    ap.add_argument(
        "--modelo-embedding",
        default=MODELO_EMBEDDING_PADRAO,
        help="Modelo Ollama para embeddings (padrão: bge-m3)",
    )
    ap.add_argument("--limite", type=int, default=5, help="Quantidade de normas (padrão: 5)")
    ap.add_argument("--sem-banco", action="store_true", help="Não grava no PostgreSQL")
    args = ap.parse_args()

    try:
        executar_pipeline_piloto(
            modelo_slm=args.modelo_slm,
            modelo_embedding=args.modelo_embedding,
            limite=args.limite,
            salvar_no_banco=not args.sem_banco,
        )
    except (
        OSError,
        ConnectionError,
        json.JSONDecodeError,
        ValueError,
        ollama.ResponseError,
        psycopg2.Error,
    ) as exc:
        print(f"[ERRO] Falha no pipeline Sem04: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
