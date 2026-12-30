"""Testes automatizados da Semana 08 (Gold Dataset estratificado e cálculo TP/FP/FN)."""

from __future__ import annotations

import asyncio
import json

from src.avaliar_s08 import avaliar_gold_dataset, calcular_metricas_campos
from src.gerar_gold_s08 import gerar_gold_dataset


def test_gerar_gold_dataset_gera_json_e_planilha(tmp_path):
    docs_dir = tmp_path / "docs"
    (docs_dir / "resolucoes" / "TagA").mkdir(parents=True)
    (docs_dir / "instrucoes" / "TagB").mkdir(parents=True)

    (docs_dir / "resolucoes" / "TagA" / "resol050.md").write_text(
        "# Resolução CVM 50\n\n> **Fonte:** https://conteudo.cvm.gov.br/r50.html\n\n"
        "- **Data (sistema do site):** Thu Aug 06 10:00:00 BRT 2020\n"
        "- **Epígrafe / Ementa:** Dispõe sobre PLD.\n\n## Texto completo\nArt. 1º Teste.",
        encoding="utf-8",
    )
    (docs_dir / "instrucoes" / "TagB" / "inst165.md").write_text(
        "# Instrução CVM 165\n\n> **Fonte:** https://conteudo.cvm.gov.br/i165.html\n\n"
        "- **Epígrafe / Ementa:** Cancelamento de registro.\n\n## Texto completo\nArt. 1º Teste.",
        encoding="utf-8",
    )

    json_out = tmp_path / "gold.json"
    xlsx_out = tmp_path / "gold.xlsx"
    ds = gerar_gold_dataset(por_especie=50, docs_dir=docs_dir, json_out=json_out, xlsx_out=xlsx_out)

    assert ds["total_documentos"] == 2
    assert json_out.exists()
    assert xlsx_out.exists()


def test_avaliar_gold_dataset_calcula_tp_fp_fn_e_falha_json_invalido():
    docs = [
        {
            "id": "doc-ok",
            "especie": "resolucoes",
            "source_url": "https://conteudo.cvm.gov.br/r50.html",
            "sha256": "abc",
            "trecho_texto": "RESOLUÇÃO CVM Nº 50",
            "esperado": {
                "agency": "CVM",
                "source_url": "https://conteudo.cvm.gov.br/r50.html",
                "norm_type": "Resolução",
                "identifier": "50",
                "publication_date": "2020-08-06",
                "title": "Resolução CVM 50",
                "subject": "Dispõe sobre PLD.",
            },
        },
        {
            "id": "doc-invalido",
            "especie": "instrucoes",
            "source_url": "https://conteudo.cvm.gov.br/i165.html",
            "sha256": "def",
            "trecho_texto": "INSTRUÇÃO CVM Nº 165",
            "esperado": {
                "agency": "CVM",
                "source_url": "https://conteudo.cvm.gov.br/i165.html",
                "norm_type": "Instrução",
                "identifier": "165",
                "publication_date": None,
                "title": "Instrução CVM 165",
                "subject": "Cancelamento de registro.",
            },
        },
    ]

    def _fake_extrator(url: str, _txt: str) -> str:
        if "r50" in url:
            return json.dumps({
                "agency": "CVM",
                "source_url": url,
                "norm_type": "Resolução",
                "identifier": "50",
                "publication_date": "2020-08-06",
                "title": "Resolução CVM 50",
                "subject": "Dispõe sobre PLD.",
            })
        return '{"agency": "CVM", "campo_extra": true}'

    res = asyncio.run(avaliar_gold_dataset(docs, extrator_bruto=_fake_extrator))
    m = res["metricas"]

    assert m["total_documentos"] == 2
    assert m["json_validos"] == 1
    assert m["json_invalidos_ou_falhas"] == 1
    assert m["taxa_json_valido"] == 0.5
    assert res["registros"][1]["status"] == "failed"
    assert res["registros"][1]["resposta_bruta"] == '{"agency": "CVM", "campo_extra": true}'

    m_ok = calcular_metricas_campos([res["registros"][0]])
    assert m_ok["micro"]["precision"] == 1.0
    assert m_ok["micro"]["recall"] == 1.0
    assert m_ok["micro"]["f1"] == 1.0
