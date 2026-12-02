import json
import zipfile
from pathlib import Path

import pytest

from datalake_manager import atualizar_manifesto, motivo_quarentena
from gerar_hash import calcular_hash

CABECALHO_CSV = (
    "assuntos,tipo_norma,numero,ano,ementa_curta,url_pagina,url_pdf,"
    "status_vigencia,baixado,caminho_local\n"
)


def criar_pdf(caminho: Path, conteudo: bytes = b"") -> Path:
    caminho.write_bytes(b"%PDF-1.7\n" + conteudo + b"x" * 200)
    return caminho


def criar_docx(caminho: Path) -> Path:
    with zipfile.ZipFile(caminho, "w") as docx:
        docx.writestr("word/document.xml", "<w:document>" + "x" * 200 + "</w:document>")
    return caminho


@pytest.fixture
def lake(tmp_path: Path) -> dict[str, Path]:
    pastas = {
        "pasta_raw": tmp_path / "raw",
        "pasta_quarentena": tmp_path / "quarantine",
        "caminho_manifesto": tmp_path / "manifest.json",
        "caminho_lote_csv": tmp_path / "manifesto.csv",
    }
    pastas["pasta_raw"].mkdir()
    return pastas


def test_arquivo_pequeno_vai_para_quarentena(lake):
    (lake["pasta_raw"] / "vazio.pdf").write_bytes(b"")
    (lake["pasta_raw"] / "pequeno.txt").write_bytes(b"x" * 99)

    manifesto = atualizar_manifesto(**lake)

    assert manifesto == {}
    assert sorted(p.name for p in lake["pasta_quarentena"].iterdir()) == [
        "pequeno.txt",
        "vazio.pdf",
    ]
    assert list(lake["pasta_raw"].iterdir()) == []


def test_arquivo_com_100_bytes_e_valido(lake):
    (lake["pasta_raw"] / "limite.txt").write_bytes(b"x" * 100)

    manifesto = atualizar_manifesto(**lake)

    assert len(manifesto) == 1


def test_pdf_e_docx_corrompidos_vao_para_quarentena(lake):
    (lake["pasta_raw"] / "falso.pdf").write_bytes(b"<html>erro 404</html>" + b" " * 200)
    (lake["pasta_raw"] / "falso.docx").write_bytes(b"nao sou zip" * 20)
    with zipfile.ZipFile(lake["pasta_raw"] / "sem_corpo.docx", "w") as docx:
        docx.writestr("outro.xml", "x" * 200)

    manifesto = atualizar_manifesto(**lake)

    assert manifesto == {}
    assert len(list(lake["pasta_quarentena"].iterdir())) == 3


def test_motivo_quarentena_aceita_pdf_e_docx_validos(tmp_path):
    assert motivo_quarentena(criar_pdf(tmp_path / "ok.pdf")) is None
    assert motivo_quarentena(criar_docx(tmp_path / "ok.docx")) is None


def test_quarentena_nao_sobrescreve_arquivo_de_mesmo_nome(lake):
    lake["pasta_quarentena"].mkdir()
    (lake["pasta_quarentena"] / "ruim.pdf").write_bytes(b"antigo")
    (lake["pasta_raw"] / "ruim.pdf").write_bytes(b"novo")

    atualizar_manifesto(**lake)

    assert len(list(lake["pasta_quarentena"].iterdir())) == 2
    assert (lake["pasta_quarentena"] / "ruim.pdf").read_bytes() == b"antigo"


def test_arquivo_valido_e_registrado_com_hash_como_chave(lake):
    pdf = criar_pdf(lake["pasta_raw"] / "resol044consolid.pdf")

    manifesto = atualizar_manifesto(**lake)

    entrada = manifesto[calcular_hash(pdf)]
    assert entrada["nome_arquivo"] == "resol044consolid.pdf"
    assert entrada["orgao"] == "CVM"
    assert entrada["formato"] == "pdf"
    assert entrada["tamanho_bytes"] == pdf.stat().st_size
    assert entrada["status_vigencia"] == "VIGENTE"
    assert json.loads(lake["caminho_manifesto"].read_text(encoding="utf-8")) == manifesto


def test_metadados_vem_do_manifesto_csv(lake):
    criar_pdf(lake["pasta_raw"] / "resol232consolid.pdf")
    lake["caminho_lote_csv"].write_text(
        CABECALHO_CSV + "Companhias Abertas|Ofertas Públicas,Resolução,232,2025,Regime FÁCIL,"
        "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol232.html,x.pdf,VIGENTE,s,"
        "data_lake/raw/resol232consolid.pdf\n",
        encoding="utf-8",
    )

    (entrada,) = atualizar_manifesto(**lake).values()

    assert entrada["tipo_norma"] == "Resolução"
    assert entrada["numero"] == "232"
    assert entrada["ano"] == "2025"
    assert entrada["assuntos"] == ["Companhias Abertas", "Ofertas Públicas"]
    assert entrada["url_origem"].endswith("resol232.html")


def test_arquivo_fora_do_lote_fica_sem_metadados_de_norma(lake):
    criar_pdf(lake["pasta_raw"] / "avulso.pdf")

    (entrada,) = atualizar_manifesto(**lake).values()

    assert entrada["numero"] is None
    assert entrada["assuntos"] == []


def test_rodar_duas_vezes_e_idempotente(lake):
    criar_pdf(lake["pasta_raw"] / "a.pdf")
    criar_docx(lake["pasta_raw"] / "a.docx")

    primeiro = atualizar_manifesto(**lake)
    texto_primeiro = lake["caminho_manifesto"].read_text(encoding="utf-8")
    segundo = atualizar_manifesto(**lake)

    assert primeiro == segundo
    assert len(segundo) == 2
    assert lake["caminho_manifesto"].read_text(encoding="utf-8") == texto_primeiro


def test_arquivo_novo_e_acrescentado_sem_perder_os_antigos(lake):
    criar_pdf(lake["pasta_raw"] / "a.pdf", b"a")
    atualizar_manifesto(**lake)
    criar_pdf(lake["pasta_raw"] / "b.pdf", b"b")

    manifesto = atualizar_manifesto(**lake)

    assert sorted(e["nome_arquivo"] for e in manifesto.values()) == ["a.pdf", "b.pdf"]


def test_copias_identicas_sao_registradas_uma_vez(lake):
    criar_pdf(lake["pasta_raw"] / "a.pdf")
    criar_pdf(lake["pasta_raw"] / "copia.pdf")

    assert len(atualizar_manifesto(**lake)) == 1


def test_ignora_subpastas_e_arquivos_ocultos(lake):
    (lake["pasta_raw"] / "dados_cadastrais").mkdir()
    criar_pdf(lake["pasta_raw"] / "dados_cadastrais" / "cad.pdf")
    (lake["pasta_raw"] / ".gitkeep").write_bytes(b"")

    manifesto = atualizar_manifesto(**lake)

    assert manifesto == {}
    assert (lake["pasta_raw"] / ".gitkeep").exists()
