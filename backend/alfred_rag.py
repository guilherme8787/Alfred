# alfred_rag.py — RAG local (G43): embeddings só de runtime local detectado (Ollama, LM Studio, vLLM),
# nunca instalados nem baixados; vetores no SQLite (float32); reindexação incremental por hash (a do
# Estudio); busca híbrida FTS5 + similaridade (fusão por posição recíproca) com citação arquivo:linha;
# sem embedding, degrada para FTS5 com o motivo visível. Opt-in por projeto (embeddings desligados).
import array
import json
import heapq
import math
import operator
import time
import urllib.error
import urllib.request

MARCAS_EMBED = ("embed", "bge", "minilm", "e5-", "gte-", "nomic", "arctic-embed", "mxbai")
MAX_TRECHOS_VETOR = 20000
TTL_DETECCAO = 60


def _loopback(url):
    from urllib.parse import urlsplit
    h = (urlsplit(url).hostname or "").lower()
    return h in ("127.0.0.1", "localhost", "::1")


def _json(url, corpo=None, timeout=5.0):
    dados = json.dumps(corpo).encode() if corpo is not None else None
    req = urllib.request.Request(url, data=dados, method="POST" if dados else "GET",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — só loopback (conferido antes)
        return json.loads(r.read())


def empacotar(vetor):
    return array.array("f", vetor).tobytes()


def desempacotar(blob):
    a = array.array("f")
    a.frombytes(blob)
    return a


_sumprod = getattr(math, "sumprod", None) or (lambda a, b: sum(map(operator.mul, a, b)))


def cosseno(a, b):
    na, nb = _sumprod(a, a), _sumprod(b, b)
    return _sumprod(a, b) / math.sqrt(na * nb) if na and nb else 0.0


def ranquear(q, linhas, k):
    """Lacuna 5: [(similaridade, linha)] dos k mais parecidos. Norma da pergunta uma vez só, produto escalar
    em C (math.sumprod) e só os k melhores viram dict — sem ordenar nem copiar o índice inteiro."""
    nq = math.sqrt(_sumprod(q, q))
    if not nq:
        return []

    def nota(l):
        v = desempacotar(l["vetor"])
        nv = _sumprod(v, v)
        return _sumprod(q, v) / (nq * math.sqrt(nv)) if nv else 0.0
    melhores = heapq.nlargest(k, ((nota(l), i) for i, l in enumerate(linhas)))
    return [(s, dict(linhas[i])) for s, i in melhores]


class Rag:
    def __init__(self, ponte, estudio, log=None):
        self.ponte, self.e = ponte, estudio
        self.log = log or (lambda *_: None)
        self._cache = (0.0, None)

    # ------------------------------------------------------------ detecção
    def endpoints(self):
        try:
            h = self.ponte.harness_http()
            return [(ep.endpoint_id, ep.runtime, ep.base_url.rstrip("/")) for ep in h.config.runtime_endpoints
                    if _loopback(ep.base_url)]
        except Exception:  # noqa: BLE001
            return []

    def detectar(self, forcar=False):
        """{'disponivel', 'runtime', 'endpoint', 'modelo', 'motivo'} — só lista modelos; nunca baixa."""
        agora = time.time()
        if not forcar and self._cache[1] is not None and agora - self._cache[0] < TTL_DETECCAO:
            return self._cache[1]
        achado = None
        motivos = []
        for eid, rt, base in self.endpoints():
            try:
                if rt == "ollama":
                    nomes = [m.get("name") or m.get("model") for m in _json(base + "/api/tags").get("models", [])]
                else:
                    nomes = [m.get("id") for m in _json(base + "/v1/models").get("data", [])]
            except (OSError, ValueError, urllib.error.URLError) as e:
                motivos.append(f"{eid}: fora do ar ({type(e).__name__})")
                continue
            emb = [n for n in nomes if n and any(k in n.lower() for k in MARCAS_EMBED)]
            if emb:
                achado = {"disponivel": True, "runtime": rt, "endpoint": eid, "base": base, "modelo": emb[0],
                          "motivo": None}
                break
            motivos.append(f"{eid}: nenhum modelo de embedding baixado")
        if achado is None:
            achado = {"disponivel": False, "runtime": None, "endpoint": None, "modelo": None,
                      "motivo": "; ".join(motivos) or "nenhum runtime local configurado",
                      "sugestao": "baixe um modelo de embedding no seu runtime (ex.: ollama pull nomic-embed-text) — "
                                  "o Alfred não instala nada"}
        self._cache = (agora, achado)
        return achado

    def embed(self, textos, det=None):
        det = det or self.detectar()
        if not det["disponivel"]:
            return None
        base, modelo = det["base"], det["modelo"]
        if det["runtime"] == "ollama":
            r = _json(base + "/api/embed", {"model": modelo, "input": list(textos)}, timeout=120)
            vetores = r.get("embeddings") or []
        else:
            r = _json(base + "/v1/embeddings", {"model": modelo, "input": list(textos)}, timeout=120)
            vetores = [d["embedding"] for d in sorted(r.get("data", []), key=lambda d: d.get("index", 0))]
        if len(vetores) != len(textos):
            raise ValueError("runtime devolveu número de vetores diferente do de textos")
        return vetores

    # ---------------------------------------------------- integração Estudio
    def ligado(self, escopo):
        if escopo.startswith("avulsa:"):
            return False
        try:
            p = self.e.projeto(escopo)
        except Exception:  # noqa: BLE001
            return False
        return bool(p["indexacao"] and p["embeddings"])

    def vetorizador(self, escopo):
        """Função para Estudio.indexar: [(blob, rotulo_modelo)] por texto, ou None (degrada para FTS5)."""
        if not self.ligado(escopo):
            return None
        det = self.detectar()
        if not det["disponivel"]:
            return None
        rotulo = f"{det['runtime']}:{det['modelo']}"

        def vetorizar(textos):
            try:
                vs = self.embed(textos, det)
            except (OSError, ValueError, urllib.error.URLError) as e:
                self.log(f"embeddings indisponíveis agora ({type(e).__name__}); trechos ficam só no FTS5")
                return None
            return [(empacotar(v), rotulo) for v in vs]
        vetorizar.rotulo = rotulo
        return vetorizar

    def estado(self, proj):
        if not proj.get("indexacao"):
            return {"embeddings": False, "motivo": "sem consentimento de indexação"}
        if not proj.get("embeddings"):
            return {"embeddings": False, "motivo": "embeddings desligados neste projeto (opt-in): busca só por FTS5"}
        det = self.detectar()
        if not det["disponivel"]:
            return {"embeddings": False, "degradado": True,
                    "motivo": f"embeddings ligados mas indisponíveis: {det['motivo']} — busca só por FTS5",
                    "sugestao": det.get("sugestao")}
        return {"embeddings": True, "modelo": f"{det['runtime']}:{det['modelo']}", "motivo": None}

    def recuperar(self, escopo, raizes, texto, limite=8):
        """Busca híbrida. Devolve (trechos, modo). Sem embedding: FTS5 com o motivo no modo."""
        fts = self.e.trechos_relevantes(escopo, raizes, texto, max(limite * 3, 20))
        if not self.ligado(escopo):
            return fts[:limite], "fts5"
        det = self.detectar()
        if not det["disponivel"]:
            return fts[:limite], f"fts5 (embeddings indisponíveis: {det['motivo']})"
        rotulo = f"{det['runtime']}:{det['modelo']}"
        try:
            q = self.embed([texto], det)[0]
        except (OSError, ValueError, urllib.error.URLError) as e:
            return fts[:limite], f"fts5 (falha ao consultar embeddings: {type(e).__name__})"
        if not raizes:
            return [], "híbrida"
        with self.e.lock:
            linhas = self.e.db.execute(
                "SELECT id, raiz, arquivo, linha_ini, linha_fim, texto, vetor FROM trechos WHERE escopo=? AND"
                " vetor IS NOT NULL AND vetor_modelo=? AND raiz IN (%s) LIMIT ?" % ",".join("?" * len(raizes)),
                (escopo, rotulo, *raizes, MAX_TRECHOS_VETOR)).fetchall()
        if not linhas:
            return fts[:limite], f"fts5 (índice sem vetores de {rotulo}: reindexe o projeto)"
        parcial = ""
        if len(linhas) >= MAX_TRECHOS_VETOR:  # nunca em silêncio: o rótulo diz que a busca foi parcial
            with self.e.lock:
                total = self.e.db.execute(
                    "SELECT COUNT(*) FROM trechos WHERE escopo=? AND vetor IS NOT NULL AND vetor_modelo=? AND raiz IN"
                    " (%s)" % ",".join("?" * len(raizes)), (escopo, rotulo, *raizes)).fetchone()[0]
            if total > len(linhas):
                parcial = f"; parcial: {len(linhas)} de {total} vetores — limite as raízes incluídas"
        sim = [(s, d) for s, d in ranquear(q, linhas, max(limite * 3, 20)) if s > 0.2]
        # Fusão por posição recíproca (RRF, k=60): robusta a escalas diferentes de bm25 e cosseno.
        pont, por_id = {}, {}
        for pos, d in enumerate(fts):
            pont[d["id"]] = pont.get(d["id"], 0) + 1 / (60 + pos)
            por_id[d["id"]] = d
        for pos, (s, d) in enumerate(sim):
            d.pop("vetor", None)
            pont[d["id"]] = pont.get(d["id"], 0) + 1 / (60 + pos)
            por_id.setdefault(d["id"], {**d, "similaridade": round(s, 4)})
        ordem = sorted(pont, key=lambda i: -pont[i])[:limite]
        return [por_id[i] for i in ordem], f"híbrida ({rotulo}{parcial})"
