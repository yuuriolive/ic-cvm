"""Testes do sincronizador incremental de resoluções da CVM e da rota oculta/inativa."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from src.proxy_cvm import CVMProxyHandler
from src.sincronizar_resolucoes import (
    extrair_resolucoes_do_indice,
    filtrar_novas_resolucoes,
    sincronizar_resolucoes,
)

HTML_INDICE_FAKE = """
<html><body>
  <a href="/legislacao/resolucoes/resol001.html">Resolução CVM 1</a>
  <a href="/legislacao/resolucoes/resol254.html">Resolução CVM 254</a>
</body></html>
"""

HTML_NORMA_254 = """
<html><body>
  <h1>RESOLUÇÃO CVM Nº 254, DE 15 DE DEZEMBRO DE 2026</h1>
  <p>Dispõe sobre regras atualizadas de registro de ofertas públicas.</p>
  <p>Art. 1º Esta Resolução estabelece novos procedimentos de registro.</p>
  <p>Art. 2º Esta Resolução entra em vigor na data de sua publicação.</p>
</body></html>
"""


def test_filtrar_novas_resolucoes_separa_existentes_e_novas():
    remotas = extrair_resolucoes_do_indice(HTML_INDICE_FAKE)
    novas, existentes = filtrar_novas_resolucoes(remotas, {"resol001"})
    assert [x.slug for x in existentes] == ["resol001"]
    assert [x.slug for x in novas] == ["resol254"]


def test_sincronizar_resolucoes_baixa_limpa_e_faz_chunking_apenas_das_novas(tmp_path):
    acervo = tmp_path / "docs" / "resolucoes"
    saida = tmp_path / "data_lake" / "processed"
    chunks = saida / "chunks_novos"

    (acervo / "Existentes").mkdir(parents=True)
    (acervo / "Existentes" / "resol001.md").write_text("# Resolução CVM 1", encoding="utf-8")

    def _fake_fetcher(url: str) -> str:
        if "resolucoes.html" in url:
            return HTML_INDICE_FAKE
        if "resol254.html" in url:
            return HTML_NORMA_254
        raise AssertionError(f"URL inesperada: {url}")

    rel = sincronizar_resolucoes(
        dry_run=False,
        acervo_dir=acervo,
        saida_dir=saida,
        chunks_dir=chunks,
        fetcher=_fake_fetcher,
    )

    assert rel["total_remotas"] == 2
    assert rel["ja_existentes"] == 1
    assert rel["novas_encontradas"] == 1
    assert len(rel["novas_processadas"]) == 1
    assert rel["novas_processadas"][0]["slug"] == "resol254"
    assert rel["novas_processadas"][0]["chunks_gerados"] >= 1

    assert (acervo / "Novas_Resolucoes" / "resol254.md").exists()
    assert (saida / "Novas_Resolucoes" / "resol254.md").exists()
    assert (chunks / "resol254_chunks.json").exists()

    indice = json.loads((saida / "_indice_assuntos.json").read_text(encoding="utf-8"))
    assert any("resol254" in item["arquivo_limpo"] for item in indice)


def test_rota_oculta_sync_cvm_inativa_por_padrao(monkeypatch):
    monkeypatch.delenv("CVM_ENABLE_SYNC_ROUTE", raising=False)
    server = ThreadingHTTPServer(("127.0.0.1", 0), CVMProxyHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/internal/sync-cvm",
            data=b'{"dry_run": true}',
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req, timeout=5)
        assert exc.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
