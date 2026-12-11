# alfred_eventos.py — barramento de eventos para o SSE (GET /v1/eventos).
#
# Cada assinante tem uma fila limitada; assinante lento perde eventos antigos em
# vez de travar quem publica. Eventos só levam ids e números: nunca pergunta,
# resposta, token ou chave.
import json
import queue
import re
import threading
import time

TIPOS = ("decisao_nova", "ticket_pronto", "fase", "orcamento_alerta", "config_alterada", "esteira",
         # Fase C (G35): eventos da conversa — só ids e estados
         "turno", "artefato", "indice", "aprovacao", "passo", "supervisao",
         # Fase S: ajuste da conversa (modo, pasta, modelo...) feito por menu, comando ou linguagem natural
         "ajuste", "navegador")


_ESTADOS_NAVEGADOR = frozenset(('indisponivel', 'fechado', 'oculto', 'visivel', 'aguardando_handoff'))


def _dados_navegador(dados):
    """Somente IDs e estado conhecido: URL, conteúdo e campos extras são recusados."""
    if not isinstance(dados, dict) or set(dados) - {'conversa_id', 'projeto_id', 'estado'}:
        raise ValueError('dados de navegador inválidos')
    cid, estado, pid = dados.get('conversa_id'), dados.get('estado'), dados.get('projeto_id')
    if (not isinstance(cid, str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,64}', cid)
            or not isinstance(estado, str) or estado not in _ESTADOS_NAVEGADOR
            or (pid is not None and (not isinstance(pid, str) or not re.fullmatch(r'p-[a-f0-9]{12}', pid)))):
        raise ValueError('dados de navegador inválidos')
    return dict(dados)


class Barramento:
    def __init__(self, tamanho=256):
        self._lock = threading.Lock()
        self._filas = []
        self.tamanho = tamanho
        self.seq = 0

    def assinar(self):
        q = queue.Queue(maxsize=self.tamanho)
        with self._lock:
            self._filas.append(q)
        return q

    def cancelar(self, q):
        with self._lock:
            if q in self._filas:
                self._filas.remove(q)

    def publicar(self, tipo, dados):
        if tipo not in TIPOS:
            raise ValueError(f"tipo de evento desconhecido: {tipo}")
        if tipo == 'navegador':
            dados = _dados_navegador(dados)
        with self._lock:
            self.seq += 1
            ev = {"id": self.seq, "tipo": tipo, "em": time.time(), "dados": dados}
            filas = list(self._filas)
        for q in filas:
            try:
                q.put_nowait(ev)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(ev)
                except (queue.Empty, queue.Full):
                    pass

    @staticmethod
    def sse(ev):
        return (f"id: {ev['id']}\nevent: {ev['tipo']}\ndata: {json.dumps(ev['dados'], ensure_ascii=False)}\n\n"
                ).encode("utf-8")
