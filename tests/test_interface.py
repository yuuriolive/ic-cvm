"""Testes da interface web (src/interface.py).

- Formatação: funções puras, sem Streamlit rodando.
- Página: o ``AppTest`` do Streamlit roda a página sem navegador. A busca e o banco são trocados por
  versões falsas, então esses testes rodam em qualquer lugar, inclusive no CI.
- Integração: a página com o banco (e o Ollama) de verdade; pulados sem o docker-compose no ar.
"""

import json
from pathlib import Path

import psycopg
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import buscar as motor
from buscar import Resultado
from carregar_banco import DSN_PADRAO, OLLAMA_URL_PADRAO, gerar_embeddings_ollama
from interface import (
    ERRO_BANCO,
    EXEMPLOS,
    descrever_assuntos,
    descrever_local,
    descrever_origem,
    escapar_markdown,
    formatar_numero,
    ler_links_das_normas,
    texto_para_markdown,
)

RAIZ = Path(__file__).resolve().parents[1]
PAGINA = RAIZ / "src" / "interface.py"
HASH_RES44 = "946d5e0f70f92ae95a69eadf1cb8506100bf173b8f76ea4c970fe8f3d17c6903"  # resol044 .docx
LINK_RES44 = "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol044.html"

ACERVO_FALSO = {
    "normas": 13,
    "trechos": 1933,
    "assuntos": ["Companhias Abertas", "Suitability"],
}


def _resultado(**campos) -> Resultado:
    base = {
        "chunk_id": 1,
        "norma": "Resolução CVM nº 44/2021",
        "hierarquia": "Capítulo III > Art. 5º",
        "texto": (
            "Resolução CVM nº 44/2021 | CAPÍTULO III > Art. 5º\n"
            "Art. 5º A divulgação de ato ou fato relevante deve ocorrer, sempre que possível, "
            "antes do início ou após o encerramento dos negócios."
        ),
        "assuntos": ["Companhias Abertas"],
        "status_vigencia": "VIGENTE",
        "hash_sha256": HASH_RES44,
        "posicao_vetorial": 1,
        "similaridade": 0.676,
    }
    return Resultado(**(base | campos))


# ---------------------------------------------------------------------------------------------
# Formatação
# ---------------------------------------------------------------------------------------------


def test_escapar_markdown_evita_formula_lista_e_italico():
    assert escapar_markdown("R$ 1.000,00 a R$ 2.000,00") == r"R\$ 1\.000,00 a R\$ 2\.000,00"
    assert escapar_markdown("1. primeiro item") == r"1\. primeiro item"
    assert escapar_markdown("*grifo* e [nota]") == r"\*grifo\* e \[nota\]"


def test_texto_para_markdown_mantem_uma_linha_por_inciso():
    texto = "Art. 1º Esta Resolução dispõe sobre:\nI – a divulgação;\n    II – a negociação."

    assert texto_para_markdown(texto) == (
        r"Art\. 1º Esta Resolução dispõe sobre\:" + "  \n"
        r"I – a divulgação;" + "  \n"
        r"II – a negociação\."
    )


def test_descrever_local_simples_e_artigo_dividido():
    assert descrever_local(_resultado()) == "Capítulo III › Art. 5º"
    assert (
        descrever_local(_resultado(hierarquia="Capítulo V > Art. 57", parte=2, total_partes=3))
        == "Capítulo V › Art. 57 (parte 2 de 3)"
    )


def test_formatar_numero_com_ponto_de_milhar():
    assert formatar_numero(1933) == "1.933"
    assert formatar_numero(13) == "13"


def test_descrever_assuntos():
    assert descrever_assuntos(["Companhias Abertas"]) == "Assunto: Companhias Abertas"
    assert (
        descrever_assuntos(["Companhias Abertas", "Ofertas Públicas"])
        == "Assuntos: Companhias Abertas, Ofertas Públicas"
    )
    assert descrever_assuntos([]) == "Assunto: não informado"


def test_descrever_origem():
    assert descrever_origem(_resultado(posicao_lexical=19)) == (
        "Encontrado na busca por sentido (1º lugar, similaridade 0,68) "
        "e na busca por palavras (19º lugar)."
    )
    assert descrever_origem(_resultado(posicao_vetorial=None, posicao_lexical=2)) == (
        "Encontrado na busca por palavras (2º lugar)."
    )
    assert descrever_origem(_resultado(posicao_vetorial=None)) == ""


def test_links_das_normas_vem_do_manifesto():
    links = ler_links_das_normas(RAIZ / "data_lake" / "manifest.json")

    assert links[HASH_RES44] == LINK_RES44


def test_links_ignora_manifesto_ausente_e_entrada_sem_url(tmp_path):
    manifesto = tmp_path / "manifest.json"
    manifesto.write_text(
        json.dumps({"a" * 64: {"url_origem": "https://exemplo"}, "b" * 64: {}}), encoding="utf-8"
    )

    assert ler_links_das_normas(manifesto) == {"a" * 64: "https://exemplo"}
    assert ler_links_das_normas(tmp_path / "nao_existe.json") == {}


# ---------------------------------------------------------------------------------------------
# Página (AppTest, com busca e banco falsos)
# ---------------------------------------------------------------------------------------------


class BuscaFalsa:
    """Substitui buscar.buscar: guarda os argumentos e devolve resultados prontos."""

    def __init__(self, resultados=None, erro: Exception | None = None):
        self.resultados = [_resultado()] if resultados is None else resultados
        self.erro = erro
        self.chamadas = []

    def __call__(self, pergunta, k, modo, assuntos, apenas_vigentes):
        self.chamadas.append((pergunta, k, modo, assuntos, apenas_vigentes))
        if self.erro:
            raise self.erro
        return self.resultados


@pytest.fixture
def pagina(monkeypatch):
    """Monta a página com acervo e busca falsos; devolve (AppTest, busca falsa)."""
    st.cache_data.clear()  # o acervo fica em cache entre execuções
    busca = BuscaFalsa()
    monkeypatch.setattr(motor, "resumo_acervo", lambda: dict(ACERVO_FALSO))
    monkeypatch.setattr(motor, "buscar", busca)
    yield AppTest.from_file(str(PAGINA), default_timeout=30), busca
    st.cache_data.clear()


def _texto(app: AppTest) -> str:
    """Todo o texto de markdown e legendas da página, sem as barras de escape."""
    partes = [m.value for m in app.markdown] + [c.value for c in app.caption]
    return "\n".join(partes).replace("\\", "")


def _perguntar(app: AppTest, pergunta: str) -> AppTest:
    app.text_input(key="pergunta").input(pergunta)
    app.form_submit_button[0].click()
    return app.run()


def test_pagina_inicial_mostra_acervo_e_exemplos(pagina):
    app, busca = pagina

    app.run()

    assert not app.exception
    assert app.title[0].value == "🔎 Busca nas normas da CVM"
    assert "Pesquisa em 13 normas da CVM, divididas em 1.933 trechos." in _texto(app)
    assert [b.label for b in app.button if b.key and b.key.startswith("exemplo_")] == EXEMPLOS
    assert app.multiselect(key="assuntos").options == ACERVO_FALSO["assuntos"]
    assert busca.chamadas == []


def test_busca_mostra_norma_artigo_assunto_e_texto(pagina):
    app, _ = pagina
    app.run()

    _perguntar(app, "Quando a companhia deve divulgar fato relevante?")

    assert not app.exception
    texto = _texto(app)
    assert "1. Resolução CVM nº 44/2021** — Capítulo III › Art. 5º" in texto
    assert "Assunto: Companhias Abertas" in texto
    assert "Art. 5º A divulgação de ato ou fato relevante deve ocorrer" in texto
    assert f"[Ver a norma no site da CVM]({LINK_RES44})" in texto
    assert "Encontrado na busca por sentido (1º lugar, similaridade 0,68)." in texto


def test_opcoes_da_barra_lateral_vao_para_a_busca(pagina):
    app, busca = pagina
    app.run()
    app.radio(key="modo").set_value("lexical")
    app.slider(key="k").set_value(3)
    app.multiselect(key="assuntos").select("Suitability")
    app.checkbox(key="vigentes").uncheck()

    _perguntar(app, "perfil do cliente")

    assert busca.chamadas[-1] == ("perfil do cliente", 3, "lexical", ["Suitability"], False)


def test_sem_filtro_de_assunto_busca_em_todos(pagina):
    app, busca = pagina
    app.run()

    _perguntar(app, "fato relevante")

    assert busca.chamadas == [("fato relevante", 5, "hibrida", None, True)]


def test_exemplo_preenche_a_pergunta_e_busca(pagina):
    app, busca = pagina
    app.run()

    app.button(key="exemplo_1").click().run()

    assert busca.chamadas[-1][0] == EXEMPLOS[1]
    assert app.text_input(key="pergunta").value == EXEMPLOS[1]
    assert "Resolução CVM nº 44/2021" in _texto(app)


def test_pergunta_vai_para_o_endereco_da_pagina(pagina):
    app, _ = pagina
    app.run()

    _perguntar(app, "fato relevante")

    assert app.query_params["pergunta"] == "fato relevante"


def test_endereco_com_pergunta_ja_abre_com_a_busca(pagina):
    app, busca = pagina
    app.query_params["pergunta"] = "fato relevante"

    app.run()

    assert busca.chamadas == [("fato relevante", 5, "hibrida", None, True)]
    assert app.text_input(key="pergunta").value == "fato relevante"
    assert "Resolução CVM nº 44/2021" in _texto(app)


def test_artigo_dividido_mostra_a_parte(pagina):
    app, busca = pagina
    busca.resultados = [_resultado(hierarquia="Capítulo V > Art. 57", parte=2, total_partes=2)]
    app.run()

    _perguntar(app, "oferta a mercado")

    assert "Capítulo V › Art. 57 (parte 2 de 2)" in _texto(app)


def test_norma_nao_vigente_e_sinalizada(pagina):
    app, busca = pagina
    busca.resultados = [_resultado(status_vigencia="REVOGADA")]
    app.run()

    _perguntar(app, "fato relevante")

    assert "⚠️ revogada" in _texto(app)


def test_pergunta_vazia_pede_para_digitar(pagina):
    app, busca = pagina
    app.run()

    app.form_submit_button[0].click().run()

    assert app.warning[0].value == "Digite uma pergunta para buscar."
    assert busca.chamadas == []


def test_nenhum_resultado(pagina):
    app, busca = pagina
    busca.resultados = []
    app.run()

    _perguntar(app, "pergunta sem resposta")

    assert "Nenhum trecho encontrado" in app.info[0].value


def test_ollama_fora_do_ar_sugere_busca_por_palavras(pagina):
    app, busca = pagina
    busca.erro = RuntimeError("Ollama fora do ar em http://localhost:11434.")
    app.run()

    _perguntar(app, "fato relevante")

    assert not app.exception
    assert "Ollama fora do ar" in app.error[0].value
    assert "Por palavras" in app.info[0].value


def test_banco_fora_do_ar(pagina, monkeypatch):
    app, _ = pagina

    def banco_parado():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(motor, "resumo_acervo", banco_parado)

    app.run()

    assert not app.exception
    assert app.error[0].value == ERRO_BANCO
    assert not app.text_input  # a página para antes do campo de pergunta


def test_banco_vazio(pagina, monkeypatch):
    app, _ = pagina
    monkeypatch.setattr(motor, "resumo_acervo", lambda: {"normas": 0, "trechos": 0, "assuntos": []})

    app.run()

    assert "O banco está vazio" in app.warning[0].value


# ---------------------------------------------------------------------------------------------
# Integração: a página com o banco (e o Ollama) de verdade
# ---------------------------------------------------------------------------------------------


def _piloto_carregado() -> bool:
    try:
        with psycopg.connect(DSN_PADRAO, connect_timeout=2) as conexao:
            (total,) = conexao.execute(
                "SELECT count(embedding) FROM chunks_regulatorios"
            ).fetchone()
            return total > 0
    except psycopg.Error:
        return False


def _ollama_disponivel() -> bool:
    try:
        gerar_embeddings_ollama(["teste"], url=OLLAMA_URL_PADRAO, timeout=120)
        return True
    except RuntimeError:
        return False


piloto = pytest.mark.skipif(
    not _piloto_carregado(), reason="banco parado ou lote piloto não carregado"
)


@pytest.fixture
def pagina_real():
    st.cache_data.clear()
    yield AppTest.from_file(str(PAGINA), default_timeout=120)
    st.cache_data.clear()


@piloto
def test_pagina_real_busca_por_palavras(pagina_real):
    pagina_real.run()
    pagina_real.radio(key="modo").set_value("lexical")

    _perguntar(pagina_real, "FI-FGTS")

    assert not pagina_real.exception
    assert pagina_real.markdown[0].value.startswith("**1\\. Resolução CVM nº 82/2022**")


@piloto
@pytest.mark.skipif(not _ollama_disponivel(), reason="Ollama parado ou bge-m3 não baixado")
def test_pagina_real_busca_hibrida(pagina_real):
    pagina_real.run()

    _perguntar(
        pagina_real, "Quando a empresa tem que avisar o mercado sobre um acontecimento importante?"
    )

    assert not pagina_real.exception
    assert pagina_real.markdown[0].value.startswith("**1\\. Resolução CVM nº 44/2021**")
    assert f"[Ver a norma no site da CVM]({LINK_RES44})" in _texto(pagina_real)
