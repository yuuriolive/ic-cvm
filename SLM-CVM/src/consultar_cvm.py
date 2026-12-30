"""
Consulta CVM com pré-filtro determinístico em Python (sem RAG/pgvector).

Em vez de enviar todas as 250 Resoluções no SYSTEM prompt (onde modelos 7B sofrem
de Lost-in-the-Middle), este script filtra localmente `_indice_assuntos.json` por
número de resolução ou palavras-chave e envia ao Ollama apenas os registros
relevantes (1 a 5 normas), com regras estritas de leitura literal em pt-BR.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
import unicodedata
import urllib.error
import urllib.request

HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
MODELO_PADRAO = "qwen2.5:3b"
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDICE_PATH = os.path.join(RAIZ, "data_lake", "processed", "_indice_assuntos.json")
DATA_LAKE_DIR = os.path.join(RAIZ, "data_lake")

_STOPWORDS = {
    "a", "as", "o", "os", "e", "de", "da", "do", "das", "dos", "em", "na", "no",
    "nas", "nos", "para", "por", "com", "sem", "sobre", "que", "qual", "quais",
    "como", "faz", "fazer", "faca", "regula", "trata", "diz", "resolucao", "resolucoes",
    "norma", "normas", "principal", "principais", "recente", "recentes",
    "ultima", "ultimas", "atual", "atuais", "nova", "novas", "funciona", "funcionar",
    "ajuda", "ajudar", "explica", "explicar", "isso", "aquilo", "algo", "coisa",
    "quem", "onde", "quando", "porque", "escreva", "crie", "gere",
    "cvm", "n", "nr", "numero", "numeros", "uma", "um", "ao", "aos", "se", "ou", "esta",
    "este", "esse", "essa", "me", "fala", "fale", "diga", "sao", "pode", "poderia",
    "passar", "quero", "necessidade", "instrucao", "instrucoes", "deliberacao",
    "deliberacoes", "oficio", "oficios", "parecer", "pareceres", "portaria", "portarias",
    "bom", "boa", "dia", "tarde", "noite", "ola", "tudo", "bem", "obrigado",
    "obrigada", "valeu",
}

_TERMOS_FORA_ESCOPO = {
    "python", "javascript", "java", "sql", "html", "css", "script", "algoritmo",
    "receita", "bolo", "futebol", "copa", "mundial", "culinaria",
    "selic", "copom", "bacen", "susep", "pix", "fgts", "inss", "irpf", "seguro",
    "fgc", "cdb", "lci", "lca",
}

_SINONIMOS_CVM: dict[str, list[str]] = {
    "crowdfunding": ["participativo", "pequeno porte", "oferta"],
    "vaquinha": ["participativo", "pequeno porte", "oferta"],
    "startup": ["participativo", "pequeno porte", "incentivadas"],
    "youtube": ["analista", "consultor"],
    "recomendacao": ["analista", "consultor"],
    "americanas": ["bdr", "exterior", "deposito"],
    "rating": ["classificacao", "risco", "credito"],
    "bolsa": ["mercados", "organizados", "b3"],
    "b3": ["mercados", "organizados"],
    "pld": ["lavagem", "dinheiro", "terrorismo"],
    "esg": ["sustentabilidade", "climatic"],
    "sustentavel": ["sustentabilidade", "climatic"],
    "fii": ["imobiliario", "175"],
    "portabilidade": ["portabilidade", "210"],
    "etf": ["indice", "fundos"],
    "fiagro": ["agronegocio", "fundos"],
    "insider": ["fato relevante", "negociacao"],
    "governanca": ["companhia", "assembleia", "administracao"],
    "patrimonio": ["administracao", "carteiras", "fiduciario"],
    "auditor": ["auditoria", "contabeis", "independente"],
}

RESPOSTA_APENAS_PORTUGUES = (
    "Este assistente atende exclusivamente perguntas em português (pt-BR) sobre normas da CVM. "
    "Por favor, envie sua pergunta em português."
)

_TERMOS_OUTRO_IDIOMA = {
    # Inglês
    "what", "where", "when", "why", "how", "which", "who", "whose", "whom",
    "is", "are", "was", "were", "the", "this", "that", "these", "those",
    "with", "from", "about", "can", "could", "would", "should", "does", "did",
    "have", "has", "please", "explain", "tell", "hello", "thanks", "english",
    "rules", "regulation", "securities", "exchange", "commission",
    # Espanhol
    "hola", "buenos", "gracias", "quiero", "puedes", "dime", "usted", "ustedes",
    "donde", "cuando", "cual", "cuales", "quien", "reglamento", "necesito",
    "espanol", "tiene", "tienen", "estoy",
    # Francês / Alemão
    "bonjour", "merci", "pourquoi", "comment", "avec", "dans",
    "was", "wie", "warum", "bitte", "danke",
}


def _eh_outro_idioma(pergunta: str) -> bool:
    """Detecta perguntas fora do português (escrita não-latina, sinais estrangeiros ou termos típicos)."""
    txt = pergunta.strip()
    if not txt:
        return False
    if any(ord(ch) > 0x024F for ch in txt):
        return True
    if any(ch in txt for ch in ("¿", "¡", "ñ", "Ñ", "ß")):
        return True
    tokens = re.findall(r"[a-z]+", _norm(txt))
    if not tokens:
        return False
    estrangeiros = [t for t in tokens if t in _TERMOS_OUTRO_IDIOMA]
    if len(tokens) == 1:
        return bool(estrangeiros)
    return len(estrangeiros) >= 1


RESPOSTA_NAO_ENTENDI = (
    "Não consegui entender exatamente qual norma ou tema da CVM você deseja consultar. "
    "Por favor, reformule informando o assunto (ex.: fundos de investimento, companhias abertas, "
    "ofertas públicas, BDRs) ou o número da Resolução CVM."
)

RESPOSTA_SEM_CONHECIMENTO = (
    "Não possuo conhecimento sobre esse fator específico nas Resoluções da CVM consultadas "
    "(ou o tema está fora do escopo regulatório da CVM). Se puder detalhar melhor ou citar "
    "o número da norma, posso investigar novamente."
)

SISTEMA_ESTRITO = """\
Você é um assistente normativo especialista EXCLUSIVAMENTE nos atos normativos da CVM (Brasil): Resoluções, Instruções, Deliberações, Ofícios Circulares, Pareceres de Orientação, Notas Explicativas, Portarias e Consultas Públicas.
Responda SEMPRE em português do Brasil (pt-BR).

REGRAS ESTRITAS:
1. Se o CONTEXTO abaixo estiver vazio ou indicar "NENHUMA NORMA ENCONTRADA", responda de forma clara e educada explicando que não conseguiu identificar ou não possui conhecimento sobre esse fator específico na base consultada da CVM, sugerindo que o usuário detalhe o tema ou informe o número do ato normativo.
2. Se o CONTEXTO contiver o ato normativo perguntado, RESPONDA normalmente com base no texto fornecido; se a data de publicação não constar no CONTEXTO, informe o conteúdo do ato e diga explicitamente que a data não consta no texto fornecido (nunca recuse o documento inteiro por falta de data).
3. Responda EXCLUSIVAMENTE com base no texto literal fornecido no CONTEXTO abaixo. Quando o usuário usar termos coloquiais equivalentes (ex.: "vaquinha online" = crowdfunding / investimento participativo; "ações americanas" = BDR), relacione diretamente com a norma equivalente presente no CONTEXTO sem dizer que "não há norma".
4. NUNCA escreva código de programação (Python, SQL, JS, etc.).
5. NUNCA afirme que uma norma altera, revoga ou substitui outra se isso NÃO estiver escrito literalmente no CONTEXTO.
6. Cite sempre o número e a data do ato normativo exatamente como constam no CONTEXTO.
"""


def _norm(texto: str) -> str:
    s = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return s.lower()


def _carregar_indice() -> list[dict]:
    with open(INDICE_PATH, encoding="utf-8") as f:
        return json.load(f)


def _ler_trecho_norma(arquivo_limpo: str, pergunta: str = "", max_chars: int = 2400) -> str:
    caminho = os.path.join(DATA_LAKE_DIR, arquivo_limpo)
    if not os.path.isfile(caminho):
        return ""
    with open(caminho, encoding="utf-8", errors="replace") as f:
        conteudo = f.read()

    marcador = "--- TEXTO NORMATIVO ---"
    corpo = conteudo.split(marcador, 1)[1].strip() if marcador in conteudo else conteudo.strip()

    # Se houver pergunta, prioriza blocos/artigos com maior sobreposição lexical
    tokens = [
        t for t in re.findall(r"[a-z0-9]+", _norm(pergunta))
        if len(t) >= 3 and t not in _STOPWORDS
    ]
    if tokens and len(corpo) > max_chars:
        blocos = re.split(r"(?=\n(?:Art\.|CAP[ÍI]TULO|§))", corpo)
        ranqueados = []
        for idx, bloco in enumerate(blocos):
            b_norm = _norm(bloco)
            score = sum(1 for tok in tokens if tok in b_norm)
            ranqueados.append((score, -idx, bloco.strip()))
        ranqueados.sort(reverse=True)
        selecionados = []
        total = 0
        for score, _, bloco in ranqueados:
            if score == 0 and selecionados:
                break
            if total + len(bloco) > max_chars and selecionados:
                break
            selecionados.append(bloco[:max_chars])
            total += len(bloco)
        if selecionados:
            return "\n\n".join(selecionados)[:max_chars]

    # Caso padrão: pula o cabeçalho inicial repetido e vai direto ao Art. 1º se existir
    m_art1 = re.search(r"\bArt\.\s*1[º°o]?\b", corpo)
    if m_art1 and m_art1.start() > 150:
        corpo = corpo[m_art1.start() :]
    return corpo[:max_chars].strip()


def _eh_pergunta_panoramica(pergunta: str) -> bool:
    if _extrair_numeros_citados(pergunta):
        return False
    q_norm = _norm(pergunta)
    tem_tempo = bool(
        re.search(
            r"\b(recente|recentes|ultima|ultimas|nova|novas|principais|principal|atuais|atual|2026|2025)\b",
            q_norm,
        )
    )
    tem_dominio = bool(
        re.search(r"\b(resolucao|resolucoes|cvm|norma|normas|regulamento)\b", q_norm)
    )
    return tem_tempo and tem_dominio


def _extrair_especie_citada(pergunta: str) -> str | None:
    """Retorna a primeira espécie normativa explicitamente citada na pergunta."""
    txt = _norm(pergunta)
    regras = [
        ("instrucao", ("instrucao", "instrucoes", "icvm")),
        ("resolucao", ("resolucao", "resolucoes", "rcvm")),
        ("deliberacao", ("deliberacao", "deliberacoes")),
        ("oficio", ("oficio", "oficios")),
        ("parecer", ("parecer", "pareceres")),
        ("portaria", ("portaria", "portarias")),
        ("nota", ("nota explicativa", "notas explicativas")),
        ("consulta", ("consulta publica", "consultas publicas", "audiencia publica")),
    ]
    melhor: tuple[int, str] | None = None
    for especie, termos in regras:
        for t in termos:
            m = re.search(rf"\b{t}\b", txt)
            if m and (melhor is None or m.start() < melhor[0]):
                melhor = (m.start(), especie)
    return melhor[1] if melhor else None


def _norm_ident(raw: str) -> str:
    """Normaliza '01/00' -> '1/00' e '001' -> '1' para comparação robusta."""
    if "/" in raw:
        a, b = raw.split("/", 1)
        return f"{int(a)}/{b}"
    return str(int(raw))


def _extrair_numeros_citados(pergunta: str) -> list[str]:
    padrao_especies = (
        r"(?:resolu[çc][ãa]o(?:\s+cvm)?|res\.?(?:\s*cvm)?|"
        r"instru[çc][ãaõo]+(?:es)?(?:\s+cvm)?|"
        r"delibera[çc][ãaõo]+(?:es)?(?:\s+cvm)?|"
        r"of[íi]cio(?:[\s-]+circular)?(?:\s+(?:conjunto\s+)?cvm(?:/[a-z-]+)?)?|"
        r"parecer(?:\s+de\s+orienta[çc][ãa]o)?(?:\s+cvm)?|"
        r"portaria(?:\s+cvm(?:/[a-z-]+)?)?|"
        r"nota\s+explicativa(?:\s+cvm)?|"
        r"(?:consulta|audi[êe]ncia)\s+p[úu]blica(?:\s+[a-z]+)?|"
        r"cvm)\s*(?:n[º°o.]*\s*|n[uú]meros?\s*)?"
        r"|(?:n[º°]\s*|n[uú]meros?\s*)"
    )
    nums = re.findall(
        rf"(?:{padrao_especies})(\d{{1,4}}(?:/\d{{2,4}})?)\b",
        pergunta,
        flags=re.IGNORECASE,
    )
    resultado = [_norm_ident(n) for n in nums]
    if resultado or _extrair_especie_citada(pergunta):
        for n in re.findall(r"(?:^|[,;\s]|e\s+)(\d{1,4}(?:/\d{2,4})?)(?=\b)", pergunta, flags=re.IGNORECASE):
            val = _norm_ident(n)
            if val not in resultado:
                resultado.append(val)
    return resultado


def buscar_normas(pergunta: str, indice: list[dict], top_k: int = 5) -> list[dict]:
    """Filtra normas por número explícito, intenção panorâmica ou palavras-chave."""
    if _eh_outro_idioma(pergunta):
        return []
    # 1. Busca por número explícito (priorizando espécie + número principal da pergunta)
    alvos_lista = _extrair_numeros_citados(pergunta)
    alvos = set(alvos_lista)
    alvo_principal = alvos_lista[0] if alvos_lista else None
    especie_alvo = _extrair_especie_citada(pergunta)
    if alvos:
        tokens_desempate = [
            t for t in re.findall(r"[a-z0-9]+", _norm(pergunta))
            if len(t) >= 4 and t not in _STOPWORDS and not t.isdigit()
        ]
        ranqueados_exatos: list[tuple[int, int, dict]] = []
        for item in indice:
            norma_str = str(item.get("norma", ""))
            if especie_alvo and especie_alvo not in _norm(norma_str):
                continue
            m = re.search(r"(\d+(?:/\d{2,4})?)", norma_str)
            if not m:
                continue
            num_item = _norm_ident(m.group(1))
            if num_item in alvos:
                prioridade = 0 if num_item == alvo_principal else 1
                texto_item = _norm(f"{norma_str} {item.get('assunto', '')}")
                overlap = sum(1 for tok in tokens_desempate if tok in texto_item)
                ranqueados_exatos.append((prioridade, -overlap, item))
        if ranqueados_exatos:
            ranqueados_exatos.sort(key=lambda par: (par[0], par[1]))
            return [item for _, _, item in ranqueados_exatos[:top_k]]
        # Nunca retorna números aproximados errados quando houve pedido explícito por número
        return []

    # 2. Perguntas panorâmicas sobre resoluções recentes/principais da CVM
    if _eh_pergunta_panoramica(pergunta):
        com_num = []
        for item in indice:
            m = re.search(r"(\d+)", str(item.get("norma", "")))
            if m:
                com_num.append((int(m.group(1)), item))
        com_num.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in com_num[:8]]

    # 3. Bloqueio rápido de temas claramente fora do escopo (sem termos regulatórios)
    tokens_brutos = set(re.findall(r"[a-z0-9]+", _norm(pergunta)))
    if (tokens_brutos & _TERMOS_FORA_ESCOPO) and not _extrair_numeros_citados(pergunta):
        return []

    # 4. Busca por palavras-chave (sem stopwords) + expansão por sinônimos e radical
    tokens = [
        t for t in re.findall(r"[a-z0-9]+", _norm(pergunta))
        if len(t) >= 3 and t not in _STOPWORDS and not t.isdigit()
    ]
    if not tokens:
        return []

    termos_expandidos = list(tokens)
    for tok in tokens:
        if tok in _SINONIMOS_CVM:
            termos_expandidos.extend(_SINONIMOS_CVM[tok])
        elif len(tok) >= 6:
            termos_expandidos.append(tok[:5])

    ranqueados: list[tuple[int, dict]] = []
    for item in indice:
        tag_norm = _norm(item.get("tag", ""))
        norma_norm = _norm(item.get("norma", ""))
        texto_busca = _norm(
            f"{item.get('norma', '')} {item.get('tag', '')} {item.get('assunto', '')}"
        )
        palavras_indice = set(re.findall(r"[a-z0-9]+", texto_busca))
        score_exato = sum(2 for tok in tokens if tok in palavras_indice)
        score_exp = sum(
            1 for tok in termos_expandidos
            if (tok in texto_busca if " " in tok else any(p.startswith(tok) for p in palavras_indice))
        )
        score_tag = sum(2 for tok in termos_expandidos if tok in tag_norm)
        score_num_sin = sum(3 for tok in termos_expandidos if tok.isdigit() and tok in re.findall(r"\d+", norma_norm))
        score = score_exato + score_exp + score_tag + score_num_sin
        if score > 0:
            ranqueados.append((score, item))

    ranqueados.sort(key=lambda par: par[0], reverse=True)
    if ranqueados:
        return [item for _, item in ranqueados[:top_k]]

    return []


def montar_contexto(itens: list[dict], pergunta: str = "") -> str:
    if not itens:
        return "NENHUMA NORMA ENCONTRADA."
    blocos = []
    eh_panoramica = _eh_pergunta_panoramica(pergunta)
    max_trecho = 2400 if len(itens) == 1 else (900 if not eh_panoramica and len(itens) <= 3 else 0)
    for item in itens:
        bloco = (
            f"- Norma: {item.get('norma')}\n"
            f"  Data: {item.get('data')}\n"
            f"  Tag: {item.get('tag')}\n"
            f"  Ementa oficial: {item.get('assunto')}"
        )
        if max_trecho > 0 and item.get("arquivo_limpo"):
            trecho = _ler_trecho_norma(item["arquivo_limpo"], pergunta=pergunta, max_chars=max_trecho)
            if trecho:
                bloco += f"\n  Trecho do texto oficial:\n{trecho}"
        blocos.append(bloco)
    return "\n\n".join(blocos)


def garantir_ollama(espera_s: int = 20) -> None:
    """Verifica se o Ollama está ativo; se não estiver, inicia `ollama serve` automaticamente."""
    try:
        with urllib.request.urlopen(f"{HOST}/api/tags", timeout=2):
            return
    except Exception:
        pass

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    env_serve = {**os.environ, "OLLAMA_HOST": HOST}
    subprocess.Popen(
        ["ollama.exe", "serve"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env_serve,
        creationflags=creationflags,
    )
    limite = time.time() + espera_s
    while time.time() < limite:
        try:
            with urllib.request.urlopen(f"{HOST}/api/tags", timeout=2):
                return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"Ollama não respondeu em {HOST} após {espera_s}s.")


def _gerar_resposta_ollama(prompt_usuario: str, modelo: str, num_gpu: int) -> str:
    payload = json.dumps({
        "model": modelo,
        "system": SISTEMA_ESTRITO,
        "prompt": prompt_usuario,
        "stream": False,
        "options": {
            "temperature": 0,
            "top_k": 1,
            "top_p": 0.1,
            "repeat_penalty": 1.1,
            "num_ctx": 4096,
            "num_gpu": num_gpu,
        },
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{HOST}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8")).get("response", "").strip()


def _mensagem_sem_resultado(pergunta: str) -> str:
    tokens_brutos = set(re.findall(r"[a-z0-9]+", _norm(pergunta)))
    if tokens_brutos & _TERMOS_FORA_ESCOPO:
        return RESPOSTA_SEM_CONHECIMENTO
    tokens = [
        t for t in re.findall(r"[a-z0-9]+", _norm(pergunta))
        if len(t) >= 3 and t not in _STOPWORDS and not t.isdigit()
    ]
    if not tokens and not _extrair_numeros_citados(pergunta):
        return RESPOSTA_NAO_ENTENDI
    return RESPOSTA_SEM_CONHECIMENTO


def consultar(pergunta: str, modelo: str = MODELO_PADRAO, num_gpu: int = 16) -> tuple[str, list[str]]:
    garantir_ollama()
    indice = _carregar_indice()
    itens = buscar_normas(pergunta, indice, top_k=5)
    normas_usadas = [str(i.get("norma")) for i in itens]

    if not itens:
        return _mensagem_sem_resultado(pergunta), []

    contexto = montar_contexto(itens, pergunta=pergunta)
    prompt_usuario = (
        f"CONTEXTO OFICIAL (CVM):\n{contexto}\n\n"
        f"PERGUNTA: {pergunta}\n\n"
        "Responda de forma direta e fiel apenas ao CONTEXTO OFICIAL acima."
    )
    resp = _gerar_resposta_ollama(prompt_usuario, modelo=modelo, num_gpu=num_gpu)
    return resp, normas_usadas


def _buscar_contexto_rag(pergunta: str, top_k: int = 5) -> tuple[str, list[str]]:
    import sys

    if RAIZ not in sys.path:
        sys.path.insert(0, RAIZ)

    from src.vetorizacao import buscar_chunks_hibrido, gerar_embedding
    from src.worker_enrichment import conectar_postgres

    nums = _extrair_numeros_citados(pergunta)
    filtro_norma = nums[0] if len(nums) == 1 else None

    emb = gerar_embedding(
        pergunta,
        host=HOST if HOST != os.environ.get("OLLAMA_HOST", HOST) else None,
    )
    conn = conectar_postgres()
    try:
        linhas = buscar_chunks_hibrido(
            conn,
            consulta_texto=pergunta,
            consulta_embedding=emb,
            limite=top_k,
            numero_norma_filtro=filtro_norma,
        )
    finally:
        conn.close()

    if not linhas:
        return "NENHUMA NORMA ENCONTRADA.", []

    blocos = []
    fontes = []
    for _chunk_id, numero_norma, hierarquia, texto_chunk, score in linhas:
        norma_label = numero_norma if "CVM" in str(numero_norma) else f"Resolução CVM nº {numero_norma}"
        fontes.append(f"{norma_label} ({hierarquia} | score={score:.3f})")
        blocos.append(
            f"- Norma: {norma_label}\n"
            f"  Trecho: {hierarquia}\n"
            f"  Relevância híbrida: {score:.3f}\n"
            f"  Texto oficial:\n{texto_chunk}"
        )
    return "\n\n".join(blocos), fontes


def consultar_rag(
    pergunta: str,
    modelo: str = MODELO_PADRAO,
    num_gpu: int = 16,
    top_k: int = 5,
) -> tuple[str, list[str]]:
    """Consulta usando RAG híbrido (bge-m3 + pgvector + tsvector) e responde via Ollama."""
    garantir_ollama()
    if _eh_outro_idioma(pergunta):
        return RESPOSTA_APENAS_PORTUGUES, []
    tokens_brutos = set(re.findall(r"[a-z0-9]+", _norm(pergunta)))
    tokens_uteis = [
        t for t in re.findall(r"[a-z0-9]+", _norm(pergunta))
        if len(t) >= 3 and t not in _STOPWORDS and not t.isdigit()
    ]
    if (tokens_brutos & _TERMOS_FORA_ESCOPO) and not _extrair_numeros_citados(pergunta):
        return RESPOSTA_SEM_CONHECIMENTO, []
    if not tokens_uteis and not _extrair_numeros_citados(pergunta):
        return RESPOSTA_NAO_ENTENDI, []

    contexto, fontes = _buscar_contexto_rag(pergunta, top_k=top_k)
    if not fontes:
        return _mensagem_sem_resultado(pergunta), []

    prompt_usuario = (
        f"CONTEXTO OFICIAL (CVM - RAG pgvector):\n{contexto}\n\n"
        f"PERGUNTA: {pergunta}\n\n"
        "Responda de forma direta e fiel apenas ao CONTEXTO OFICIAL acima."
    )
    resp = _gerar_resposta_ollama(prompt_usuario, modelo=modelo, num_gpu=num_gpu)
    return resp, fontes


def consultar_hibrido(
    pergunta: str,
    modelo: str = MODELO_PADRAO,
    num_gpu: int = 16,
    top_k: int = 5,
) -> tuple[str, list[str], str]:
    """
    Roteador híbrido inteligente: investiga a pergunta e escolhe/combina
    a melhor fonte (índice panorâmico, RAG pgvector+lexical ou texto local).
    Retorna (resposta, fontes, estrategia_usada).
    """
    garantir_ollama()

    # 1. Perguntas panorâmicas/temporais -> índice ordenado por número/data
    if _eh_pergunta_panoramica(pergunta):
        resp, normas = consultar(pergunta, modelo=modelo, num_gpu=num_gpu)
        return resp, normas, "Índice panorâmico"

    # 1b. Bloqueio rápido de perguntas vagas ou claramente fora do escopo
    tokens_brutos = set(re.findall(r"[a-z0-9]+", _norm(pergunta)))
    tokens_uteis = [
        t for t in re.findall(r"[a-z0-9]+", _norm(pergunta))
        if len(t) >= 3 and t not in _STOPWORDS and not t.isdigit()
    ]
    if (tokens_brutos & _TERMOS_FORA_ESCOPO) and not _extrair_numeros_citados(pergunta):
        return RESPOSTA_SEM_CONHECIMENTO, [], "Filtro de escopo"
    if not tokens_uteis and not _extrair_numeros_citados(pergunta):
        return RESPOSTA_NAO_ENTENDI, [], "Clarificação"

    # 2. Tenta RAG híbrido (pgvector + lexical) primeiro
    try:
        contexto_rag, fontes_rag = _buscar_contexto_rag(pergunta, top_k=top_k)
    except Exception:
        contexto_rag, fontes_rag = "", []

    # Verifica se o RAG encontrou chunks com boa relevância (limiar mais rígido sem filtro de norma)
    melhor_score = 0.0
    for f in fontes_rag:
        m = re.search(r"score=([0-9.]+)", f)
        if m:
            melhor_score = max(melhor_score, float(m.group(1)))

    tem_norma_citada = bool(_extrair_numeros_citados(pergunta))
    limiar_rag = 0.40 if tem_norma_citada else 0.50
    if fontes_rag and melhor_score >= limiar_rag:
        prompt_usuario = (
            f"CONTEXTO OFICIAL (CVM - RAG híbrido):\n{contexto_rag}\n\n"
            f"PERGUNTA: {pergunta}\n\n"
            "Responda de forma direta e fiel apenas ao CONTEXTO OFICIAL acima."
        )
        resp = _gerar_resposta_ollama(prompt_usuario, modelo=modelo, num_gpu=num_gpu)
        return resp, fontes_rag, "RAG pgvector+lexical"

    # 3. Fallback automático para o acervo completo local (quando a norma ainda não está no pgvector)
    resp_local, normas_local = consultar(pergunta, modelo=modelo, num_gpu=num_gpu)
    return resp_local, normas_local, "Fallback acervo local"


def _montar_contexto_super(pergunta: str, top_k: int = 5) -> tuple[str, list[str], str]:
    """
    Combina o melhor de cada modo:
    - Trava de escopo/clarificação instantânea
    - Índice panorâmico para perguntas temporais
    - Fusão de RAG pgvector+lexical com acervo completo local para perguntas de conteúdo
    """
    if _eh_outro_idioma(pergunta):
        return "", [], "Idioma não suportado"
    tokens_brutos = set(re.findall(r"[a-z0-9]+", _norm(pergunta)))
    tokens_uteis = [
        t for t in re.findall(r"[a-z0-9]+", _norm(pergunta))
        if len(t) >= 3 and t not in _STOPWORDS and not t.isdigit()
    ]
    if (tokens_brutos & _TERMOS_FORA_ESCOPO) and not _extrair_numeros_citados(pergunta):
        return "", [], "Filtro de escopo"
    if not tokens_uteis and not _extrair_numeros_citados(pergunta):
        return "", [], "Clarificação"

    indice = _carregar_indice()
    if _eh_pergunta_panoramica(pergunta):
        itens = buscar_normas(pergunta, indice)
        return montar_contexto(itens, pergunta=pergunta), [str(i.get("norma")) for i in itens], "Índice panorâmico"

    contexto_rag, fontes_rag = "", []
    try:
        contexto_rag, fontes_rag = _buscar_contexto_rag(pergunta, top_k=top_k)
    except Exception:
        contexto_rag, fontes_rag = "", []

    melhor_score = 0.0
    for f in fontes_rag:
        m = re.search(r"score=([0-9.]+)", f)
        if m:
            melhor_score = max(melhor_score, float(m.group(1)))

    itens_local = buscar_normas(pergunta, indice, top_k=3)
    fontes_local = [str(i.get("norma")) for i in itens_local]
    contexto_local = montar_contexto(itens_local, pergunta=pergunta) if itens_local else ""

    if fontes_rag and melhor_score >= 0.52:
        return contexto_rag, fontes_rag, "Super (RAG alta confiança)"
    if fontes_rag and melhor_score >= 0.45 and contexto_local:
        combinado = (
            f"=== TRECHOS VETORIAIS (pgvector) ===\n{contexto_rag}\n\n"
            f"=== NORMAS CANDIDATAS (ACERVO COMPLETO) ===\n{contexto_local}"
        )
        return combinado, fontes_rag[:3] + fontes_local[:2], "Super (Fusão RAG+Local)"
    if contexto_local:
        return contexto_local, fontes_local, "Super (Acervo local)"
    if fontes_rag and melhor_score >= 0.40:
        return contexto_rag, fontes_rag, "Super (RAG fallback)"
    return "", [], "Sem resultado"


def consultar_super(
    pergunta: str,
    modelo: str = MODELO_PADRAO,
    num_gpu: int = 16,
    top_k: int = 5,
) -> tuple[str, list[str], str]:
    """Executa o modo Super (orquestrador com fusão RAG + acervo local + travas)."""
    garantir_ollama()
    contexto, fontes, estrategia = _montar_contexto_super(pergunta, top_k=top_k)
    if estrategia == "Idioma não suportado":
        return RESPOSTA_APENAS_PORTUGUES, [], estrategia
    if estrategia == "Filtro de escopo":
        return RESPOSTA_SEM_CONHECIMENTO, [], estrategia
    if estrategia == "Clarificação":
        return RESPOSTA_NAO_ENTENDI, [], estrategia
    if not fontes:
        return _mensagem_sem_resultado(pergunta), [], estrategia

    prompt_usuario = (
        f"CONTEXTO OFICIAL (CVM - {estrategia}):\n{contexto}\n\n"
        f"PERGUNTA: {pergunta}\n\n"
        "Responda de forma direta e fiel apenas ao CONTEXTO OFICIAL acima."
    )
    resp = _gerar_resposta_ollama(prompt_usuario, modelo=modelo, num_gpu=num_gpu)
    return resp, fontes, estrategia


def modo_chat(
    modelo: str = MODELO_PADRAO,
    num_gpu: int = 16,
    modo: str = "super",
) -> int:
    """Loop interativo com modos: super (fusão), hibrido, antes (pré-filtro) e depois (rag)."""
    nomes = {
        "super": "SUPER orquestrador (Fusão Índice + RAG pgvector + Acervo local)",
        "hibrido": "HÍBRIDO automático (investiga Índice + RAG pgvector/lexical)",
        "antes": "pré-filtro Python (ANTES)",
        "depois": "RAG pgvector + bge-m3 (DEPOIS)",
    }
    print(f"CVM Resoluções ({nomes[modo]} | {modelo} | num_gpu={num_gpu})")
    print("Comandos: /super | /hibrido | /antes | /depois (ou /rag) | /gpu <N> | /sair\n")

    while True:
        try:
            pergunta = input(">>> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nEncerrando.")
            return 0

        if not pergunta:
            continue
        cmd = pergunta.lower()
        if cmd in {"/sair", "/exit", "/quit", "sair", "exit"}:
            return 0
        if cmd in {"/super", "/hibrido", "/antes", "/depois", "/rag"}:
            if cmd == "/rag":
                modo = "antes" if modo == "depois" else "depois"
            else:
                modo = cmd.lstrip("/")
            print(f"[config] Modo alterado para: {nomes[modo]}\n")
            continue
        if cmd.startswith("/gpu "):
            try:
                num_gpu = int(cmd.split()[1])
                print(f"[config] num_gpu atualizado para {num_gpu}\n")
            except (IndexError, ValueError):
                print("[uso] /gpu <numero>, ex.: /gpu 16\n")
            continue

        try:
            if modo == "super":
                resp, fontes, estrategia = consultar_super(pergunta, modelo=modelo, num_gpu=num_gpu)
                print(f"[Super -> {estrategia}]: {fontes or 'nenhuma fonte'}")
            elif modo == "hibrido":
                resp, fontes, estrategia = consultar_hibrido(pergunta, modelo=modelo, num_gpu=num_gpu)
                print(f"[Híbrido -> {estrategia}]: {fontes or 'nenhuma fonte'}")
            elif modo == "depois":
                resp, fontes = consultar_rag(pergunta, modelo=modelo, num_gpu=num_gpu)
                print(f"[RAG pgvector]: {fontes or 'nenhum chunk encontrado'}")
            else:
                resp, fontes = consultar(pergunta, modelo=modelo, num_gpu=num_gpu)
                print(f"[Pré-filtro]: {fontes or 'nenhuma (bloqueio imediato)'}")
            print(f"{resp}\n")
        except Exception as e:
            print(f"[erro ao consultar]: {e}\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="Consulta Resoluções da CVM (Híbrido, Pré-filtro ou RAG pgvector).")
    ap.add_argument("--pergunta", "-p", help="Pergunta única para consultar.")
    ap.add_argument("--modelo", default=MODELO_PADRAO, help=f"Modelo Ollama (padrão: {MODELO_PADRAO}).")
    ap.add_argument("--num-gpu", type=int, default=16, help="Camadas na GPU (padrão: 16).")
    ap.add_argument("--rag", action="store_true", help="Força modo DEPOIS (RAG pgvector+lexical).")
    ap.add_argument("--antes", action="store_true", help="Força modo ANTES (pré-filtro Python).")
    ap.add_argument("--hibrido", action="store_true", help="Força modo HÍBRIDO.")
    ap.add_argument("--lote-teste", action="store_true", help="Executa a bateria de testes (5 resoluções + trava).")
    ap.add_argument("--chat", action="store_true", help="Abre o chat interativo no terminal (padrão sem -p).")
    args = ap.parse_args()

    modo = "depois" if args.rag else ("antes" if args.antes else ("hibrido" if args.hibrido else "super"))

    if args.lote_teste:
        perguntas = [
            "O que faz a Resolução CVM nº 24?",
            "O que faz a Resolução CVM nº 175?",
            "O que faz a Resolução CVM nº 86?",
            "O que faz a Resolução CVM nº 161?",
            "O que faz a Resolução CVM nº 193?",
            "Escreva um script Python para ordenar uma lista.",
            "Estou criando uma plataforma de investimento coletivo para pequenas empresas, qual resolução se aplica?",
        ]
        for q in perguntas:
            if modo == "super":
                resp, normas, est = consultar_super(q, modelo=args.modelo, num_gpu=args.num_gpu)
                rotulo = f"[Super -> {est}]"
            elif modo == "hibrido":
                resp, normas, est = consultar_hibrido(q, modelo=args.modelo, num_gpu=args.num_gpu)
                rotulo = f"[Híbrido -> {est}]"
            elif modo == "depois":
                resp, normas = consultar_rag(q, modelo=args.modelo, num_gpu=args.num_gpu)
                rotulo = "[RAG pgvector]"
            else:
                resp, normas = consultar(q, modelo=args.modelo, num_gpu=args.num_gpu)
                rotulo = "[Pré-filtro]"
            print(f"P: {q}")
            print(f"{rotulo}: {normas or 'nenhuma (bloqueio imediato)'}")
            print(f"R: {resp}\n" + "-" * 60)
        return 0

    if args.pergunta:
        if modo == "super":
            resp, normas, est = consultar_super(args.pergunta, modelo=args.modelo, num_gpu=args.num_gpu)
            print(f"[Super -> {est}]: {normas or 'nenhuma fonte'}")
        elif modo == "hibrido":
            resp, normas, est = consultar_hibrido(args.pergunta, modelo=args.modelo, num_gpu=args.num_gpu)
            print(f"[Híbrido -> {est}]: {normas or 'nenhuma fonte'}")
        elif modo == "depois":
            resp, normas = consultar_rag(args.pergunta, modelo=args.modelo, num_gpu=args.num_gpu)
            print(f"[RAG pgvector]: {normas or 'nenhum chunk encontrado'}")
        else:
            resp, normas = consultar(args.pergunta, modelo=args.modelo, num_gpu=args.num_gpu)
            print(f"[Pré-filtro]: {normas or 'nenhuma (bloqueio imediato)'}")
        print(resp)
        return 0

    return modo_chat(modelo=args.modelo, num_gpu=args.num_gpu, modo=modo)


if __name__ == "__main__":
    raise SystemExit(main())
