"""
UC02 Sem07 — Adaptador assíncrono da CVM conectando S05 (CVMMetadata) + S06 (Few-Shot) + Ollama.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from schemas.cvm import CVMMetadata
from src.extrair_s06_fewshot import (
    CASOS_BATERIA_S06,
    MODELO_PADRAO,
    extrair_metadados_s06,
    validar_json_cvm,
)
from workers.core import JobResult, JobSpec, run_jobs

HOST_PADRAO = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")


def _extrair_sincrono(
    payload: dict[str, Any],
    *,
    modelo: str,
    host: str,
) -> dict[str, Any]:
    """
    Executa um item individual de extração (modo simulado ou Ollama real).

    Se `payload` contiver `"raw_json"`, valida direto via `CVMMetadata.model_validate_json`
    (útil para testes e simulação de JSON inválido sem depender de rede).
    """
    if "force_error" in payload:
        raise ValueError(str(payload["force_error"]))

    if "raw_json" in payload:
        meta: CVMMetadata = validar_json_cvm(str(payload["raw_json"]))
        return json.loads(meta.model_dump_json())

    source_url = str(payload.get("source_url", "")).strip()
    text = str(payload.get("text", "")).strip()
    if not source_url or not text:
        raise ValueError("Payload CVM inválido: informe 'source_url' e 'text'.")

    meta = extrair_metadados_s06(
        source_url,
        text,
        modelo=modelo,
        host=host,
    )
    return json.loads(meta.model_dump_json())


async def processar_lote_cvm(
    documentos: list[dict[str, Any]],
    *,
    modelo: str = MODELO_PADRAO,
    host: str = HOST_PADRAO,
    concurrency: int = 2,
    step_delay: float = 0.0,
) -> list[JobResult]:
    """Enfileira documentos da CVM no `run_jobs` usando `asyncio.to_thread` para não travar o loop."""
    jobs = [
        JobSpec(
            job_id=str(doc.get("id") or doc.get("nome") or f"doc-{idx + 1}"),
            payload=doc,
        )
        for idx, doc in enumerate(documentos)
    ]

    async def _handler(job: JobSpec) -> dict[str, Any]:
        return await asyncio.to_thread(
            _extrair_sincrono,
            job.payload,
            modelo=modelo,
            host=host,
        )

    return await run_jobs(
        jobs,
        _handler,
        concurrency=concurrency,
        step_delay=step_delay,
    )


def _montar_documentos_demo() -> list[dict[str, Any]]:
    """Monta 3 jobs de demonstração (2 válidos e 1 com JSON inválido para provar resiliência)."""
    return [
        {
            "id": "resol021_ok",
            "raw_json": json.dumps({
                "agency": "CVM",
                "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol021.html",
                "norm_type": "Resolução",
                "identifier": "21",
                "publication_date": "2021-02-25",
                "title": "RESOLUÇÃO CVM Nº 21, DE 25 DE FEVEREIRO DE 2021",
                "subject": "Administração de carteiras de valores mobiliários.",
                "evidence_excerpt": "Art. 1º Esta Resolução dispõe sobre a administração profissional.",
                "market_participant": "Administrador de carteiras",
            }),
        },
        {
            "id": "doc_bug_json_invalido",
            "raw_json": '{"agency": "CVM", "campo_extra_proibido": true}',
        },
        {
            "id": "resol017_ok",
            "raw_json": json.dumps({
                "agency": "CVM",
                "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol017.html",
                "norm_type": "Resolução",
                "identifier": "17",
                "publication_date": None,
                "title": "RESOLUÇÃO CVM Nº 17",
                "subject": "Exercício da função de agente fiduciário.",
                "evidence_excerpt": "Art. 1º Esta Resolução regula a atuação do agente fiduciário.",
                "market_participant": "Agente fiduciário",
            }),
        },
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description="Worker assíncrono CVM (S07).")
    ap.add_argument("--modelo", default=MODELO_PADRAO, help=f"Modelo Ollama (padrão: {MODELO_PADRAO}).")
    ap.add_argument("--host", default=HOST_PADRAO, help=f"URL do Ollama (padrão: {HOST_PADRAO}).")
    ap.add_argument("--concurrency", type=int, default=2, help="Número de workers simultâneos.")
    ap.add_argument("--delay", type=float, default=0.5, help="Delay visual entre jobs em segundos (padrão: 0.5).")
    ap.add_argument("--demo", action="store_true", help="Roda demonstração local com 2 jobs válidos e 1 falha controlada.")
    ap.add_argument("--amostra", type=int, default=0, help="Roda N casos reais no Ollama usando S06+S05.")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    if args.demo:
        docs = _montar_documentos_demo()
    elif args.amostra > 0:
        docs = [
            {"id": c["nome"], "source_url": c["source_url"], "text": c["text"]}
            for c in CASOS_BATERIA_S06[: args.amostra]
        ]
    else:
        ap.error("Informe --demo ou --amostra N.")

    resultados = asyncio.run(
        processar_lote_cvm(
            docs,
            modelo=args.modelo,
            host=args.host,
            concurrency=args.concurrency,
            step_delay=args.delay,
        )
    )
    saida = [
        {
            "job_id": r.job_id,
            "status": r.status,
            "duration_ms": r.duration_ms,
            "error": r.error,
            "output": r.output,
        }
        for r in resultados
    ]
    print(json.dumps(saida, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
