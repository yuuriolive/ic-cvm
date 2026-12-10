import json
import re

import pytest

from chunker import (
    CONTINUACAO,
    dividir_texto,
    fatiar_documento,
    fatiar_texto_normativo,
    montar_saida,
    nome_da_norma,
    processar_arquivo,
)
from conftest import RAIZ
from separar_estrutura import Paragrafo, processar_docx, separar_estrutura

DOCX_REAIS = sorted((RAIZ / "data_lake" / "raw").glob("*.docx"))


def documento(*textos, ementa=None, titulo="Resolução CVM nº 1, de 2 de janeiro de 2024"):
    estrutura = separar_estrutura([Paragrafo(texto=t) for t in textos])
    return {
        "arquivo_origem": "data_lake/raw/norma.docx",
        "hash_sha256": "a" * 64,
        "titulo": titulo,
        "ementa": ementa,
        "trechos": estrutura["trechos"],
    }


def corpo(chunk: dict) -> str:
    """Texto do chunk sem a linha de cabeçalho."""
    return chunk["texto_chunk"].split("\n", 1)[1]


def palavras(texto: str) -> list[str]:
    return re.findall(r"\w+", texto)


# ---------- texto puro (versão do roteiro) ----------


def test_fatiar_texto_normativo_exemplo_do_roteiro():
    exemplo = (
        "Art. 1º Esta norma dispõe sobre regras.\n\nArt. 2º As penalidades aplicam-se em 30 dias."
    )

    assert fatiar_texto_normativo(exemplo) == [
        "Art. 1º Esta norma dispõe sobre regras.\n\nArt. 2º As penalidades aplicam-se em 30 dias."
    ]
    assert len(fatiar_texto_normativo(exemplo, tamanho_maximo=50)) == 2


def test_fatiar_texto_normativo_quebra_paragrafo_grande_sem_perder_texto():
    texto = "Art. 1º Introdução.\n\n" + " ".join(f"Frase número {i}." for i in range(200))

    chunks = fatiar_texto_normativo(texto, tamanho_maximo=300)

    assert all(len(c) <= 300 for c in chunks)
    assert palavras(" ".join(chunks)) == palavras(texto)


def test_fatiar_texto_vazio():
    assert fatiar_texto_normativo("  \n\n ") == []


def test_dividir_texto_por_linha_frase_e_palavra():
    texto = "linha curta\n" + "a" * 50 + ". " + "b" * 30 + "\n" + "c" * 95

    partes = dividir_texto(texto, 40)

    assert all(len(p) <= 40 for p in partes)
    assert "".join(palavras(" ".join(partes))) == "".join(palavras(texto))


# ---------- estrutura ----------


def test_artigo_inteiro_fica_em_um_chunk_com_cabecalho():
    doc = documento(
        "CAPÍTULO I – ÂMBITO E FINALIDADE",
        "Art. 1º Esta Resolução regula testes.",
        "Parágrafo único. Aplica-se a todos.",
    )

    (chunk,) = fatiar_documento(doc)

    assert chunk["hierarquia_normativa"] == "Capítulo I > Art. 1º"
    assert chunk["texto_chunk"] == (
        "Resolução CVM nº 1/2024 | CAPÍTULO I – ÂMBITO E FINALIDADE > Art. 1º\n"
        "Art. 1º Esta Resolução regula testes.\n"
        "Parágrafo único. Aplica-se a todos."
    )
    assert chunk["num_caracteres"] == len(chunk["texto_chunk"])


def test_ementa_e_preambulo_viram_chunks_proprios():
    doc = documento(
        "O PRESIDENTE DA CVM torna público:", "Art. 1º Teste.", ementa="Dispõe sobre X."
    )

    chunks = fatiar_documento(doc)

    assert [c["hierarquia_normativa"] for c in chunks] == ["Ementa", "Preâmbulo", "Art. 1º"]
    assert chunks[0]["texto_chunk"] == "Resolução CVM nº 1/2024 | Ementa\nDispõe sobre X."
    assert [c["ordem"] for c in chunks] == [1, 2, 3]


def test_cada_artigo_e_um_chunk():
    chunks = fatiar_documento(documento("Art. 1º Um.", "Art. 2º Dois.", "Art. 3º Três."))

    assert [c["hierarquia_normativa"] for c in chunks] == ["Art. 1º", "Art. 2º", "Art. 3º"]


def test_artigo_grande_divide_entre_incisos_e_repete_o_caput():
    incisos = [f"{r} – {'texto do inciso ' * 12}{r}." for r in ("I", "II", "III", "IV", "V", "VI")]
    doc = documento("Art. 5º São deveres do administrador:", *incisos)

    chunks = fatiar_documento(doc, tamanho_maximo=500)

    assert len(chunks) > 1
    assert all(c["num_caracteres"] <= 500 for c in chunks)
    for inciso in incisos:  # nenhum inciso é cortado ao meio
        assert sum(inciso in corpo(c) for c in chunks) == 1
    for chunk in chunks[1:]:
        assert corpo(chunk).startswith(f"Art. 5º São deveres do administrador:\n{CONTINUACAO}\n")
    assert all(c["texto_chunk"].startswith("Resolução CVM nº 1/2024 | Art. 5º\n") for c in chunks)


def test_hierarquia_do_pedaco_e_o_caminho_comum():
    doc = documento(
        "Art. 5º Caput.",
        "§ 1º " + "primeiro " * 40,
        "§ 2º Segundo:",
        "I – " + "inciso um " * 30,
        "II – " + "inciso dois " * 30,
    )

    chunks = fatiar_documento(doc, tamanho_maximo=400)

    assert chunks[0]["hierarquia_normativa"] == "Art. 5º"
    assert chunks[-1]["hierarquia_normativa"].startswith("Art. 5º > § 2º")


def test_trecho_gigante_e_quebrado_sem_perder_texto():
    tabela = "\n".join(f"Campo {i} | descrição do campo {i} do formulário" for i in range(300))
    doc = documento("ANEXO A", tabela)

    chunks = fatiar_documento(doc, tamanho_maximo=600)

    assert len(chunks) > 10
    assert all(c["num_caracteres"] <= 600 for c in chunks)
    assert all(c["hierarquia_normativa"] == "ANEXO A" for c in chunks)
    assert palavras(" ".join(corpo(c) for c in chunks)) == palavras("ANEXO A\n" + tabela)


def test_titulo_do_capitulo_nao_vira_chunk():
    chunks = fatiar_documento(
        documento("CAPÍTULO I – DISPOSIÇÕES", "Seção I – Geral", "Art. 1º X.")
    )

    (chunk,) = chunks
    assert "CAPÍTULO I – DISPOSIÇÕES > Seção I – Geral > Art. 1º" in chunk["texto_chunk"]


def test_titulos_iguais_em_anexos_diferentes_nao_se_misturam():
    doc = documento(
        "CAPÍTULO I – DA NORMA",
        "Art. 1º Geral.",
        "ANEXO NORMATIVO I – FUNDOS",
        "CAPÍTULO I – DO ANEXO",
        "Art. 1º Específico.",
    )

    geral, especifico = fatiar_documento(doc)

    assert "CAPÍTULO I – DA NORMA > Art. 1º" in geral["texto_chunk"]
    assert (
        "ANEXO NORMATIVO I – FUNDOS > CAPÍTULO I – DO ANEXO > Art. 1º" in especifico["texto_chunk"]
    )


def test_dispositivo_revogado_e_descartado():
    doc = documento("Art. 1º Vigente.", "I – REVOGADO", "II – mantido.", "Art. 2º REVOGADO.")

    chunks = fatiar_documento(doc)

    assert len(chunks) == 1
    assert "REVOGADO" not in chunks[0]["texto_chunk"]
    assert "II – mantido." in chunks[0]["texto_chunk"]


def test_paragrafo_de_artigo_revogado_nao_cai_no_artigo_anterior():
    doc = documento("Art. 1º Vigente.", "Art. 2º REVOGADO.", "Parágrafo único. Sobrou.")

    chunks = fatiar_documento(doc)

    assert "Sobrou" not in chunks[0]["texto_chunk"]
    assert chunks[1]["hierarquia_normativa"] == "Art. 2º > Parágrafo único"


def test_notas_aparecem_uma_vez():
    doc = documento("Art. 1º Caput.", "I – " + "item " * 80, "II – " + "item " * 80)
    doc["trechos"][0]["notas"] = ["Caput com redação dada pela Resolução CVM nº 9."]

    chunks = fatiar_documento(doc, tamanho_maximo=450)

    assert len(chunks) > 1
    assert [n for c in chunks for n in c["notas"]] == [
        "Caput com redação dada pela Resolução CVM nº 9."
    ]


def test_tamanho_maximo_muito_pequeno_e_recusado():
    with pytest.raises(ValueError):
        fatiar_documento(documento("Art. 1º X."), tamanho_maximo=100)


# ---------- nome da norma e saída ----------


def test_nome_da_norma():
    doc = documento(titulo="RESOLUÇÃO CVM Nº 160, DE 13 DE JULHO DE 2022")
    metadados = {"tipo_norma": "Resolução", "numero": "44", "ano": "2021"}

    assert nome_da_norma(doc, metadados) == "Resolução CVM nº 44/2021"
    assert nome_da_norma(doc) == "Resolução CVM nº 160/2022"
    assert nome_da_norma(documento(titulo=None)) == "norma"


def test_montar_saida_tem_campos_das_tabelas():
    metadados = {
        "tipo_norma": "Resolução",
        "numero": "44",
        "ano": "2021",
        "assuntos": "Companhias Abertas",
        "status_vigencia": "VIGENTE",
    }

    saida = montar_saida(documento("Art. 1º X."), metadados)

    assert saida["documento"]["orgao"] == "CVM"
    assert saida["documento"]["numero_norma"] == "44"
    assert saida["documento"]["hash_sha256"] == "a" * 64
    assert saida["documento"]["caminho_arquivo"] == "data_lake/raw/norma.docx"
    assert saida["documento"]["assuntos"] == ["Companhias Abertas"]
    assert saida["total_chunks"] == len(saida["chunks"]) == 1


def test_processar_arquivo_grava_json_com_metadados_do_lote(tmp_path):
    entrada = tmp_path / "norma.json"
    entrada.write_text(json.dumps(documento("Art. 1º X.")), encoding="utf-8")
    csv = tmp_path / "manifesto.csv"
    csv.write_text(
        "assuntos,tipo_norma,numero,ano,status_vigencia,caminho_local\n"
        "Suitability,Resolução,30,2021,VIGENTE,data_lake/raw/norma.docx\n",
        encoding="utf-8",
    )

    destino, saida = processar_arquivo(entrada, tmp_path / "chunks", caminho_lote_csv=csv)

    assert destino == tmp_path / "chunks" / "norma.json"
    assert json.loads(destino.read_text(encoding="utf-8")) == saida
    assert saida["documento"]["norma"] == "Resolução CVM nº 30/2021"


# ---------- normas reais do data lake ----------


@pytest.mark.parametrize("docx", DOCX_REAIS, ids=lambda p: p.stem)
def test_normas_reais_cobertura_e_limite(docx):
    doc = processar_docx(docx)

    chunks = fatiar_documento(doc)

    assert all(c["num_caracteres"] <= 1500 for c in chunks)
    vigentes = {t["ordem"] for t in doc["trechos"] if not t["revogado"]}
    cobertos = {ordem for c in chunks for ordem in c["trechos"]}
    titulos_soltos = {
        t["ordem"]
        for t in doc["trechos"]
        if t["tipo"] in ("anexo", "capitulo", "secao", "subsecao") and "\n" not in t["texto"]
    }
    assert vigentes - titulos_soltos <= cobertos
    for chunk in chunks:
        if "Art." in chunk["texto_chunk"].split("\n", 2)[1][:6]:
            assert "Art." in chunk["hierarquia_normativa"]
