"""Testes da busca híbrida (src/buscar.py).

Os testes de unidade rodam em qualquer lugar. Os de integração usam o lote piloto já carregado no
banco (``python src/carregar_banco.py``) e são pulados sem ele, como no CI. Só o último teste
precisa do Ollama: os demais tiram o vetor da pergunta do próprio banco.
"""

import psycopg
import pytest

from buscar import Resultado, buscar, formatar, fundir_rrf, listar_assuntos, resumo_acervo
from carregar_banco import DSN_PADRAO, OLLAMA_URL_PADRAO, gerar_embeddings_ollama

HASH_RES44 = "946d5e0f70f92ae95a69eadf1cb8506100bf173b8f76ea4c970fe8f3d17c6903"  # resol044 .docx
ASSUNTOS_DO_PILOTO = [
    "Cadastro de Investidores e PLD/FTP",
    "Companhias Abertas",
    "Fundos de Investimento",
    "Intermediários",
    "Ofertas Públicas",
    "Suitability",
]


def _resultado(**campos) -> Resultado:
    base = {
        "chunk_id": 1,
        "norma": "Resolução CVM nº 44/2021",
        "hierarquia": "Capítulo III > Art. 5º",
        "texto": "Resolução CVM nº 44/2021 | Capítulo III > Art. 5º\nArt. 5º A divulgação ...",
        "assuntos": ["Companhias Abertas"],
        "status_vigencia": "VIGENTE",
    }
    return Resultado(**(base | campos))


# ---------------------------------------------------------------------------------------------
# Unidade
# ---------------------------------------------------------------------------------------------


def test_rrf_premia_quem_aparece_nas_duas_listas():
    fundidos = fundir_rrf([[1, 2, 3], [3, 4]])

    assert [chunk_id for chunk_id, _ in fundidos][0] == 3
    assert {chunk_id for chunk_id, _ in fundidos} == {1, 2, 3, 4}


def test_rrf_soma_inverso_da_posicao():
    (_, pontuacao), *_ = fundir_rrf([[7], [7]], k=60)

    assert pontuacao == pytest.approx(2 / 61)


def test_rrf_respeita_os_pesos():
    # Sem peso, 2 (1º na segunda lista) empata com 1 (1º na primeira); com peso menor, perde.
    fundidos = fundir_rrf([[1], [2]], pesos=[1.0, 0.5])

    assert fundidos == [(1, pytest.approx(1 / 61)), (2, pytest.approx(0.5 / 61))]


def test_rrf_exige_um_peso_por_lista():
    with pytest.raises(ValueError):
        fundir_rrf([[1], [2]], pesos=[1.0])


@pytest.mark.parametrize(
    ("argumentos", "mensagem"),
    [
        ({"pergunta": "   "}, "vazia"),
        ({"pergunta": "fato relevante", "modo": "semantica"}, "Modo inválido"),
        ({"pergunta": "fato relevante", "k": 0}, "k deve ser"),
    ],
)
def test_buscar_valida_argumentos(argumentos, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        buscar(conexao=object(), **argumentos)


def test_corpo_tira_o_cabecalho_do_chunk():
    assert _resultado().corpo == "Art. 5º A divulgação ..."


def test_formatar_mostra_norma_hierarquia_e_origem():
    texto = formatar([_resultado(posicao_vetorial=1, similaridade=0.676, posicao_lexical=3)])

    assert "1. Resolução CVM nº 44/2021 | Capítulo III > Art. 5º" in texto
    assert "vetorial #1 (cosseno 0.676) + lexical #3" in texto


def test_formatar_mostra_parte_do_artigo_dividido():
    texto = formatar([_resultado(posicao_lexical=1, parte=2, total_partes=3)])

    assert "1. Resolução CVM nº 44/2021 | Capítulo III > Art. 5º (parte 2 de 3)" in texto


def test_formatar_sem_resultados():
    assert formatar([]) == "Nenhum trecho encontrado."


# ---------------------------------------------------------------------------------------------
# Integração com o lote piloto carregado no banco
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


piloto = pytest.mark.skipif(
    not _piloto_carregado(), reason="banco parado ou lote piloto não carregado"
)


@pytest.fixture
def conexao():
    with psycopg.connect(DSN_PADRAO, autocommit=True) as conn:
        yield conn


def _chunk_da_res44(conexao) -> tuple[int, list[float]]:
    """Id e embedding (já gravado) do Art. 5º da Resolução CVM 44, sobre fato relevante."""
    chunk_id, vetor = conexao.execute(
        "SELECT id, embedding::text FROM chunks_regulatorios "
        "WHERE texto_chunk LIKE %s AND hierarquia_normativa = %s ORDER BY id LIMIT 1",
        ("Resolução CVM nº 44/2021 |%", "Capítulo III > Art. 5º"),
    ).fetchone()
    return chunk_id, [float(valor) for valor in vetor.strip("[]").split(",")]


@piloto
def test_vetorial_acha_o_proprio_chunk_em_primeiro(conexao):
    chunk_id, vetor = _chunk_da_res44(conexao)

    resultados = buscar(
        "fato relevante", 3, "vetorial", conexao=conexao, gerar_embeddings=lambda _: [vetor]
    )

    assert resultados[0].chunk_id == chunk_id
    assert resultados[0].similaridade == pytest.approx(1.0, abs=1e-4)
    assert resultados[0].assuntos == ["Companhias Abertas"]
    assert resultados[0].hash_sha256 == HASH_RES44  # liga o trecho ao manifest.json
    assert (resultados[0].parte, resultados[0].total_partes) == (1, 1)


@piloto
def test_chunk_de_artigo_dividido_sabe_qual_parte_e(conexao):
    chunk_id, vetor, total = conexao.execute(
        """
        SELECT id, embedding::text, partes FROM (
            SELECT id, embedding,
                   row_number() OVER grupo AS parte,
                   count(*) OVER (PARTITION BY documento_id, hierarquia_normativa) AS partes
            FROM chunks_regulatorios
            WINDOW grupo AS (PARTITION BY documento_id, hierarquia_normativa ORDER BY id)
        ) numerados
        WHERE parte = 2 ORDER BY id LIMIT 1
        """
    ).fetchone()
    vetor = [float(valor) for valor in vetor.strip("[]").split(",")]

    resultados = buscar(
        "qualquer", 3, "vetorial", conexao=conexao, gerar_embeddings=lambda _: [vetor]
    )

    (achado,) = [r for r in resultados if r.chunk_id == chunk_id]
    assert (achado.parte, achado.total_partes) == (2, total)


@piloto
def test_lexical_ignora_acento_e_acha_a_norma_certa(conexao):
    resultados = buscar("diretor de relacoes com investidores", 5, "lexical", conexao=conexao)

    # A pergunta veio sem acento; o 1º trecho traz a expressão com acento.
    assert "relações com investidores" in resultados[0].texto.lower()


@piloto
def test_lexical_acha_sigla(conexao):
    resultados = buscar("FI-FGTS", 3, "lexical", conexao=conexao)

    assert resultados[0].norma == "Resolução CVM nº 82/2022"


@piloto
def test_filtro_por_assunto(conexao):
    resultados = buscar("perfil do cliente", 5, "lexical", ["Suitability"], conexao=conexao)

    assert resultados
    assert {r.norma for r in resultados} == {"Resolução CVM nº 30/2021"}


@piloto
def test_hibrida_junta_as_duas_buscas(conexao):
    chunk_id, vetor = _chunk_da_res44(conexao)

    resultados = buscar(
        "divulgação de ato ou fato relevante",
        5,
        conexao=conexao,
        gerar_embeddings=lambda _: [vetor],
    )

    assert len(resultados) == 5
    assert resultados[0].chunk_id == chunk_id
    assert resultados[0].posicao_vetorial == 1
    assert any(r.posicao_lexical is not None for r in resultados)
    pontuacoes = [r.pontuacao for r in resultados]
    assert pontuacoes == sorted(pontuacoes, reverse=True)


@piloto
def test_hibrida_pede_um_unico_embedding_por_pergunta(conexao):
    _, vetor = _chunk_da_res44(conexao)
    chamadas = []

    def embeddings(textos):
        chamadas.append(textos)
        return [vetor]

    buscar("fato relevante", 3, conexao=conexao, gerar_embeddings=embeddings)

    assert chamadas == [["fato relevante"]]


@piloto
def test_lexical_nao_chama_o_ollama(conexao):
    def proibido(textos):
        raise AssertionError("a busca lexical não deveria gerar embedding")

    assert buscar("fato relevante", 3, "lexical", conexao=conexao, gerar_embeddings=proibido)


@piloto
def test_listar_assuntos_do_piloto(conexao):
    assert listar_assuntos(conexao) == ASSUNTOS_DO_PILOTO


@piloto
def test_sem_conexao_as_funcoes_abrem_a_propria():
    assert listar_assuntos() == ASSUNTOS_DO_PILOTO
    assert buscar("FI-FGTS", 1, "lexical")[0].norma == "Resolução CVM nº 82/2022"


@piloto
def test_resumo_acervo(conexao):
    resumo = resumo_acervo(conexao)

    assert resumo["normas"] >= 1
    assert resumo["trechos"] >= resumo["normas"]
    assert resumo["assuntos"] == ASSUNTOS_DO_PILOTO


# ---------------------------------------------------------------------------------------------
# De ponta a ponta, com o bge-m3 de verdade
# ---------------------------------------------------------------------------------------------


def _ollama_disponivel() -> bool:
    try:
        gerar_embeddings_ollama(["teste"], url=OLLAMA_URL_PADRAO, timeout=120)
        return True
    except RuntimeError:
        return False


@piloto
@pytest.mark.skipif(not _ollama_disponivel(), reason="Ollama parado ou bge-m3 não baixado")
@pytest.mark.parametrize(
    ("pergunta", "norma_esperada"),
    [
        (
            "Quando a empresa tem que avisar o mercado sobre um acontecimento importante?",
            "Resolução CVM nº 44/2021",
        ),
        ("O que fazer para prevenir lavagem de dinheiro?", "Resolução CVM nº 50/2021"),
        (
            "Quais cuidados a corretora deve ter para saber se o investimento combina com o "
            "perfil do cliente?",
            "Resolução CVM nº 30/2021",
        ),
    ],
)
def test_pergunta_em_linguagem_comum_acha_a_norma_certa(conexao, pergunta, norma_esperada):
    resultados = buscar(pergunta, 3, conexao=conexao)

    assert resultados[0].norma == norma_esperada
