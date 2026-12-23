"""Interface web da busca nas normas da CVM (Streamlit).

O usuário digita uma pergunta e vê os trechos de norma mais relevantes, com a norma, o artigo e o
assunto de cada um. A busca é a do buscar.py: híbrida (por sentido + por palavras) por padrão.

Pré-requisitos: ``docker compose up -d`` e o lote piloto carregado no banco
(``python src/pipeline_lote_piloto.py``).

Uso::

    streamlit run src/interface.py

A página abre no navegador, em http://localhost:8501.
"""

import json
import re
from pathlib import Path

import psycopg
import streamlit as st

import buscar as motor
from buscar import Resultado
from datalake_manager import CAMINHO_MANIFESTO

RAIZ = Path(__file__).resolve().parents[1]

MODOS = {
    "hibrida": "Híbrida (recomendada)",
    "vetorial": "Por sentido",
    "lexical": "Por palavras",
}
AJUDA_MODOS = (
    "**Por sentido** entende a pergunta mesmo quando ela usa palavras diferentes das da norma. "
    "**Por palavras** procura os termos exatos, como siglas e nomes técnicos. "
    "A **híbrida** junta as duas."
)
EXEMPLOS = [
    "Quando a companhia deve divulgar fato relevante?",
    "Como prevenir lavagem de dinheiro?",
    "Como saber se o investimento combina com o perfil do cliente?",
    "Quais são as regras do FI-FGTS?",
]
ERRO_BANCO = (
    "Não consegui conectar ao banco de dados. Abra o Docker Desktop e rode "
    "`docker compose up -d` na pasta do projeto."
)

# Caracteres que o Markdown do Streamlit interpretaria: "R$ 10 ... R$ 20" viraria fórmula,
# "1." no começo da linha viraria lista, "*" viraria itálico etc.
_ESPECIAIS_MARKDOWN = re.compile(r"([\\`*_{}\[\]()<>#+\-=.!|~$&:])")


# ---------------------------------------------------------------------------------------------
# Formatação (funções puras, testadas em tests/test_interface.py)
# ---------------------------------------------------------------------------------------------


def escapar_markdown(texto: str) -> str:
    """Faz o Streamlit mostrar o texto exatamente como está, sem interpretar Markdown."""
    return _ESPECIAIS_MARKDOWN.sub(r"\\\1", texto)


def texto_para_markdown(texto: str) -> str:
    """Escapa o texto e mantém as quebras de linha (cada inciso e parágrafo na sua linha).

    Os espaços no começo da linha saem porque, no Markdown, uma linha recuada vira bloco de código.
    """
    return "  \n".join(escapar_markdown(linha.strip()) for linha in texto.splitlines())


def descrever_local(resultado: Resultado) -> str:
    """Onde o trecho está na norma: 'Capítulo V › Art. 57 (parte 2 de 3)'."""
    local = resultado.hierarquia.replace(" > ", " › ")
    if resultado.total_partes > 1:
        local += f" (parte {resultado.parte} de {resultado.total_partes})"
    return local


def formatar_numero(valor: int) -> str:
    """1933 vira '1.933'."""
    return f"{valor:,}".replace(",", ".")


def descrever_assuntos(assuntos: list[str]) -> str:
    if not assuntos:
        return "Assunto: não informado"
    rotulo = "Assunto" if len(assuntos) == 1 else "Assuntos"
    return f"{rotulo}: {', '.join(assuntos)}"


def descrever_origem(resultado: Resultado) -> str:
    """Diz em qual busca (por sentido, por palavras ou nas duas) o trecho apareceu, e em que lugar."""
    partes = []
    if resultado.posicao_vetorial is not None:
        detalhe = f"{resultado.posicao_vetorial}º lugar"
        if resultado.similaridade is not None:
            similaridade = f"{resultado.similaridade:.2f}".replace(".", ",")
            detalhe += f", similaridade {similaridade}"
        partes.append(f"por sentido ({detalhe})")
    if resultado.posicao_lexical is not None:
        partes.append(f"por palavras ({resultado.posicao_lexical}º lugar)")
    if not partes:
        return ""
    return "Encontrado na busca " + " e na busca ".join(partes) + "."


def ler_links_das_normas(caminho_manifesto: Path) -> dict[str, str]:
    """{SHA-256 do arquivo da norma: página oficial da norma no site da CVM}."""
    if not caminho_manifesto.is_file():
        return {}
    manifesto = json.loads(caminho_manifesto.read_text(encoding="utf-8"))
    return {
        sha256: entrada["url_origem"]
        for sha256, entrada in manifesto.items()
        if entrada.get("url_origem")
    }


# ---------------------------------------------------------------------------------------------
# Página
# ---------------------------------------------------------------------------------------------


@st.cache_data(ttl=60, show_spinner=False)
def carregar_acervo() -> dict:
    """Normas, trechos e assuntos do banco; guardado por 1 minuto para não consultar a cada clique."""
    return motor.resumo_acervo()


def usar_exemplo(exemplo: str) -> None:
    st.session_state.pergunta = exemplo


def mostrar_exemplos() -> None:
    st.caption("Ou experimente um exemplo:")
    for indice, exemplo in enumerate(EXEMPLOS):
        st.button(
            exemplo,
            key=f"exemplo_{indice}",
            on_click=usar_exemplo,
            args=(exemplo,),
            type="tertiary",
            icon=":material/arrow_forward:",
        )


def mostrar_resultado(posicao: int, resultado: Resultado, link: str | None) -> None:
    with st.container(border=True):
        st.markdown(
            f"**{posicao}\\. {escapar_markdown(resultado.norma)}** — "
            f"{escapar_markdown(descrever_local(resultado))}"
        )
        detalhes = [escapar_markdown(descrever_assuntos(resultado.assuntos))]
        if resultado.status_vigencia != "VIGENTE":
            detalhes.append(f"⚠️ {escapar_markdown(resultado.status_vigencia.lower())}")
        if link:
            detalhes.append(f"[Ver a norma no site da CVM]({link})")
        st.caption(" · ".join(detalhes))
        st.markdown(texto_para_markdown(resultado.corpo))
        origem = descrever_origem(resultado)
        if origem:
            st.caption(escapar_markdown(origem))


def main() -> None:
    st.set_page_config(page_title="Busca nas normas da CVM", page_icon="🔎")
    st.title("🔎 Busca nas normas da CVM")

    try:
        acervo = carregar_acervo()
    except psycopg.Error:
        st.error(ERRO_BANCO)
        st.stop()
    if not acervo["trechos"]:
        st.warning(
            "O banco está vazio. Carregue as normas com `python src/pipeline_lote_piloto.py`."
        )
        st.stop()

    st.caption(
        f"Pesquisa em {acervo['normas']} normas da CVM, divididas em "
        f"{formatar_numero(acervo['trechos'])} trechos. Escreva a pergunta com as suas palavras."
    )

    with st.sidebar:
        st.header("Opções da busca")
        modo = st.radio(
            "Tipo de busca", list(MODOS), format_func=MODOS.get, help=AJUDA_MODOS, key="modo"
        )
        k = st.slider("Quantos trechos mostrar", 1, 20, 5, key="k")
        assuntos = st.multiselect(
            "Filtrar por assunto",
            acervo["assuntos"],
            placeholder="Todos os assuntos",
            key="assuntos",
        )
        apenas_vigentes = st.checkbox("Só normas vigentes", value=True, key="vigentes")
        with st.expander("Como funciona"):
            st.markdown(
                "Cada trecho das normas foi transformado pelo modelo **BAAI/bge-m3** em uma lista "
                "de 1.024 números (embedding) que representa o seu sentido, guardada no "
                "**PostgreSQL com pgvector**. A pergunta passa pelo mesmo modelo, e a busca traz "
                "os trechos de sentido mais parecido, junto com os que têm as mesmas palavras."
            )

    # A pergunta também fica no endereço da página (?pergunta=...): atualizar a página não perde a
    # busca, e o link de uma pesquisa pode ser guardado ou enviado.
    if "pergunta" not in st.session_state and st.query_params.get("pergunta"):
        st.session_state.pergunta = st.query_params["pergunta"]

    with st.form("busca"):
        st.text_input(
            "Sua pergunta",
            key="pergunta",
            placeholder="Ex.: Quando a companhia deve divulgar fato relevante?",
        )
        enviado = st.form_submit_button("Buscar", type="primary", icon=":material/search:")

    pergunta = st.session_state.get("pergunta", "").strip()
    if not pergunta:
        st.query_params.pop("pergunta", None)
        if enviado:
            st.warning("Digite uma pergunta para buscar.")
        mostrar_exemplos()
        return
    st.query_params["pergunta"] = pergunta

    try:
        with st.spinner("Buscando nas normas..."):
            resultados = motor.buscar(pergunta, k, modo, assuntos or None, apenas_vigentes)
    except RuntimeError as erro:  # Ollama fora do ar ou modelo não baixado
        st.error(f"Não consegui processar a pergunta com o modelo bge-m3. {erro}")
        st.info("A busca **Por palavras** funciona sem o Ollama: escolha-a nas opções ao lado.")
        return
    except psycopg.Error:
        st.error(ERRO_BANCO)
        return

    if not resultados:
        st.info("Nenhum trecho encontrado. Tente outras palavras ou tire os filtros.")
        return

    total = len(resultados)
    cabecalho = "O trecho mais relevante" if total == 1 else f"Os {total} trechos mais relevantes"
    st.caption(f"{cabecalho} para: {escapar_markdown(pergunta)}")
    links = ler_links_das_normas(RAIZ / CAMINHO_MANIFESTO)
    for posicao, resultado in enumerate(resultados, start=1):
        mostrar_resultado(posicao, resultado, links.get(resultado.hash_sha256))


if __name__ == "__main__":
    main()
