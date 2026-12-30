"""
UC02 Sem08 — Gerador do Gold Dataset estratificado (até 50 docs por espécie da CVM)
em JSON (`tests/s08_gold_dataset.json`) e planilha Excel (`tests/s08_gold_dataset.xlsx`)
para validação automática (S07+S06+S05) e validação manual livre pelo pesquisador.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DOCS_DIR = ROOT / "docs"
GOLD_JSON_PADRAO = ROOT / "tests" / "s08_gold_dataset.json"
GOLD_XLSX_PADRAO = ROOT / "tests" / "s08_gold_dataset.xlsx"

# Normas usadas nos exemplos few-shot da S06 (devem ficar fora do conjunto de avaliação da S08)
EXCLUIR_STEMS = {"resol021"}
IGNORAR_ARQUIVOS = {"README.md", "RELATORIO.md", "_indice.md", "INDE.md"}

ESPECIE_PARA_NORM_TYPE = {
    "resolucoes": "Resolução",
    "instrucoes": "Instrução",
    "deliberacoes": "Deliberação",
    "oficios-circulares": "Ofício Circular",
    "pareceres-orientacao": "Parecer de Orientação",
    "notas-explicativas": "Nota Explicativa",
    "portarias": "Portaria",
    "audiencias-publicas": "Audiência Pública",
    "gov-br": "Página Informativa",
}

MESES_EN = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}

RE_FONTE = re.compile(r"\*\*Fonte:\*\*\s*(https?://\S+)")
RE_DATA_SITE = re.compile(r"\*\*Data\s*\([^)]+\):\*\*\s*(.+)")
RE_EMENTA = re.compile(r"\*\*Ep[íi]grafe\s*/\s*Ementa:\*\*\s*(.+)")
RE_TITULO = re.compile(r"^#\s*(.+)$", re.MULTILINE)
RE_ID_TITULO = re.compile(
    r"(?:n[º°o.]*\s*|CVM(?:/[A-Z]+)?\s+)(\d+(?:/\d{2,4})?)",
    re.IGNORECASE,
)


def _parse_data_iso(raw: str) -> str | None:
    """Converte data padrão do espelho (`Thu Aug 06 10:00:00 BRT 2020`) para `YYYY-MM-DD`."""
    m = re.search(
        r"\b([A-Z][a-z]{2})\s+(\d{1,2})\s+\d{2}:\d{2}:\d{2}\s+\S+\s+(\d{4})\b",
        raw.strip(),
    )
    if m:
        mes = MESES_EN.get(m.group(1))
        if mes:
            return f"{int(m.group(3)):04d}-{mes:02d}-{int(m.group(2)):02d}"
    m_iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", raw)
    if m_iso:
        return m_iso.group(1)
    return None


def _extrair_corpo_limpo(texto: str) -> str:
    """Extrai trecho inicial limpo do corpo normativo após `## Texto completo` ou `## Conteúdo principal`."""
    m = re.search(r"##\s*(?:Texto completo[^\n]*|Conte[úu]do principal)\n", texto)
    corpo = texto[m.end() :] if m else texto
    corpo = re.sub(r"<sub>.*?</sub>", "", corpo, flags=re.IGNORECASE)
    linhas = [ln.strip() for ln in corpo.splitlines() if ln.strip() and not ln.strip().startswith("---")]
    return "\n".join(linhas[:25])


def _amostrar_uniforme(arquivos: list[Path], limite: int) -> list[Path]:
    """Seleciona até `limite` arquivos distribuídos uniformemente pela lista ordenada."""
    if len(arquivos) <= limite:
        return arquivos
    passo = len(arquivos) / limite
    return [arquivos[int(i * passo)] for i in range(limite)]


def _extrair_registro_gold(arq: Path, especie: str, docs_dir: Path) -> dict | None:
    raw_bytes = arq.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    texto = raw_bytes.decode("utf-8", errors="replace")

    fonte_m = RE_FONTE.search(texto)
    if not fonte_m:
        return None
    source_url = fonte_m.group(1).strip()

    titulo_m = RE_TITULO.search(texto)
    title = titulo_m.group(1).strip() if titulo_m else arq.stem
    title_limpo = re.sub(r"\s*\(Revogada\)\s*$", "", title, flags=re.IGNORECASE).strip()

    data_m = RE_DATA_SITE.search(texto)
    publication_date = _parse_data_iso(data_m.group(1)) if data_m else None

    ementa_m = RE_EMENTA.search(texto)
    subject = ementa_m.group(1).strip() if ementa_m else None

    norm_type = ESPECIE_PARA_NORM_TYPE.get(especie, "Norma")
    id_m = RE_ID_TITULO.search(title_limpo)
    identifier = id_m.group(1) if id_m else None

    corpo = _extrair_corpo_limpo(texto)
    cabecalho_trecho = [title_limpo]
    if publication_date:
        cabecalho_trecho.append(f"Data de publicação: {publication_date}")
    if subject:
        cabecalho_trecho.append(f"Ementa: {subject}")
    if corpo:
        cabecalho_trecho.append(corpo)
    trecho_texto = "\n".join(cabecalho_trecho)[:1800]

    rel_path = arq.relative_to(docs_dir).as_posix()
    return {
        "id": f"{especie}__{arq.stem}",
        "especie": especie,
        "arquivo_local": f"docs/{rel_path}",
        "source_url": source_url,
        "sha256": sha256,
        "esperado": {
            "agency": "CVM",
            "source_url": source_url,
            "norm_type": norm_type,
            "identifier": identifier,
            "publication_date": publication_date,
            "title": title_limpo,
            "subject": subject,
        },
        "trecho_texto": trecho_texto,
    }


def gerar_gold_dataset(
    *,
    por_especie: int = 50,
    docs_dir: Path = DOCS_DIR,
    json_out: Path = GOLD_JSON_PADRAO,
    xlsx_out: Path = GOLD_XLSX_PADRAO,
) -> dict:
    """Gera o Gold Dataset JSON e a planilha Excel para validação automática e manual."""
    documentos: list[dict] = []
    contagem_especies: dict[str, int] = {}

    for pasta in sorted(docs_dir.iterdir()):
        if not pasta.is_dir():
            continue
        especie = pasta.name
        candidatos = sorted(
            p for p in pasta.rglob("*.md")
            if "anexos" not in p.parts
            and p.name not in IGNORAR_ARQUIVOS
            and p.stem.lower() not in EXCLUIR_STEMS
            and not any(s in p.stem.lower() for s in EXCLUIR_STEMS)
        )
        escolhidos = _amostrar_uniforme(candidatos, por_especie)
        adicionados = 0
        for arq in escolhidos:
            reg = _extrair_registro_gold(arq, especie, docs_dir)
            if reg is not None:
                documentos.append(reg)
                adicionados += 1
        contagem_especies[especie] = adicionados

    dataset = {
        "dataset_version": "s08-v1",
        "schema_version": "CVMMetadata-v1",
        "por_especie_alvo": por_especie,
        "total_documentos": len(documentos),
        "gerado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "contagem_por_especie": contagem_especies,
        "documentos": documentos,
    }

    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")

    _exportar_planilha_excel(dataset, xlsx_out)
    return dataset


def _carregar_resultados_s08() -> tuple[dict[str, dict], dict | None]:
    res_path = ROOT / "tests" / "s08_avaliacao_resultados.json"
    if not res_path.exists():
        return {}, None
    try:
        dados = json.loads(res_path.read_text(encoding="utf-8"))
        por_id = {r["id"]: r for r in dados.get("registros", [])}
        return por_id, dados
    except (OSError, json.JSONDecodeError):
        return {}, None


def _carregar_prompt_s06() -> str:
    p = ROOT / "prompts" / "cvm" / "s06_fewshot.txt"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _gerar_pergunta_sugerida(doc: dict) -> str:
    """Gera uma pergunta em linguagem natural baseada no documento para validação no cvm-chat."""
    esp = doc["esperado"]
    norm_type = esp.get("norm_type") or "Norma"
    ident = esp.get("identifier")
    title = esp.get("title") or norm_type
    subj = (esp.get("subject") or "").strip().rstrip(".")
    nome = f"{norm_type} CVM nº {ident}" if ident else title

    if subj:
        trecho_assunto = subj[:110].rstrip(" ,;.")
        return f"O que dispõe a {nome} (sobre {trecho_assunto}) e qual sua data de publicação?"
    return f"Qual é o assunto principal e a data de publicação de {nome}?"


def _gerar_resposta_esperada(doc: dict) -> str:
    """Monta gabarito determinístico em texto a partir dos metadados oficiais do documento (sem SLM)."""
    esp = doc["esperado"]
    norm_type = esp.get("norm_type") or "Norma"
    ident = esp.get("identifier")
    title = esp.get("title") or norm_type
    data_pub = esp.get("publication_date")
    subj = (esp.get("subject") or "").strip().rstrip(".")
    nome = f"{norm_type} CVM nº {ident}" if ident else title

    data_txt = f"publicada em {data_pub}" if data_pub else "sem data explícita no cabeçalho"
    if subj:
        return f"De acordo com {nome} ({data_txt}), o documento dispõe sobre: {subj}."
    linhas_trecho = [
        ln.strip() for ln in doc.get("trecho_texto", "").splitlines()
        if ln.strip() and not ln.strip().startswith(("Data de publicação:", title))
    ]
    resumo_trecho = (linhas_trecho[0][:180].rstrip(" ,;.") if linhas_trecho else title)
    return f"De acordo com {nome} ({data_txt}), o documento trata de: {resumo_trecho}."


def _exportar_planilha_excel(dataset: dict, xlsx_out: Path) -> None:
    wb = openpyxl.Workbook()
    resultados_por_id, resumo_eval = _carregar_resultados_s08()
    template_prompt = _carregar_prompt_s06()

    borda_fina = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )
    fill_hdr = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    fill_zebra = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    fill_ok = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    fill_fail = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    fill_manual = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
    font_hdr = Font(color="FFFFFF", bold=True, size=11)
    font_bold = Font(bold=True, size=11)
    alin_padrao = Alignment(horizontal="left", vertical="top", wrap_text=True)
    alin_centro = Alignment(horizontal="center", vertical="top", wrap_text=True)

    # ------------------------------------------------------------------
    # ABA 1: Resumo e Métricas
    # ------------------------------------------------------------------
    ws_resumo = wb.active
    ws_resumo.title = "Resumo e Métricas"
    ws_resumo.append(["Espécie Normativa", "Docs Selecionados", "Alvo (S08)"])
    for col_idx in range(1, 4):
        c = ws_resumo.cell(row=1, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr
        c.border = borda_fina
        c.alignment = alin_centro
    ws_resumo.row_dimensions[1].height = 24

    for esp_nome, qtd in dataset["contagem_por_especie"].items():
        ws_resumo.append([esp_nome, qtd, dataset["por_especie_alvo"]])
    ws_resumo.append(["TOTAL DE DOCUMENTOS", dataset["total_documentos"], ""])

    ultima_linha_res = ws_resumo.max_row
    for r in range(2, ultima_linha_res + 1):
        for col_idx in range(1, 4):
            c = ws_resumo.cell(row=r, column=col_idx)
            c.border = borda_fina
            c.alignment = alin_centro if col_idx > 1 else alin_padrao
            if r == ultima_linha_res:
                c.font = font_bold
                c.fill = fill_zebra

    if resumo_eval:
        m = resumo_eval["metricas"]
        ws_resumo.append([])
        ws_resumo.append(["Avaliação Automática Executada (S08)", "", ""])
        ws_resumo.cell(row=ws_resumo.max_row, column=1).font = font_bold
        ws_resumo.append(["Modelo avaliado", resumo_eval.get("model_id", ""), ""])
        ws_resumo.append(["Amostra avaliada", m["total_documentos"], ""])
        ws_resumo.append(["JSONs válidos (CVMMetadata)", f"{m['json_validos']}/{m['total_documentos']} ({m['taxa_json_valido']*100:.1f}%)", ""])
        ws_resumo.append(["Precision / Recall / F1 (micro)", f"{m['micro']['precision']:.4f} / {m['micro']['recall']:.4f} / {m['micro']['f1']:.4f}", ""])

    ws_resumo.column_dimensions["A"].width = 34
    ws_resumo.column_dimensions["B"].width = 24
    ws_resumo.column_dimensions["C"].width = 16

    # ------------------------------------------------------------------
    # ABA 2: Prompt Usado (S06)
    # ------------------------------------------------------------------
    ws_prompt = wb.create_sheet(title="Prompt Usado (S06)")
    ws_prompt.append(["Campo", "Conteúdo Exato Enviado ao Modelo"])
    for col_idx in (1, 2):
        c = ws_prompt.cell(row=1, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr
        c.border = borda_fina
        c.alignment = alin_centro

    linhas_prompt = [
        ("Modelo Padrão / Avaliado", "qwen2.5:3b (base) e cvm-resolucoes:latest (com format=CVMMetadata.model_json_schema(), temperature=0)"),
        ("Arquivo do Template", "prompts/cvm/s06_fewshot.txt"),
        ("Como a Pergunta é Montada", "O script substitui {{SOURCE_URL}} pela URL oficial da norma e {{TEXT}} pelo trecho_texto de cada linha da aba 'Gold Dataset + Manual'."),
        ("Template Completo (Prompt)", template_prompt),
    ]
    for chave, val in linhas_prompt:
        ws_prompt.append([chave, val])
        row_idx = ws_prompt.max_row
        ws_prompt.cell(row=row_idx, column=1).font = font_bold
        for col_idx in (1, 2):
            c = ws_prompt.cell(row=row_idx, column=col_idx)
            c.border = borda_fina
            c.alignment = alin_padrao
        if chave == "Template Completo (Prompt)":
            ws_prompt.row_dimensions[row_idx].height = 420
        else:
            ws_prompt.row_dimensions[row_idx].height = 36

    ws_prompt.column_dimensions["A"].width = 28
    ws_prompt.column_dimensions["B"].width = 110

    # ------------------------------------------------------------------
    # ABA 3: Gold Dataset + Validação Manual
    # ------------------------------------------------------------------
    ws_docs = wb.create_sheet(title="Gold Dataset + Manual")
    headers = [
        "ID",
        "Espécie",
        "Arquivo Local",
        "URL Oficial",
        "SHA-256",
        "Tipo Esperado",
        "Identificador Esperado",
        "Data Esperada",
        "Título Esperado",
        "Assunto Esperado",
        "Trecho Enviado ao Modelo ({{TEXT}})",
        "Status Automático",
        "JSON Esperado (Completo)",
        "Resposta JSON do Modelo (S08)",
        "Pergunta Sugerida (Baseada no Doc)",
        "Sua Pergunta Manual (Livre)",
        "Sua Resposta Esperada",
        "Sua Avaliação (OK / Parcial / Erro)",
    ]
    ws_docs.append(headers)

    for col_idx in range(1, len(headers) + 1):
        c = ws_docs.cell(row=1, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr
        c.border = borda_fina
        c.alignment = alin_centro
    ws_docs.row_dimensions[1].height = 28

    for idx, doc in enumerate(dataset["documentos"], start=2):
        esp = doc["esperado"]
        reg_eval = resultados_por_id.get(doc["id"])
        status_auto = reg_eval["status"] if reg_eval else "não executado (amostra)"
        resp_auto = (
            json.dumps(reg_eval["json_validado"], ensure_ascii=False, indent=2)
            if reg_eval and reg_eval.get("json_validado")
            else (reg_eval.get("erro") or "" if reg_eval else "")
        )

        esp_json = json.dumps(esp, ensure_ascii=False, indent=2)
        pergunta_sugerida = _gerar_pergunta_sugerida(doc)
        resposta_esperada_txt = _gerar_resposta_esperada(doc)
        ws_docs.append([
            doc["id"],
            doc["especie"],
            doc["arquivo_local"],
            doc["source_url"],
            doc["sha256"][:16] + "...",
            esp["norm_type"],
            esp["identifier"] or "",
            esp["publication_date"] or "",
            esp["title"] or "",
            esp["subject"] or "",
            doc["trecho_texto"],
            status_auto,
            esp_json,
            resp_auto,
            pergunta_sugerida,
            "",
            resposta_esperada_txt,
            "",
        ])

        eh_par = idx % 2 == 0
        for col_idx in range(1, len(headers) + 1):
            c = ws_docs.cell(row=idx, column=col_idx)
            c.border = borda_fina
            c.alignment = alin_centro if col_idx in (2, 6, 7, 8, 12) else alin_padrao
            if col_idx == 12:
                if status_auto == "completed":
                    c.fill = fill_ok
                elif status_auto == "failed":
                    c.fill = fill_fail
            elif col_idx >= 16:
                c.fill = fill_manual
            elif eh_par:
                c.fill = fill_zebra
        ws_docs.row_dimensions[idx].height = 95

    ws_docs.freeze_panes = "C2"
    ws_docs.auto_filter.ref = f"A1:R{len(dataset['documentos']) + 1}"
    larguras = {
        "A": 26, "B": 20, "C": 36, "D": 44, "E": 18,
        "F": 18, "G": 16, "H": 14, "I": 34, "J": 42,
        "K": 58, "L": 20, "M": 46, "N": 46, "O": 44, "P": 34, "Q": 34, "R": 24,
    }
    for col, w in larguras.items():
        ws_docs.column_dimensions[col].width = w

    xlsx_out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(xlsx_out)


def main() -> int:
    ap = argparse.ArgumentParser(description="Gera Gold Dataset S08 (até 50 docs por espécie) em JSON e XLSX.")
    ap.add_argument("--por-especie", type=int, default=50, help="Máximo de documentos por espécie (padrão: 50).")
    args = ap.parse_args()

    ds = gerar_gold_dataset(por_especie=args.por_especie)
    print(json.dumps({
        "total_documentos": ds["total_documentos"],
        "contagem_por_especie": ds["contagem_por_especie"],
        "json": str(GOLD_JSON_PADRAO),
        "xlsx": str(GOLD_XLSX_PADRAO),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
