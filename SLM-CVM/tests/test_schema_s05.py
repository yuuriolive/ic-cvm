"""Testes de contrato Pydantic v2 da Semana 05 (CVM)."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from schemas.cvm import CVMMetadata, exportar_json_schema


def test_exemplos_validos_cvm():
    exemplos = json.loads(
        Path("schemas/examples/cvm_valid.json").read_text(encoding="utf-8")
    )
    assert len(exemplos) >= 1
    for item in exemplos:
        modelo = CVMMetadata.model_validate(item)
        assert modelo.agency == "CVM"
        assert modelo.norm_type == "Resolução"


def test_ausencia_de_evidencia_aceita_null():
    modelo = CVMMetadata(
        agency="CVM",
        source_url="https://conteudo.cvm.gov.br/legislacao/resolucoes/resol017.html",
        norm_type="Resolução",
        identifier=None,
        publication_date=None,
        market_participant=None,
    )
    assert modelo.identifier is None
    assert modelo.publication_date is None
    assert modelo.market_participant is None


def test_exemplos_invalidos_cvm_rejeitados():
    invalidos = json.loads(
        Path("schemas/examples/cvm_invalid.json").read_text(encoding="utf-8")
    )
    assert len(invalidos) >= 2
    for caso in invalidos:
        with pytest.raises(ValidationError):
            CVMMetadata.model_validate(caso["payload"])


def test_campo_extra_rejeitado_por_extra_forbid():
    with pytest.raises(ValidationError):
        CVMMetadata.model_validate(
            {
                "agency": "CVM",
                "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol021.html",
                "norm_type": "Resolução",
                "campo_inferido_sem_fonte": "inventado",
            }
        )


def test_json_schema_cvm_exportado_e_sincronizado():
    schema_path = Path("schemas/json/cvm.schema.json")
    assert schema_path.exists()
    salvo = json.loads(schema_path.read_text(encoding="utf-8"))
    atual = CVMMetadata.model_json_schema()
    assert salvo == atual
    assert "market_participant" in salvo["properties"]
    assert "evidence_excerpt" in salvo["properties"]
    assert callable(exportar_json_schema)
