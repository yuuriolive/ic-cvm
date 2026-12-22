"""
Sincronizador incremental de Resoluções da CVM (`conteudo.cvm.gov.br`).

Fluxo:
1. Consulta a página índice de resoluções da CVM (`https://conteudo.cvm.gov.br/legislacao/resolucoes.html`).
2. Compara com o acervo local (`docs/resolucoes/**/*.md` e `data_lake/processed/_indice_assuntos.json`)
   separando o que já temos do que é novo.
3. Baixa apenas as novas resoluções, salva em `docs/resolucoes/<Tag>/resolNNN.md`,
   reaproveita `src/organizar_resolucoes.py` para limpar em `data_lake/processed/`
   e refaz o chunking (`src/chunker.py`) apenas para os novos documentos.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import organizar_resolucoes
from src.chunker import fatiar_texto_normativo
from src.organizar_resolucoes import ACERVO, SAIDA

CVM_RESOLUCOES_INDEX_URL = "https://conteudo.cvm.gov.br/legislacao/resolucoes.html"
CVM_BASE_URL = "https://conteudo.cvm.gov.br"
CHUNKS_NOVOS_DIR = ROOT / "data_lake" / "processed" / "chunks_novos"
RE_RESOL_SLUG = re.compile(r"(resol\d+)", re.IGNORECASE)


@dataclass(slots=True)
class ResolucaoRemota:
    """Metadados mínimos de uma resolução encontrada no índice da CVM."""

    slug: str
    url: str
    titulo: str
    tag: str = "Novas_Resolucoes"


class _LinksResolucaoParser(HTMLParser):
    """Extrai links para páginas `resolNNN.html` no índice da CVM."""

    def __init__(self) -> None:
        super().__init__()
        self._href: str | None = None
        self._text_parts: list[str] = []
        self.itens: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            attr_map = dict(attrs)
            href = (attr_map.get("href") or "").strip()
            if "resol" in href.lower() and href.lower().endswith((".html", ".htm")):
                self._href = href
                self._text_parts = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            texto = " ".join("".join(self._text_parts).split())
            self.itens.append((self._href, texto))
            self._href = None
            self._text_parts = []


class _TextoHTMLParser(HTMLParser):
    """Extrai texto legível de uma página HTML da CVM ignorando script/style."""

    def __init__(self) -> None:
        super().__init__()
        self._ignorar = 0
        self._partes: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"}:
            self._ignorar += 1
        elif t in {"p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr"}:
            self._partes.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"} and self._ignorar > 0:
            self._ignorar -= 1

    def handle_data(self, data: str) -> None:
        if self._ignorar == 0:
            txt = " ".join(data.split())
            if txt:
                self._partes.append(txt + " ")

    def texto_limpo(self) -> str:
        bruto = "".join(self._partes)
        linhas = [ln.strip() for ln in bruto.splitlines() if ln.strip()]
        return "\n".join(linhas)


def _baixar_html(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "SLM-CVM-Sync/1.0 (+https://conteudo.cvm.gov.br)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def extrair_resolucoes_do_indice(html: str, base_url: str = CVM_BASE_URL) -> list[ResolucaoRemota]:
    """Lê o HTML do índice de resoluções e retorna lista deduplicada por `slug`."""
    parser = _LinksResolucaoParser()
    parser.feed(html)

    vistos: set[str] = set()
    encontradas: list[ResolucaoRemota] = []
    for href, texto in parser.itens:
        m = RE_RESOL_SLUG.search(href)
        if not m:
            continue
        slug = m.group(1).lower()
        if slug in vistos:
            continue
        vistos.add(slug)

        if href.startswith(("http://", "https://")):
            url = href
        elif href.startswith("/"):
            url = f"{base_url.rstrip('/')}{href}"
        else:
            url = f"{base_url.rstrip('/')}/legislacao/resolucoes/{href.lstrip('./')}"

        num_match = re.search(r"(\d+)", slug)
        titulo = texto or (f"Resolução CVM {int(num_match.group(1))}" if num_match else slug)
        encontradas.append(ResolucaoRemota(slug=slug, url=url, titulo=titulo))

    return encontradas


def listar_slugs_locais(
    acervo_dir: Path = ACERVO,
    indice_path: Path = SAIDA / "_indice_assuntos.json",
) -> set[str]:
    """Retorna todos os slugs (`resolNNN`) já presentes no acervo bruto ou processado."""
    slugs: set[str] = set()
    if acervo_dir.exists():
        for arq in acervo_dir.rglob("*.md"):
            m = RE_RESOL_SLUG.search(arq.stem)
            if m:
                slugs.add(m.group(1).lower())
    if indice_path.exists():
        try:
            itens = json.loads(indice_path.read_text(encoding="utf-8"))
            for item in itens:
                m = RE_RESOL_SLUG.search(str(item.get("arquivo_limpo") or item.get("arquivo") or ""))
                if m:
                    slugs.add(m.group(1).lower())
        except (OSError, json.JSONDecodeError):
            pass
    return slugs


def filtrar_novas_resolucoes(
    remotas: list[ResolucaoRemota],
    locais: set[str],
) -> tuple[list[ResolucaoRemota], list[ResolucaoRemota]]:
    """Separa `(novas, ja_existentes)` comparando o slug normalizado."""
    novas: list[ResolucaoRemota] = []
    existentes: list[ResolucaoRemota] = []
    for item in remotas:
        if item.slug.lower() in locais:
            existentes.append(item)
        else:
            novas.append(item)
    return novas, existentes


def _extrair_texto_norma_html(html: str) -> str:
    parser = _TextoHTMLParser()
    parser.feed(html)
    return parser.texto_limpo()


def _formatar_markdown_bruto(item: ResolucaoRemota, texto_normativo: str) -> str:
    hoje = datetime.now(UTC).strftime("%d/%m/%Y")
    return (
        f"# {item.titulo}\n\n"
        f"> **Fonte:** {item.url}  \n"
        f"> **Espelhado em:** {hoje}  \n"
        "> **Status no site:** sincronizado incrementalmente\n\n"
        "## Metadados\n\n"
        f"- **Data (sistema do site):** {hoje}\n"
        f"- **Epígrafe / Ementa:** {item.titulo}\n"
        f"- **Tag(s):** {item.tag}\n\n"
        f"## Texto completo — {item.titulo}\n\n"
        f"{texto_normativo.strip()}\n"
    )


def _atualizar_indice_processado(novos_itens: list[dict], indice_path: Path) -> None:
    atuais: list[dict] = []
    if indice_path.exists():
        try:
            atuais = json.loads(indice_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            atuais = []
    existentes_arq = {str(x.get("arquivo_limpo") or x.get("arquivo") or "") for x in atuais}
    for item in novos_itens:
        chave = str(item.get("arquivo_limpo") or item.get("arquivo") or "")
        if chave not in existentes_arq:
            atuais.append(item)
    indice_path.parent.mkdir(parents=True, exist_ok=True)
    indice_path.write_text(json.dumps(atuais, ensure_ascii=False, indent=2), encoding="utf-8")


def sincronizar_resolucoes(
    *,
    dry_run: bool = False,
    limite: int | None = None,
    index_url: str = CVM_RESOLUCOES_INDEX_URL,
    html_indice: str | None = None,
    acervo_dir: Path = ACERVO,
    saida_dir: Path = SAIDA,
    chunks_dir: Path = CHUNKS_NOVOS_DIR,
    fetcher=None,
) -> dict:
    """
    Executa a sincronização incremental completa das resoluções da CVM.

    Quando `dry_run=True`, apenas lista o que existe localmente vs. o que falta no site.
    """
    obter_html = fetcher or _baixar_html
    indice_html = html_indice if html_indice is not None else obter_html(index_url)
    remotas = extrair_resolucoes_do_indice(indice_html)
    locais = listar_slugs_locais(acervo_dir=acervo_dir, indice_path=saida_dir / "_indice_assuntos.json")
    novas, existentes = filtrar_novas_resolucoes(remotas, locais)

    if limite is not None and limite >= 0:
        novas = novas[:limite]

    relatorio = {
        "total_remotas": len(remotas),
        "total_locais": len(locais),
        "ja_existentes": len(existentes),
        "novas_encontradas": len(novas),
        "novas_processadas": [],
        "dry_run": dry_run,
    }
    if dry_run or not novas:
        return relatorio

    novos_metadados_indice: list[dict] = []
    chunks_dir.mkdir(parents=True, exist_ok=True)
    saida_anterior = organizar_resolucoes.SAIDA
    organizar_resolucoes.SAIDA = saida_dir

    try:
        for item in novas:
            norma_html = obter_html(item.url)
            texto_norma = _extrair_texto_norma_html(norma_html)

            destino_bruto = acervo_dir / item.tag / f"{item.slug}.md"
            destino_bruto.parent.mkdir(parents=True, exist_ok=True)
            destino_bruto.write_text(_formatar_markdown_bruto(item, texto_norma), encoding="utf-8")

            meta = organizar_resolucoes.limpar_arquivo(destino_bruto)
            if meta is None:
                continue

            chunks = fatiar_texto_normativo(
                texto_norma,
                max_chars=1200,
            )
            chunks_arquivo = chunks_dir / f"{item.slug}_chunks.json"
            chunks_arquivo.write_text(
                json.dumps(chunks, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            novos_metadados_indice.append(meta)
            relatorio["novas_processadas"].append({
                "slug": item.slug,
                "url": item.url,
                "norma": meta["norma"],
                "chunks_gerados": len(chunks),
                "arquivo_limpo": meta["arquivo_limpo"],
                "arquivo_chunks": str(chunks_arquivo),
            })
    finally:
        organizar_resolucoes.SAIDA = saida_anterior

    if novos_metadados_indice:
        _atualizar_indice_processado(novos_metadados_indice, saida_dir / "_indice_assuntos.json")

    return relatorio


def main() -> int:
    ap = argparse.ArgumentParser(description="Sincroniza novas resoluções do site da CVM e gera chunks.")
    ap.add_argument("--dry-run", action="store_true", help="Apenas compara site x acervo local sem baixar nada.")
    ap.add_argument("--limite", type=int, default=None, help="Limita quantas novas resoluções processar.")
    ap.add_argument("--index-url", default=CVM_RESOLUCOES_INDEX_URL, help="URL do índice de resoluções da CVM.")
    args = ap.parse_args()

    res = sincronizar_resolucoes(
        dry_run=args.dry_run,
        limite=args.limite,
        index_url=args.index_url,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
