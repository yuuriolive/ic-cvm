"""Testes automatizados da Semana 06 (template few-shot e validação Pydantic v2)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from src.extrair_s06_fewshot import (
    TEMPLATE_PADRAO,
    carregar_template_s06,
    extrair_metadados_s06,
    montar_prompt_s06,
    validar_json_cvm,
)


def test_template_s06_existe_e_contem_exemplos_few_shot():
    assert Path(TEMPLATE_PADRAO).exists()
    conteudo = carregar_template_s06()
    assert "{{SOURCE_URL}}" in conteudo
    assert "{{TEXT}}" in conteudo
    assert "Exemplo Few-Shot 1" in conteudo
    assert "Exemplo Few-Shot 2" in conteudo
    assert "null" in conteudo


def test_montar_prompt_s06_substitui_placeholders():
    prompt = montar_prompt_s06(
        "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol175.html",
        "RESOLUÇÃO CVM Nº 175, DE 23 DE DEZEMBRO DE 2022",
    )
    assert "{{SOURCE_URL}}" not in prompt
    assert "{{TEXT}}" not in prompt
    assert "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol175.html" in prompt
    assert "RESOLUÇÃO CVM Nº 175, DE 23 DE DEZEMBRO DE 2022" in prompt


def test_validar_json_cvm_com_campos_presentes_e_null():
    json_completo = json.dumps({
        "agency": "CVM",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol021.html",
        "norm_type": "Resolução",
        "identifier": "21",
        "publication_date": "2021-02-25",
        "title": "RESOLUÇÃO CVM Nº 21, DE 25 DE FEVEREIRO DE 2021",
        "subject": "Administração de carteiras de valores mobiliários.",
        "evidence_excerpt": "Art. 1º Esta Resolução dispõe sobre a administração profissional.",
        "market_participant": "Administrador de carteiras de valores mobiliários",
    })
    meta = validar_json_cvm(json_completo)
    assert meta.norm_type == "Resolução"
    assert meta.identifier == "21"
    assert str(meta.publication_date) == "2021-02-25"

    json_com_nulls = json.dumps({
        "agency": "CVM",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/deliberacoes/minuta.html",
        "norm_type": "Deliberação",
        "identifier": None,
        "publication_date": None,
        "title": "DELIBERAÇÃO CVM",
        "subject": "Regras internas de tramitação.",
        "evidence_excerpt": None,
        "market_participant": None,
    })
    meta_null = validar_json_cvm(json_com_nulls)
    assert meta_null.identifier is None
    assert meta_null.publication_date is None
    assert meta_null.market_participant is None


def test_validar_json_cvm_rejeita_campo_extra():
    json_invalido = json.dumps({
        "agency": "CVM",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol017.html",
        "norm_type": "Resolução",
        "identifier": "17",
        "campo_alucinado": "valor extra",
    })
    with pytest.raises(ValidationError):
        validar_json_cvm(json_invalido)


def test_extrair_metadados_s06_mock_ollama():
    resposta_fake = {
        "message": {
            "content": json.dumps({
                "agency": "CVM",
                "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol017.html",
                "norm_type": "Resolução",
                "identifier": "17",
                "publication_date": None,
                "title": "RESOLUÇÃO CVM Nº 17",
                "subject": "Dispõe sobre o exercício da função de agente fiduciário.",
                "evidence_excerpt": "Art. 1º Esta Resolução regula a atuação do agente fiduciário.",
                "market_participant": "Agente fiduciário",
            })
        }
    }
    mock_client = MagicMock()
    mock_client.chat.return_value = resposta_fake

    with patch("src.extrair_s06_fewshot.ollama.Client", return_value=mock_client):
        meta = extrair_metadados_s06(
            "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol017.html",
            "RESOLUÇÃO CVM Nº 17\nDispõe sobre o exercício da função de agente fiduciário.",
        )

    assert meta.identifier == "17"
    assert meta.publication_date is None
    assert meta.market_participant == "Agente fiduciário"
    mock_client.chat.assert_called_once()
