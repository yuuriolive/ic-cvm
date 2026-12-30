import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.chunker import fatiar_texto_normativo
from src.consultar_cvm import buscar_normas, consultar_hibrido, consultar_rag, consultar_super
from src.pipeline_lote_piloto import executar_pipeline_piloto
from src.proxy_cvm import (
    CVMProxyHandler,
    _eh_modelo_interceptado,
    _preparar_payload_ollama,
    _tratar_comando_chat,
)
from src.vetorizacao import (
    DIMENSAO_ESPERADA,
    buscar_chunks_hibrido,
    buscar_chunks_similares,
    gerar_embedding,
    persistir_chunk,
)


def test_fatiar_texto_normativo_preserva_hierarquia():
    texto = """# Resolução CVM nº 21
- Órgão: CVM

--- TEXTO NORMATIVO ---

CAPÍTULO I – ÂMBITO E FINALIDADE
Art. 1º Esta Resolução dispõe sobre a administração de carteiras.
§ 1º O registro pode ser requerido em duas categorias.
Art. 2º A autorização depende de requisitos mínimos.
"""
    chunks = fatiar_texto_normativo(texto, max_chars=500)
    hierarquias = [c["hierarquia_normativa"] for c in chunks]
    assert any("CAPÍTULO I" in h and "Art. 1º" in h for h in hierarquias)
    assert any("Art. 1º > § 1º" in h for h in hierarquias)
    assert any("Art. 2º" in h for h in hierarquias)


def test_fatiar_texto_normativo_respeita_tamanho_maximo():
    texto = "--- TEXTO NORMATIVO ---\nArt. 1º " + ("palavra " * 200)
    chunks = fatiar_texto_normativo(texto, max_chars=120)
    assert len(chunks) > 1
    assert all(len(c["texto_chunk"]) <= 120 for c in chunks)
    assert fatiar_texto_normativo("") == []


def test_gerar_embedding_valida_1024_dimensoes():
    vetor_valido = [0.01] * DIMENSAO_ESPERADA
    with patch("src.vetorizacao.ollama.embeddings", return_value={"embedding": vetor_valido}):
        emb = gerar_embedding("Art. 1º Esta Resolução dispõe sobre...")
    assert len(emb) == 1024
    assert all(isinstance(v, float) for v in emb)


def test_gerar_embedding_rejeita_dimensao_incorreta_ou_vazio():
    with pytest.raises(ValueError, match="Texto vazio"):
        gerar_embedding("   ")

    with (
        patch("src.vetorizacao.ollama.embeddings", return_value={"embedding": [0.1] * 768}),
        pytest.raises(ValueError, match="Dimensão inesperada"),
    ):
        gerar_embedding("Texto válido")


def test_persistir_chunk_e_busca_similaridade():
    mock_cur = MagicMock()
    mock_cur.fetchone.return_value = (99,)
    mock_cur.fetchall.return_value = [
        (99, "Resolução CVM 21/2021", "Art. 1º", "Texto", 0.95),
    ]
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cur

    emb = [0.02] * DIMENSAO_ESPERADA
    chunk_id = persistir_chunk(mock_conn, 10, "Art. 1º", "Texto", emb)
    assert chunk_id == 99
    mock_conn.commit.assert_called_once()
    assert "::vector" in mock_cur.execute.call_args[0][0]

    resultados = buscar_chunks_similares(mock_conn, emb, limite=3)
    assert len(resultados) == 1
    assert resultados[0][1] == "Resolução CVM 21/2021"


def test_executar_pipeline_piloto_fim_a_fim_mockado(tmp_path, monkeypatch):
    norma_md = tmp_path / "resol021.md"
    norma_md.write_text(
        "--- TEXTO NORMATIVO ---\nArt. 1º Regra de teste.\n§ 1º Detalhe.",
        encoding="utf-8",
    )
    saida_json = tmp_path / "lote_piloto_sem04.json"

    payload_slm = {
        "orgao": "CVM",
        "tipo_norma": "Resolucao_CVM",
        "tipo_e_numero": "Resolução CVM 21/2021",
        "status_vigencia": "VIGENTE",
        "entidades_citadas": ["Administradores de Carteiras"],
        "normas_revogadas_ou_alteradas": [],
        "resumo_tecnico": "Dispõe sobre administração de carteiras.",
    }

    mock_cur = MagicMock()
    mock_cur.fetchone.side_effect = [None, (7,), (0,), (101,), (102,)]
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cur

    monkeypatch.setattr("src.pipeline_lote_piloto.OUTPUT_PILOTO_JSON", saida_json)
    monkeypatch.setattr("src.pipeline_lote_piloto._resolver_ollama_real_host", lambda: None)
    with (
        patch("src.pipeline_lote_piloto.listar_normas_cvm", return_value=[Path(norma_md)]),
        patch("src.pipeline_lote_piloto.conectar_postgres", return_value=mock_conn),
        patch(
            "src.worker_enrichment.ollama.chat",
            return_value={"message": {"content": json.dumps(payload_slm)}},
        ),
        patch(
            "src.vetorizacao.ollama.embeddings",
            return_value={"embedding": [0.01] * DIMENSAO_ESPERADA},
        ),
    ):
        resultados = executar_pipeline_piloto(limite=1, salvar_no_banco=True)

    assert len(resultados) == 1
    assert resultados[0]["documento_id"] == 7
    assert resultados[0]["total_chunks"] == 2
    assert resultados[0]["chunks_vetorizados"] == 2
    assert saida_json.exists()
    mock_conn.close.assert_called_once()


def test_consultar_rag_mockado():
    with (
        patch("src.consultar_cvm.garantir_ollama"),
        patch(
            "src.consultar_cvm._buscar_contexto_rag",
            return_value=(
                "- Norma: Resolução CVM 21/2021\n  Trecho: Art. 1º\n  Texto: Regra teste.",
                ["Resolução CVM 21/2021 (Art. 1º | sim=0.910)"],
            ),
        ),
        patch(
            "src.consultar_cvm._gerar_resposta_ollama",
            return_value="A Resolução CVM 21/2021 trata da regra teste.",
        ),
    ):
        resp, fontes = consultar_rag("O que diz a Resolução 21?")

    assert "Resolução CVM 21/2021" in resp
    assert len(fontes) == 1
    assert "sim=0.910" in fontes[0]


def test_buscar_chunks_hibrido_e_roteador():
    mock_cur = MagicMock()
    mock_cur.fetchall.return_value = [
        (1, "Resolução CVM nº 21", "Art. 1º > § 1º", "Texto", 0.88),
    ]
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cur

    emb = [0.01] * DIMENSAO_ESPERADA
    res = buscar_chunks_hibrido(mock_conn, "categorias", emb, limite=3, numero_norma_filtro="21")
    assert len(res) == 1
    assert "plainto_tsquery" in mock_cur.execute.call_args[0][0]

    # Pergunta panorâmica com palavra "normas" deve ir para as mais recentes
    indice = [
        {"norma": "Resolução CVM nº 104", "tag": "Normas Contabeis", "assunto": "normas contábeis"},
        {"norma": "Resolução CVM nº 251", "tag": "Agencias", "assunto": "Altera a Resolução CVM nº 9"},
    ]
    panoramicas = buscar_normas("quais as principais e mais recentes normas", indice)
    assert panoramicas[0]["norma"] == "Resolução CVM nº 251"

    with (
        patch("src.consultar_cvm.garantir_ollama"),
        patch(
            "src.consultar_cvm._buscar_contexto_rag",
            return_value=("contexto", ["Resolução CVM nº 21 (Art. 1º | score=0.720)"]),
        ),
        patch("src.consultar_cvm._gerar_resposta_ollama", return_value="Resposta híbrida."),
    ):
        resp, _fontes, estrategia = consultar_hibrido("Quais categorias da Resolução 21?")
    assert estrategia == "RAG pgvector+lexical"
    assert resp == "Resposta híbrida."


def test_proxy_cvm_comandos_e_modo_hibrido():
    CVMProxyHandler.modo = "hibrido"
    CVMProxyHandler.num_gpu = 16

    assert "RAG pgvector" in (_tratar_comando_chat("!depois") or "")
    assert CVMProxyHandler.modo == "depois"
    assert "pré-filtro" in (_tratar_comando_chat("!rag") or "")
    assert CVMProxyHandler.modo == "antes"
    assert "num_gpu atualizado para 20" in (_tratar_comando_chat("!gpu 20") or "")
    assert CVMProxyHandler.num_gpu == 20
    assert "num_thread atualizado para 4" in (_tratar_comando_chat("!thread 4") or "")
    assert CVMProxyHandler.num_thread == 4
    assert "num_thread=4" in (_tratar_comando_chat("!modo") or "")
    assert "HÍBRIDO" in (_tratar_comando_chat("!hibrido") or "")

    with patch("src.proxy_cvm.consultar_cvm.garantir_ollama"):
        ok, _payload, msg = _preparar_payload_ollama("como funciona?", "qwen2.5-coder:7b", 16, False)
    assert not ok
    assert "Não consegui entender" in msg


def test_consultar_super_fusao_e_travas():
    with patch("src.consultar_cvm.garantir_ollama"):
        resp_vaga, fontes_vaga, est_vaga = consultar_super("como funciona?")
        assert est_vaga == "Clarificação"
        assert fontes_vaga == []
        assert "Não consegui entender" in resp_vaga

        resp_org, fontes_org, est_org = consultar_super("Como funciona o Pix no Banco Central?")
        assert est_org == "Filtro de escopo"
        assert fontes_org == []
        assert "Não possuo conhecimento" in resp_org

    with (
        patch("src.consultar_cvm.garantir_ollama"),
        patch(
            "src.consultar_cvm._buscar_contexto_rag",
            return_value=("Art. 1º § 2º: R$ 550.000,00", ["Resolução CVM nº 21 (Art. 1º > § 2º | score=0.485)"]),
        ),
        patch("src.consultar_cvm._gerar_resposta_ollama", return_value="Mínimo de R$ 550.000,00."),
    ):
        resp_ok, fontes_ok, est_ok = consultar_super(
            "Qual o patrimônio líquido mínimo para administrador fiduciário?"
        )
    assert est_ok == "Super (Fusão RAG+Local)"
    assert any("Resolução CVM nº 21" in f for f in fontes_ok)
    assert "550.000,00" in resp_ok


def test_proxy_cvm_passthrough_outros_modelos():
    alvos = {"cvm-resolucoes"}
    assert _eh_modelo_interceptado("cvm-resolucoes", alvos) is True
    assert _eh_modelo_interceptado("cvm-resolucoes:latest", alvos) is True
    assert _eh_modelo_interceptado("qwen2.5:3b", alvos) is False
    assert _eh_modelo_interceptado("qwen2.5-coder:7b", alvos) is False
    assert _eh_modelo_interceptado("llama3.2:latest", alvos) is False


def test_buscar_normas_respeita_especie_e_nao_retorna_numeros_errados():
    from src.consultar_cvm import _montar_contexto_super, buscar_normas

    indice_fake = [
        {"norma": "Resolução CVM nº 160", "tag": "Ofertas", "assunto": "Ofertas públicas"},
        {"norma": "Resolução CVM nº 70", "tag": "Companhia", "assunto": "Percentual mínimo necessário"},
        {"norma": "Instrução CVM nº 165", "tag": "Companhia", "assunto": "Cancelamento de registro"},
    ]
    # Quando pede Instrução 165, retorna Instrução 165 (não Resolução 160)
    res_inst = buscar_normas("poderia me passar a instrução numero 165", indice_fake)
    assert [r["norma"] for r in res_inst] == ["Instrução CVM nº 165"]

    # Quando pede números inexistentes (282, 324), retorna vazio em vez de aproximação errada
    res_miss = buscar_normas("poderia me passar as instruções numero 282, 324", indice_fake)
    assert res_miss == []

    # Pergunta vaga sem termo regulatório cai em Clarificação
    with patch("src.consultar_cvm.garantir_ollama"):
        _ctx, _fontes, est = _montar_contexto_super("qual necessidade da cvm")
    assert est == "Clarificação"


def test_bloqueio_outros_idiomas():
    from src.consultar_cvm import RESPOSTA_APENAS_PORTUGUES, _eh_outro_idioma, consultar_super

    assert _eh_outro_idioma("What is CVM Resolution 175?") is True
    assert _eh_outro_idioma("¿Cómo funciona la CVM?") is True
    assert _eh_outro_idioma("Bonjour, comment ça va?") is True
    assert _eh_outro_idioma("Quais regras de crowdfunding e suitability na CVM?") is False

    with patch("src.consultar_cvm.garantir_ollama"):
        resp, fontes, est = consultar_super("What is CVM Resolution 175 about?")
    assert est == "Idioma não suportado"
    assert fontes == []
    assert resp == RESPOSTA_APENAS_PORTUGUES


def test_buscar_normas_oficios_notas_consultas_e_prioridade_especie():
    from src.consultar_cvm import buscar_normas

    indice_fake = [
        {"norma": "Instrução CVM nº 168", "tag": "Inst", "assunto": "Ajustes"},
        {"norma": "Deliberação CVM nº 168", "tag": "Delib", "assunto": "Prorroga prazo da Instrução 204/93"},
        {"norma": "Ofício-Circular CVM/SEP 01/00", "tag": "Oficio", "assunto": "Prazo periódico"},
        {"norma": "Nota Explicativa CVM 01", "tag": "Nota", "assunto": "Instalação da CVM"},
        {"norma": "Consulta Pública SNC 03/26", "tag": "Edital", "assunto": "Edital"},
    ]

    r_delib = buscar_normas(
        "Quais são as normas da Deliberação CVM nº 168 (sobre a Instrução 204/93)?",
        indice_fake,
    )
    assert [r["norma"] for r in r_delib] == ["Deliberação CVM nº 168"]

    r_oficio = buscar_normas("O que determina o Ofício Circular CVM nº 01/00?", indice_fake)
    assert [r["norma"] for r in r_oficio] == ["Ofício-Circular CVM/SEP 01/00"]

    r_nota = buscar_normas("Sobre o que trata a Nota Explicativa CVM nº 01?", indice_fake)
    assert [r["norma"] for r in r_nota] == ["Nota Explicativa CVM 01"]

    r_cons = buscar_normas("Qual é o conteúdo da Consulta Pública SNC 03/26?", indice_fake)
    assert [r["norma"] for r in r_cons] == ["Consulta Pública SNC 03/26"]

    # Desempate por assunto quando há múltiplos Ofícios Circulares com mesmo número
    indice_empate = [
        {"norma": "Ofício-Circular CVM/SEP 02/14", "tag": "Oficio", "assunto": "Formulário de Referência"},
        {"norma": "Ofício-Circular CVM/SIN 02/14", "tag": "Oficio", "assunto": "Resolução CORECON nº 601/14"},
    ]
    r_emp = buscar_normas("Qual é o conteúdo do Ofício Circular CVM nº 02/14 (sobre Resolução CORECON nº 601/14)?", indice_empate, top_k=1)
    assert [r["norma"] for r in r_emp] == ["Ofício-Circular CVM/SIN 02/14"]
