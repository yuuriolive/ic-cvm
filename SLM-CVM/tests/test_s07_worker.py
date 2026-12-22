"""Testes automatizados da Semana 07 (fila asyncio.Queue e worker CVM)."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from schemas.cvm import CVMMetadata
from workers.core import JobSpec, run_jobs
from workers.cvm_worker import processar_lote_cvm


def test_run_jobs_completed_e_failed_sem_derrubar_fila():
    async def _executar():
        async def _handler(job: JobSpec):
            if job.payload == "erro":
                raise ValueError("falha simulada no job")
            return {"ok": job.payload}

        jobs = [
            JobSpec("job-1", "a"),
            JobSpec("job-2", "erro"),
            JobSpec("job-3", "b"),
        ]
        return await run_jobs(jobs, _handler, concurrency=2)

    resultados = asyncio.run(_executar())
    por_id = {r.job_id: r for r in resultados}

    assert por_id["job-1"].status == "completed"
    assert por_id["job-1"].output == {"ok": "a"}
    assert por_id["job-2"].status == "failed"
    assert "ValueError: falha simulada no job" in (por_id["job-2"].error or "")
    assert por_id["job-3"].status == "completed"
    assert por_id["job-3"].output == {"ok": "b"}


def test_processar_lote_cvm_com_json_invalido_e_validos():
    docs = [
        {
            "id": "ok-1",
            "raw_json": (
                '{"agency": "CVM", "source_url": "https://conteudo.cvm.gov.br/r21.html",'
                ' "norm_type": "Resolução", "identifier": "21"}'
            ),
        },
        {
            "id": "falha-json",
            "raw_json": '{"agency": "CVM", "extra_proibido": 123}',
        },
        {
            "id": "ok-2",
            "raw_json": (
                '{"agency": "CVM", "source_url": "https://conteudo.cvm.gov.br/r17.html",'
                ' "norm_type": "Resolução", "identifier": "17"}'
            ),
        },
    ]

    resultados = asyncio.run(processar_lote_cvm(docs, concurrency=2))
    assert [r.status for r in resultados] == ["completed", "failed", "completed"]
    assert resultados[0].output["identifier"] == "21"
    assert "ValidationError" in (resultados[1].error or "")
    assert resultados[2].output["identifier"] == "17"


def test_processar_lote_cvm_com_mock_ollama():
    meta_fake = CVMMetadata(
        agency="CVM",
        source_url="https://conteudo.cvm.gov.br/legislacao/resolucoes/resol175.html",
        norm_type="Resolução",
        identifier="175",
    )
    docs = [
        {
            "id": "resol175",
            "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol175.html",
            "text": "RESOLUÇÃO CVM Nº 175",
        },
        {
            "id": "erro-forcado",
            "force_error": "documento corrompido",
        },
    ]

    with patch("workers.cvm_worker.extrair_metadados_s06", return_value=meta_fake):
        resultados = asyncio.run(processar_lote_cvm(docs, concurrency=2))

    assert resultados[0].status == "completed"
    assert resultados[0].output["identifier"] == "175"
    assert resultados[1].status == "failed"
    assert "ValueError: documento corrompido" in (resultados[1].error or "")


def test_run_jobs_nao_oculta_cancelled_error():
    async def _executar():
        async def _handler(_job: JobSpec):
            raise asyncio.CancelledError()

        await run_jobs([JobSpec("cancel-1", "x")], _handler, concurrency=1)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_executar())
