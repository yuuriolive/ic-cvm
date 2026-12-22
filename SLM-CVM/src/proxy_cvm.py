"""
Proxy automático compatível com Ollama (incluindo streaming / `ollama run`) e OpenAI.

Ao receber qualquer mensagem em /api/chat, /api/generate ou /v1/chat/completions:
1. Verifica se o Ollama real (OLLAMA_REAL_HOST, padrão 127.0.0.1:11434) está ativo;
   se não estiver, inicia `ollama serve` automaticamente.
2. Executa o pré-filtro determinístico em Python (`_indice_assuntos.json`).
3. Se nenhuma norma for encontrada, responde imediatamente com a trava padrão.
4. Se houver normas, injeta apenas as 1 a 5 relevantes e encaminha ao Ollama (com
   suporte completo a `stream: true` e `stream: false`).

Nota importante:
- Este proxy usa `OLLAMA_REAL_HOST` (padrão `http://127.0.0.1:11434`) para falar
  com o motor Ollama real. Assim, você pode definir `OLLAMA_HOST=http://127.0.0.1:11435`
  no Windows/terminal sem causar loop infinito.
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import consultar_cvm  # noqa: E402

try:
    import psycopg2

    _RAG_ERRORS: tuple[type[BaseException], ...] = (
        OSError,
        ConnectionError,
        ValueError,
        RuntimeError,
        psycopg2.Error,
    )
except ImportError:
    _RAG_ERRORS = (OSError, ConnectionError, ValueError, RuntimeError)

OLLAMA_REAL_HOST = os.environ.get("OLLAMA_REAL_HOST", "http://127.0.0.1:11434").rstrip("/")
consultar_cvm.HOST = OLLAMA_REAL_HOST

MODELOS_INTERCEPTADOS_PADRAO = {
    m.strip().lower()
    for m in os.environ.get("CVM_PROXY_MODELS", "cvm-resolucoes").split(",")
    if m.strip()
}
NUM_GPU_PADRAO = 16
NUM_THREAD_PADRAO = 4
MODOS_VALIDOS = {
    "super": "SUPER orquestrador (Fusão Índice + RAG pgvector + Acervo local)",
    "hibrido": "HÍBRIDO automático (Índice + RAG pgvector/lexical + Fallback)",
    "antes": "pré-filtro Python (ANTES)",
    "depois": "RAG pgvector + bge-m3 (DEPOIS)",
}


def _responder_json(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def _proxy_get(handler: BaseHTTPRequestHandler, path: str) -> None:
    consultar_cvm.garantir_ollama()
    with urllib.request.urlopen(f"{OLLAMA_REAL_HOST}{path}", timeout=15) as r:
        raw = r.read()
        ctype = r.headers.get("Content-Type", "application/json; charset=utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def _eh_modelo_interceptado(modelo_req: str, interceptados: set[str] | None = None) -> bool:
    """Retorna True apenas para o(s) modelo(s) CVM que devem passar pelo gateway/RAG."""
    nome = modelo_req.strip().lower()
    if not nome:
        return True
    alvos = interceptados if interceptados is not None else CVMProxyHandler.modelos_interceptados
    alvos_base = {a[:-7] if a.endswith(":latest") else a for a in alvos}
    nome_base = nome[:-7] if nome.endswith(":latest") else nome
    return nome in alvos or nome_base in alvos_base


def _proxy_post_stream_passthrough(handler: BaseHTTPRequestHandler, path: str, raw_body: bytes) -> None:
    """Encaminha POST direto ao Ollama real preservando streaming (NDJSON/SSE) ou JSON."""
    consultar_cvm.garantir_ollama()
    req = urllib.request.Request(
        f"{OLLAMA_REAL_HOST}{path}",
        data=raw_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            ctype = r.headers.get("Content-Type", "application/json; charset=utf-8")
            clen = r.headers.get("Content-Length")
            is_stream = clen is None or "ndjson" in ctype.lower() or "event-stream" in ctype.lower()
            handler.send_response(r.status)
            handler.send_header("Content-Type", ctype)
            if is_stream:
                handler.send_header("Connection", "close")
                handler.end_headers()
                for line in r:
                    handler.wfile.write(line)
                    handler.wfile.flush()
            else:
                raw = r.read()
                handler.send_header("Content-Length", str(len(raw)))
                handler.end_headers()
                handler.wfile.write(raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        handler.send_response(e.code)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(raw)))
        handler.end_headers()
        handler.wfile.write(raw)


def _proxy_post_passthrough(handler: BaseHTTPRequestHandler, path: str, raw_body: bytes) -> None:
    consultar_cvm.garantir_ollama()
    req = urllib.request.Request(
        f"{OLLAMA_REAL_HOST}{path}",
        data=raw_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "application/json; charset=utf-8")
            status = r.status
    except urllib.error.HTTPError as e:
        raw = e.read()
        ctype = "application/json; charset=utf-8"
        status = e.code
    handler.send_response(status)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def _tratar_comando_chat(pergunta: str) -> str | None:
    """Processa comandos de controle via !comando (ideal para `ollama run`) ou /comando."""
    cmd = pergunta.strip().lower()
    if not cmd.startswith(("!", "/")):
        return None
    corpo = cmd[1:].strip()

    if corpo in {"ajuda", "help", "comandos"}:
        return (
            f"Modo atual: {MODOS_VALIDOS[CVMProxyHandler.modo]} | "
            f"num_gpu={CVMProxyHandler.num_gpu} | num_thread={CVMProxyHandler.num_thread}\n"
            "Comandos disponíveis (use ! no `ollama run` para não conflitar com o CLI):\n"
            "- !super      : ativa o modo SUPER (fusão Índice + RAG + Acervo local)\n"
            "- !hibrido    : ativa o roteamento híbrido automático\n"
            "- !antes      : força o pré-filtro Python\n"
            "- !depois     : força o RAG pgvector + bge-m3 (ou !rag para alternar)\n"
            "- !gpu <N>    : altera camadas na GPU (ex.: !gpu 16)\n"
            "- !thread <N> : altera threads de CPU (ex.: !thread 4)\n"
            "- !modo       : mostra o modo, num_gpu e num_thread atuais"
        )
    if corpo == "modo":
        return (
            f"[config] Modo atual: {MODOS_VALIDOS[CVMProxyHandler.modo]} | "
            f"num_gpu={CVMProxyHandler.num_gpu} | num_thread={CVMProxyHandler.num_thread}"
        )
    if corpo in {"super", "hibrido", "antes", "depois"}:
        CVMProxyHandler.modo = corpo
        return f"[config] Modo alterado para: {MODOS_VALIDOS[corpo]}"
    if corpo == "rag":
        novo = "antes" if CVMProxyHandler.modo == "depois" else "depois"
        CVMProxyHandler.modo = novo
        return f"[config] Modo alterado para: {MODOS_VALIDOS[novo]}"
    if corpo.startswith("gpu "):
        try:
            n = int(corpo.split()[1])
            CVMProxyHandler.num_gpu = n
            return f"[config] num_gpu atualizado para {n}"
        except (IndexError, ValueError):
            return "[uso] !gpu <numero>, ex.: !gpu 16"
    if corpo.startswith(("thread ", "threads ")):
        try:
            n = int(corpo.split()[1])
            CVMProxyHandler.num_thread = n
            return f"[config] num_thread atualizado para {n}"
        except (IndexError, ValueError):
            return "[uso] !thread <numero>, ex.: !thread 4"
    return None


def _montar_payload_prompt(
    prompt_usuario: str,
    modelo: str,
    num_gpu: int,
    stream: bool,
    num_thread: int = NUM_THREAD_PADRAO,
) -> bytes:
    return json.dumps({
        "model": modelo,
        "system": consultar_cvm.SISTEMA_ESTRITO,
        "prompt": prompt_usuario,
        "stream": stream,
        "options": {
            "temperature": 0,
            "top_k": 1,
            "top_p": 0.1,
            "repeat_penalty": 1.1,
            "num_ctx": 4096,
            "num_gpu": num_gpu,
            "num_thread": num_thread,
        },
    }).encode("utf-8")


def _preparar_payload_ollama(
    pergunta: str,
    modelo: str,
    num_gpu: int,
    stream: bool,
    modo: str | None = None,
    num_thread: int | None = None,
) -> tuple[bool, bytes, str]:
    """Retorna (enviar_ao_ollama, payload_bytes, mensagem_direta)."""
    resp_cmd = _tratar_comando_chat(pergunta)
    if resp_cmd is not None:
        return False, b"", resp_cmd

    modo_ativo = modo or CVMProxyHandler.modo
    threads_ativo = num_thread if num_thread is not None else CVMProxyHandler.num_thread
    consultar_cvm.garantir_ollama()

    if modo_ativo == "super":
        contexto, fontes, estrategia = consultar_cvm._montar_contexto_super(pergunta, top_k=5)
        if estrategia == "Idioma não suportado":
            return False, b"", consultar_cvm.RESPOSTA_APENAS_PORTUGUES
        if estrategia == "Filtro de escopo":
            return False, b"", consultar_cvm.RESPOSTA_SEM_CONHECIMENTO
        if estrategia == "Clarificação":
            return False, b"", consultar_cvm.RESPOSTA_NAO_ENTENDI
        if not fontes:
            return False, b"", consultar_cvm._mensagem_sem_resultado(pergunta)
        prompt_usuario = (
            f"CONTEXTO OFICIAL (CVM - {estrategia}):\n{contexto}\n\n"
            f"PERGUNTA: {pergunta}\n\n"
            "Responda de forma direta e fiel apenas ao CONTEXTO OFICIAL acima."
        )
        return True, _montar_payload_prompt(prompt_usuario, modelo, num_gpu, stream, threads_ativo), ""

    if modo_ativo == "hibrido":
        if consultar_cvm._eh_outro_idioma(pergunta):
            return False, b"", consultar_cvm.RESPOSTA_APENAS_PORTUGUES
        tokens_brutos = set(re.findall(r"[a-z0-9]+", consultar_cvm._norm(pergunta)))
        tokens_uteis = [
            t for t in re.findall(r"[a-z0-9]+", consultar_cvm._norm(pergunta))
            if len(t) >= 3 and t not in consultar_cvm._STOPWORDS and not t.isdigit()
        ]
        if (tokens_brutos & consultar_cvm._TERMOS_FORA_ESCOPO) and not consultar_cvm._extrair_numeros_citados(pergunta):
            return False, b"", consultar_cvm.RESPOSTA_SEM_CONHECIMENTO
        if not tokens_uteis and not consultar_cvm._extrair_numeros_citados(pergunta):
            return False, b"", consultar_cvm.RESPOSTA_NAO_ENTENDI

        if not consultar_cvm._eh_pergunta_panoramica(pergunta):
            try:
                contexto_rag, fontes_rag = consultar_cvm._buscar_contexto_rag(pergunta, top_k=5)
            except _RAG_ERRORS:
                contexto_rag, fontes_rag = "", []

            melhor_score = 0.0
            for f in fontes_rag:
                m = re.search(r"score=([0-9.]+)", f)
                if m:
                    melhor_score = max(melhor_score, float(m.group(1)))

            limiar_rag = 0.40 if consultar_cvm._extrair_numeros_citados(pergunta) else 0.50
            if fontes_rag and melhor_score >= limiar_rag:
                prompt_usuario = (
                    f"CONTEXTO OFICIAL (CVM - RAG híbrido):\n{contexto_rag}\n\n"
                    f"PERGUNTA: {pergunta}\n\n"
                    "Responda de forma direta e fiel apenas ao CONTEXTO OFICIAL acima."
                )
                return True, _montar_payload_prompt(prompt_usuario, modelo, num_gpu, stream, threads_ativo), ""

    if modo_ativo == "depois":
        if consultar_cvm._eh_outro_idioma(pergunta):
            return False, b"", consultar_cvm.RESPOSTA_APENAS_PORTUGUES
        tokens_brutos = set(re.findall(r"[a-z0-9]+", consultar_cvm._norm(pergunta)))
        tokens_uteis = [
            t for t in re.findall(r"[a-z0-9]+", consultar_cvm._norm(pergunta))
            if len(t) >= 3 and t not in consultar_cvm._STOPWORDS and not t.isdigit()
        ]
        if (tokens_brutos & consultar_cvm._TERMOS_FORA_ESCOPO) and not consultar_cvm._extrair_numeros_citados(pergunta):
            return False, b"", consultar_cvm.RESPOSTA_SEM_CONHECIMENTO
        if not tokens_uteis and not consultar_cvm._extrair_numeros_citados(pergunta):
            return False, b"", consultar_cvm.RESPOSTA_NAO_ENTENDI
        try:
            contexto_rag, fontes_rag = consultar_cvm._buscar_contexto_rag(pergunta, top_k=5)
        except _RAG_ERRORS:
            return (
                False,
                b"",
                "O banco vetorial (PostgreSQL/pgvector) está offline na porta 5432. "
                "Suba o Docker (`docker compose up -d`) ou alterne com !hibrido / !antes.",
            )
        if not fontes_rag:
            return False, b"", consultar_cvm._mensagem_sem_resultado(pergunta)
        prompt_usuario = (
            f"CONTEXTO OFICIAL (CVM - RAG pgvector):\n{contexto_rag}\n\n"
            f"PERGUNTA: {pergunta}\n\n"
            "Responda de forma direta e fiel apenas ao CONTEXTO OFICIAL acima."
        )
        return True, _montar_payload_prompt(prompt_usuario, modelo, num_gpu, stream, threads_ativo), ""

    # Fallback (hibrido) ou modo "antes"
    indice = consultar_cvm._carregar_indice()
    itens = consultar_cvm.buscar_normas(pergunta, indice, top_k=5)
    if not itens:
        return False, b"", consultar_cvm._mensagem_sem_resultado(pergunta)

    contexto = consultar_cvm.montar_contexto(itens, pergunta=pergunta)
    prompt_usuario = (
        f"CONTEXTO OFICIAL (CVM):\n{contexto}\n\n"
        f"PERGUNTA: {pergunta}\n\n"
        "Responda de forma direta e fiel apenas ao CONTEXTO OFICIAL acima."
    )
    return True, _montar_payload_prompt(prompt_usuario, modelo, num_gpu, stream, threads_ativo), ""


def _stream_ndjson_ollama(handler: BaseHTTPRequestHandler, payload: bytes, modelo_saida: str, modo_chat: bool) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson")
    handler.send_header("Connection", "close")
    handler.end_headers()

    req = urllib.request.Request(
        f"{OLLAMA_REAL_HOST}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        for line in r:
            if not line.strip():
                continue
            chunk = json.loads(line.decode("utf-8"))
            if modo_chat:
                out = {
                    "model": modelo_saida,
                    "created_at": chunk.get("created_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
                    "message": {"role": "assistant", "content": chunk.get("response", "")},
                    "done": chunk.get("done", False),
                }
                if chunk.get("done"):
                    for k in ("done_reason", "total_duration", "load_duration", "prompt_eval_count", "eval_count"):
                        if k in chunk:
                            out[k] = chunk[k]
            else:
                chunk["model"] = modelo_saida
                out = chunk
            handler.wfile.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))
            handler.wfile.flush()


def _stream_ndjson_bloqueio(
    handler: BaseHTTPRequestHandler,
    modelo_saida: str,
    modo_chat: bool,
    mensagem: str,
) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson")
    handler.send_header("Connection", "close")
    handler.end_headers()
    agora = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if modo_chat:
        c1 = {"model": modelo_saida, "created_at": agora, "message": {"role": "assistant", "content": mensagem}, "done": False}
        c2 = {"model": modelo_saida, "created_at": agora, "message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"}
    else:
        c1 = {"model": modelo_saida, "created_at": agora, "response": mensagem, "done": False}
        c2 = {"model": modelo_saida, "created_at": agora, "response": "", "done": True, "done_reason": "stop"}
    for c in (c1, c2):
        handler.wfile.write((json.dumps(c, ensure_ascii=False) + "\n").encode("utf-8"))
        handler.wfile.flush()


class CVMProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    modelo = consultar_cvm.MODELO_PADRAO
    modelos_interceptados = set(MODELOS_INTERCEPTADOS_PADRAO)
    num_gpu = NUM_GPU_PADRAO
    num_thread = NUM_THREAD_PADRAO
    modo = "super"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Ollama is running (CVM proxy)")
            return
        if self.path.startswith("/health"):
            _responder_json(self, 200, {"status": "ok", "modelo": self.modelo, "num_gpu": self.num_gpu})
            return
        if self.path.startswith("/api/tags") or self.path.startswith("/api/version") or self.path.startswith("/api/ps"):
            _proxy_get(self, self.path)
            return
        _responder_json(self, 404, {"error": "endpoint não suportado"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length)
        body = json.loads(raw_body.decode("utf-8") or "{}")
        num_gpu = int((body.get("options") or {}).get("num_gpu", self.num_gpu))
        num_thread = int((body.get("options") or {}).get("num_thread", self.num_thread))
        modelo_req = str(body.get("model", "cvm-resolucoes"))

        if self.path.startswith("/api/show"):
            _proxy_post_passthrough(self, "/api/show", raw_body)
            return

        if self.path.startswith("/api/embeddings") or self.path.startswith("/api/embed"):
            _proxy_post_passthrough(self, self.path, raw_body)
            return

        if body.get("format") is not None and (
            self.path.startswith("/api/chat") or self.path.startswith("/api/generate")
        ):
            _proxy_post_passthrough(self, self.path, raw_body)
            return

        if (
            self.path.startswith("/api/generate")
            or self.path.startswith("/api/chat")
            or self.path.startswith("/v1/chat/completions")
        ) and not _eh_modelo_interceptado(modelo_req, self.modelos_interceptados):
            _proxy_post_stream_passthrough(self, self.path, raw_body)
            return

        if self.path.startswith("/api/generate"):
            stream = bool(body.get("stream", True))
            pergunta = str(body.get("prompt", "")).strip()
            ok, payload, msg_direta = _preparar_payload_ollama(pergunta, self.modelo, num_gpu, stream, num_thread=num_thread)
            if not ok:
                if stream:
                    _stream_ndjson_bloqueio(self, modelo_req, modo_chat=False, mensagem=msg_direta)
                else:
                    _responder_json(self, 200, {
                        "model": modelo_req,
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "response": msg_direta,
                        "done": True,
                    })
                return
            if stream:
                _stream_ndjson_ollama(self, payload, modelo_req, modo_chat=False)
            else:
                req = urllib.request.Request(f"{OLLAMA_REAL_HOST}/api/generate", data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=180) as r:
                    resp = json.loads(r.read().decode("utf-8")).get("response", "").strip()
                _responder_json(self, 200, {
                    "model": modelo_req,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "response": resp,
                    "done": True,
                })
            return

        if self.path.startswith("/api/chat"):
            stream = bool(body.get("stream", True))
            msgs = body.get("messages", [])
            pergunta = next((str(m.get("content", "")).strip() for m in reversed(msgs) if m.get("role") == "user"), "")
            ok, payload, msg_direta = _preparar_payload_ollama(pergunta, self.modelo, num_gpu, stream, num_thread=num_thread)
            if not ok:
                if stream:
                    _stream_ndjson_bloqueio(self, modelo_req, modo_chat=True, mensagem=msg_direta)
                else:
                    _responder_json(self, 200, {
                        "model": modelo_req,
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "message": {"role": "assistant", "content": msg_direta},
                        "done": True,
                    })
                return
            if stream:
                _stream_ndjson_ollama(self, payload, modelo_req, modo_chat=True)
            else:
                req = urllib.request.Request(f"{OLLAMA_REAL_HOST}/api/generate", data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=180) as r:
                    resp = json.loads(r.read().decode("utf-8")).get("response", "").strip()
                _responder_json(self, 200, {
                    "model": modelo_req,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "message": {"role": "assistant", "content": resp},
                    "done": True,
                })
            return

        if self.path.startswith("/v1/chat/completions"):
            stream = bool(body.get("stream", False))
            msgs = body.get("messages", [])
            pergunta = next((str(m.get("content", "")).strip() for m in reversed(msgs) if m.get("role") == "user"), "")
            ok, payload, msg_direta = _preparar_payload_ollama(pergunta, self.modelo, num_gpu, stream=False, num_thread=num_thread)
            if not ok:
                resp = msg_direta
            else:
                req = urllib.request.Request(f"{OLLAMA_REAL_HOST}/api/generate", data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=180) as r:
                    resp = json.loads(r.read().decode("utf-8")).get("response", "").strip()
            if stream:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                cid = f"chatcmpl-{int(time.time())}"
                ev1 = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": modelo_req, "choices": [{"index": 0, "delta": {"role": "assistant", "content": resp}, "finish_reason": None}]}
                ev2 = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": modelo_req, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
                self.wfile.write(f"data: {json.dumps(ev1, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.write(f"data: {json.dumps(ev2, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            else:
                _responder_json(self, 200, {
                    "id": f"chatcmpl-{int(time.time())}",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": modelo_req,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": resp}, "finish_reason": "stop"}],
                })
            return

        if self.path == "/internal/sync-cvm":
            if os.environ.get("CVM_ENABLE_SYNC_ROUTE") != "1":
                _responder_json(self, 404, {"error": "endpoint não suportado"})
                return
            token_esperado = os.environ.get("CVM_SYNC_TOKEN", "").strip()
            if token_esperado and self.headers.get("X-CVM-Sync-Token", "").strip() != token_esperado:
                _responder_json(self, 403, {"error": "acesso negado"})
                return
            import sincronizar_resolucoes

            relatorio = sincronizar_resolucoes.sincronizar_resolucoes(
                dry_run=bool(body.get("dry_run", False)),
                limite=body.get("limite"),
            )
            _responder_json(self, 200, relatorio)
            return

        _responder_json(self, 404, {"error": "endpoint não suportado"})


def main() -> int:
    ap = argparse.ArgumentParser(description="Proxy automático CVM compatível com Ollama (streaming) e OpenAI.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=11435)
    ap.add_argument("--modelo", default=consultar_cvm.MODELO_PADRAO)
    ap.add_argument(
        "--modelo-proxy",
        default=",".join(sorted(MODELOS_INTERCEPTADOS_PADRAO)),
        help="Modelos interceptados pelo gateway CVM (separados por vírgula). Outros passam direto ao Ollama.",
    )
    ap.add_argument("--num-gpu", type=int, default=NUM_GPU_PADRAO)
    ap.add_argument("--num-thread", type=int, default=NUM_THREAD_PADRAO)
    args = ap.parse_args()

    CVMProxyHandler.modelo = args.modelo
    CVMProxyHandler.modelos_interceptados = {
        m.strip().lower() for m in args.modelo_proxy.split(",") if m.strip()
    }
    CVMProxyHandler.num_gpu = args.num_gpu
    CVMProxyHandler.num_thread = args.num_thread
    server = ThreadingHTTPServer((args.host, args.port), CVMProxyHandler)
    alvos_txt = ", ".join(sorted(CVMProxyHandler.modelos_interceptados))
    print(f"[proxy-cvm] ativo em http://{args.host}:{args.port} -> Ollama real {OLLAMA_REAL_HOST} (intercepta=[{alvos_txt}], backend={args.modelo}, num_gpu={args.num_gpu}, num_thread={args.num_thread})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[proxy-cvm] encerrado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
