# alfred_harness.py — o harness (harness/) exposto pelas rotas HTTP do alfred.
#
#   POST   /v1/harness/run                 executa uma subtarefa (request_id obrigatório)
#   GET    /v1/harness/escolhas/<id>       estado de uma decisão pendente
#   POST   /v1/harness/escolhas/<id>       decide: stop | rephrase | consult_other
#   DELETE /v1/harness/escolhas/<id>       cancela a decisão pendente
#
# O pedido HTTP nunca escolhe endpoint, destino, permissão ou validador: tudo isso
# vem da configuração do operador (ALFRED_HARNESS_CONFIG). Idempotência por
# request_id, orçamento por conversa e escolhas ficam em disco, numa pasta 0700
# (ALFRED_HARNESS_ESTADO), e sobrevivem a um restart do alfred.
#
# Modos (ALFRED_MODO): normal | privado | offline. Em privado e offline o harness
# não chama CLI frontier, não oferece destino com envio externo e nunca usa modelo
# remoto (Ollama `:cloud`) como fallback: nada da pergunta sai da máquina.
import dataclasses
import ipaddress
import os
import sys
import threading
from urllib.parse import urlsplit

AQUI = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(AQUI, "harness", "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from harness.contracts.config import HarnessConfig, RuntimeEndpoint  # noqa: E402
from harness.contracts.errors import (  # noqa: E402
    ChoiceAction, ErrorCode, HarnessError, HarnessStatus, sanitize_text,
)
from harness.contracts.protocols import CancelToken  # noqa: E402
from harness.contracts.result import HarnessResult, UserChoice  # noqa: E402
from harness.integration.bridge import present  # noqa: E402
from harness.integration.composition import build_dependencies  # noqa: E402
from harness.integration.store import FileChoiceStore  # noqa: E402
from harness.orchestration.harness import cancel_choice, execute_harness, resume_with_choice  # noqa: E402

ROTA = "/v1/harness/run"
ROTA_ESCOLHAS = "/v1/harness/escolhas/"
MODOS = ("normal", "privado", "offline")

# erro classificado -> (HTTP, tipo no formato OpenAI)
HTTP_ERRO = {
    ErrorCode.TIMEOUT: (504, "timeout_error"),
    ErrorCode.RATE_LIMIT: (429, "rate_limit_error"),
    ErrorCode.AUTH_FAILED: (502, "provider_authentication_error"),
    ErrorCode.BUDGET_EXHAUSTED: (429, "insufficient_quota"),
    ErrorCode.POLICY_BLOCKED: (403, "permission_error"),
    ErrorCode.POLICY_AMBIGUOUS: (409, "review_required"),
    ErrorCode.SETUP_REQUIRED: (503, "setup_required"),
    ErrorCode.MODEL_NOT_FOUND: (503, "setup_required"),
    ErrorCode.CANCELLED: (409, "cancelled"),
    ErrorCode.INVALID_RECORD: (400, "invalid_request_error"),
    ErrorCode.INVALID_CONFIG: (400, "invalid_request_error"),
    ErrorCode.CHOICE_INVALID: (404, "not_found"),
    ErrorCode.CHOICE_UNAUTHORIZED: (403, "permission_error"),
    ErrorCode.CHOICE_EXPIRED: (410, "choice_expired"),
    ErrorCode.CHOICE_CONSUMED: (409, "choice_consumed"),
    ErrorCode.CHOICE_TARGET_UNKNOWN: (400, "invalid_request_error"),
    ErrorCode.CHOICE_CONTEXT_MISMATCH: (409, "choice_context_mismatch"),
    ErrorCode.IDEMPOTENCY_CONFLICT: (409, "idempotency_conflict"),
}
POR_STATUS = {
    HarnessStatus.POLICY_BLOCKED: ErrorCode.POLICY_BLOCKED,
    HarnessStatus.REVIEW_REQUIRED: ErrorCode.POLICY_AMBIGUOUS,
    HarnessStatus.SETUP_REQUIRED: ErrorCode.SETUP_REQUIRED,
    HarnessStatus.CANCELLED: ErrorCode.CANCELLED,
}


class ErroPedido(Exception):
    """Pedido HTTP inválido: (status, mensagem, tipo)."""

    def __init__(self, codigo, msg, tipo="invalid_request_error"):
        super().__init__(msg)
        self.codigo, self.msg, self.tipo = codigo, msg, tipo


def _loopback(url):
    try:
        host = urlsplit(url).hostname or ""
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def aplicar_modo(config, modo):
    """privado/offline: nenhum destino com envio externo é oferecido."""
    if modo == "normal":
        return config
    return dataclasses.replace(config, choice_targets=tuple(t for t in config.choice_targets if not t.external_send))


def carregar_config(cfg):
    """A configuração do operador; sem arquivo, o padrão com o Ollama do alfred."""
    if getattr(cfg, "harness_config", ""):
        with open(cfg.harness_config, encoding="utf-8") as f:
            config = HarnessConfig.from_json(f.read())
    else:
        endpoints = ()
        if _loopback(cfg.ollama):
            endpoints = (RuntimeEndpoint("ollama-local", "ollama", cfg.ollama.rstrip("/")),)
        config = HarnessConfig(runtime_endpoints=endpoints)
    return aplicar_modo(config, getattr(cfg, "modo", "normal"))


def principal(res):
    """O código de erro que explica o resultado (o último erro registrado)."""
    if res.status in POR_STATUS:
        return POR_STATUS[res.status]
    return res.errors[-1].code if res.errors else ErrorCode.UNKNOWN


def http_de(res):
    """(status HTTP, corpo, cabeçalhos extras) de um HarnessResult."""
    corpo = present(res)
    if res.status in (HarnessStatus.SUCCESS, HarnessStatus.PRODUCED_UNCHECKED):
        corpo["object"] = "alfred.harness.resultado"
        return 200, corpo, {}
    if res.status is HarnessStatus.AWAITING_USER_CHOICE:
        corpo["object"] = "alfred.harness.decisao"
        corpo["decidir_em"] = ROTA_ESCOLHAS + res.user_choice_request.choice_id
        return 202, corpo, {}
    codigo = principal(res)
    status, tipo = HTTP_ERRO.get(codigo, (502, "server_error"))
    msg = next((e.message_sanitized for e in reversed(res.errors) if e.code is codigo), "") or codigo.value
    cabecalhos = {}
    ultimo = next((e for e in reversed(res.errors) if e.code is codigo), None)
    if status == 429 and ultimo is not None and ultimo.retry_after_s is not None:
        cabecalhos["Retry-After"] = str(int(ultimo.retry_after_s + 0.999))
    erro = {"message": sanitize_text(msg, 500), "type": tipo, "code": codigo.value}
    if res.install_suggestions:
        erro["sugestoes"] = list(res.install_suggestions)
    return status, {"error": erro, "alfred_harness": corpo}, cabecalhos


class _LogHarness:
    """Os logs JSON (já com allowlist) do harness vão para o log do alfred."""

    def __init__(self, log):
        self.log = log

    def write(self, texto):
        for linha in texto.splitlines():
            if linha.strip():
                self.log("harness:", linha)

    def flush(self):
        pass


class HarnessHTTP:
    def __init__(self, cfg, ponte, log):
        self.cfg, self.ponte, self.log = cfg, ponte, log
        self.modo = getattr(cfg, "modo", "normal")
        if self.modo not in MODOS:
            raise ValueError(f"ALFRED_MODO deve ser um de {MODOS}")
        self.config = carregar_config(cfg)
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
        self.estado = getattr(cfg, "harness_estado", "") or os.path.join(base, "alfred", "harness")
        os.makedirs(self.estado, mode=0o700, exist_ok=True)
        os.chmod(self.estado, 0o700)
        self._deps = {}
        self._lock = threading.Lock()

    def deps(self, ator):
        """Dependências por ator, criadas uma vez: reservas de memória, cache de
        hardware e budget precisam ser os mesmos entre pedidos concorrentes."""
        with self._lock:
            d = self._deps.get(ator)
            if d is None:
                d = build_dependencies(
                    self.config, self.estado, verified_actor_id=ator, cwd=self.ponte.dir,
                    log_stream=_LogHarness(self.log), frontier_enabled=self.modo == "normal",
                    executables={"claude": self.cfg.claude, "codex": self.cfg.codex})
                self._deps[ator] = d
            return d

    # ------------------------------------------------------------- execução
    @staticmethod
    def pedido(doc):
        if not isinstance(doc, dict):
            raise ErroPedido(400, "corpo deve ser objeto JSON")
        if "config" in doc:
            raise ErroPedido(400, "a configuração do harness é do operador (ALFRED_HARNESS_CONFIG), não do pedido")
        rid = doc.get("request_id")
        tarefa = doc.get("subtask")
        if not isinstance(rid, str) or not rid.strip() or len(rid) > 128:
            raise ErroPedido(400, "request_id obrigatório (string até 128 caracteres): é a chave de idempotência")
        if not isinstance(tarefa, str) or not tarefa.strip():
            raise ErroPedido(400, "subtask obrigatório")
        contexto = doc.get("clean_context", doc.get("contexto", ""))
        if not isinstance(contexto, str):
            raise ErroPedido(400, "clean_context deve ser texto")
        conversa = doc.get("conversation_id") or doc.get("conversa_id") or None
        if conversa is not None and (not isinstance(conversa, str) or len(conversa) > 128):
            raise ErroPedido(400, "conversation_id inválido")
        return rid.strip(), tarefa, contexto, conversa

    def executar(self, doc, ator, cancel=None):
        rid, tarefa, contexto, conversa = self.pedido(doc)
        return execute_harness(tarefa, contexto, self.config, self.deps(ator), request_id=rid,
                               cancel_token=cancel or CancelToken(), conversation_id=conversa or rid,
                               actor_id=ator)

    # ------------------------------------------------------------- escolhas
    def retomar(self, choice_id, doc, ator):
        if not isinstance(doc, dict):
            raise ErroPedido(400, "corpo deve ser objeto JSON")
        try:
            acao = ChoiceAction(doc.get("action"))
        except ValueError:
            raise ErroPedido(400, "action deve ser stop, rephrase ou consult_other") from None
        alvo = doc.get("selected_target")
        if alvo is not None and not isinstance(alvo, str):
            raise ErroPedido(400, "selected_target inválido")
        if acao is not ChoiceAction.CONSULT_OTHER:
            alvo = None
        deps = self.deps(ator)
        try:
            escolha = UserChoice(choice_id, ator, acao, alvo, deps.clock.now())
        except ValueError as e:
            raise ErroPedido(400, str(e)) from None
        return resume_with_choice(escolha, deps)

    def cancelar(self, choice_id, ator):
        s = FileChoiceStore(self.estado).get(choice_id)
        if s is None:
            raise ErroPedido(404, "decisão não existe", "not_found")
        if s.request.owner_actor_id not in (None, ator):
            raise ErroPedido(403, "decisão de outro usuário", "permission_error")
        return cancel_choice(choice_id, self.deps(ator))

    def estado_escolha(self, choice_id, ator):
        s = FileChoiceStore(self.estado).get(choice_id)
        if s is None or s.request.owner_actor_id not in (None, ator):
            raise ErroPedido(404, "decisão não existe", "not_found")
        doc = {"object": "alfred.harness.escolha", "choice_id": choice_id, "estado": s.state,
               "expira_em": s.request.expires_at.isoformat().replace("+00:00", "Z"),
               "pedido_pai": s.request.parent_request_id, "sinal": s.request.signal.value,
               "provedor": s.request.provider_id, "resumo_recusa": s.request.refusal_summary,
               "destinos": [{"target_id": t.target_id, "label": t.label, "provider": t.provider,
                             "model": t.model, "external_send": t.external_send, "cost_usd": t.cost_usd,
                             "cost_known": t.cost_known} for t in s.request.available_targets]}
        if s.child_result is not None:
            doc["resultado"] = present(s.child_result)
        return doc


# ------------------------------------------------------------- leituras da tela
def _custo(conhecido, sem_custo):
    """Custo agregado: número só quando nenhuma parcela é desconhecida."""
    return {"custo_usd": None if sem_custo else round(conhecido, 6), "custo_usd_conhecido": round(conhecido, 6),
            "chamadas_sem_custo": sem_custo}


def provedores(h, ator, ponte):
    """CLIs, runtimes, modelos e destinos — sem chamar modelo nenhum."""
    import time as _t
    from harness.runtimes.ollama import is_remote_model
    deps = h.deps(ator)
    runtimes = []
    for (runtime_id, endpoint_id), adapter in deps.registry.adapters().items():
        item = {"endpoint_id": endpoint_id, "runtime": runtime_id,
                "base_url": getattr(getattr(adapter, "endpoint", None), "base_url", None)}
        try:
            modelos = adapter.list_models(deadline=_t.monotonic() + 5)
            item.update(disponivel=True, modelos=[
                {"model_id": m.model_id, "quantization": m.quantization, "context_tokens": m.context_tokens,
                 "remoto": is_remote_model(m.model_id), "usado_no_fallback": not is_remote_model(m.model_id)}
                for m in modelos])
        except HarnessError as e:
            item.update(disponivel=False, modelos=[], erro=e.info.code.value)
        runtimes.append(item)
    det = h.config.refusal_detector
    return {"object": "alfred.harness.provedores", "modo": h.modo, "cli_frontier": h.config.cli.value,
            "frontier_habilitado": h.modo == "normal",
            "clis": {"claude": ponte.versao_claude(), "codex": ponte.versao_codex()},
            "runtimes": runtimes,
            "destinos": [{"target_id": t.target_id, "label": t.label, "kind": t.kind, "model": t.model_id,
                          "external_send": t.external_send, "cost_usd": t.cost_per_call_usd,
                          "cost_known": t.cost_per_call_usd is not None} for t in h.config.choice_targets],
            "classificador": {"configurado": det.model_id is not None, "model_id": det.model_id,
                              "endpoint_id": det.endpoint_id}}


def reservas(h, ator):
    import time as _t
    deps = h.deps(ator)
    inv = deps.hardware.inventory(refresh=False, deadline=_t.monotonic() + 10)
    agora = _t.monotonic()
    ativas = deps.selector.reservations.active() if hasattr(deps.selector, "reservations") else []
    return {"object": "alfred.harness.reservas",
            "reservas": [{"reservation_id": r.reservation_id, "device_id": r.device_id, "mib": r.mib,
                          "model": r.model_key, "expira_em_s": max(0, int(r.expires_at_mono - agora))} for r in ativas],
            "dispositivos": [{"id": d.id, "kind": d.kind, "free_mib": d.free_mib, "total_mib": d.total_mib,
                              "reservado_mib": sum(r.mib for r in ativas if r.device_id == d.id), "fonte": d.source}
                             for d in inv.devices],
            "observado_em": inv.observed_at.isoformat().replace("+00:00", "Z"), "avisos": list(inv.warnings)}


def orcamento(h, ator, conversa):
    if not conversa or len(conversa) > 128:
        raise ErroPedido(400, "informe ?conversa=<conversation_id>")
    snap = h.deps(ator).budget_ledger.budget_for(conversa, h.config).snapshot()
    return {"object": "alfred.harness.orcamento", "conversa": conversa,
            "chamadas": {"usadas": snap.calls_used, "maximo": snap.max_calls,
                         "restantes": max(0, snap.max_calls - snap.calls_used)},
            "tempo_s": {"usado": round(snap.seconds_used, 3), "total": snap.total_budget_s,
                        "restante": round(max(0.0, snap.total_budget_s - snap.seconds_used), 3)},
            **_custo(snap.cost_usd_known, snap.unknown_cost_calls), "teto_custo_usd": snap.max_cost_usd}


def decisoes(h, ator):
    store = FileChoiceStore(h.estado)
    agora = h.deps(ator).clock.now()
    pendentes = []
    for cid in store.choice_ids():
        s = store.get(cid)
        if s is None or s.state != "pending" or s.request.owner_actor_id not in (None, ator) \
                or s.request.expires_at <= agora:
            continue
        r = s.request
        pendentes.append({"choice_id": cid, "pedido_pai": r.parent_request_id, "provedor": r.provider_id,
                          "sinal": r.signal.value, "resumo_recusa": r.refusal_summary,
                          "expira_em": r.expires_at.isoformat().replace("+00:00", "Z"),
                          "criada_em": r.created_at.isoformat().replace("+00:00", "Z") if r.created_at else None,
                          "destinos": [{"target_id": t.target_id, "label": t.label, "external_send": t.external_send,
                                        "cost_usd": t.cost_usd, "cost_known": t.cost_known}
                                       for t in r.available_targets],
                          "decidir_em": ROTA_ESCOLHAS + cid})
    pendentes.sort(key=lambda d: d["criada_em"] or "")
    return {"object": "list", "data": pendentes}


def telemetria(h, ator, ponte):
    agregado = ponte.memoria.agregado() if ponte.memoria is not None else None
    metricas = h.deps(ator).metrics
    with ponte.lock:
        processo = {"chamadas": ponte.chamadas, "falhas": ponte.falhas, "em_voo": ponte.em_voo,
                    **_custo(ponte.custo, ponte.sem_custo)}
    snap = metricas.snapshot() if hasattr(metricas, "snapshot") else None
    return {"object": "alfred.harness.telemetria", "processo": processo, "historico": agregado,
            "harness": {"contadores": snap["counters"], "custo": snap["cost"]} if snap else None}


def ator_de(cfg, cliente):
    """Identidade do pedido. Com ALFRED_TOKEN, quem tem o token é o operador; sem
    token só esta máquina chega aqui. Nunca vem do corpo do pedido."""
    return "operador" if getattr(cfg, "token", "") else "local"


def harness_erro(e):
    """HarnessError -> (status, corpo) no formato OpenAI, sem vazar detalhe interno."""
    status, tipo = HTTP_ERRO.get(e.info.code, (500, "server_error"))
    return status, {"error": {"message": e.info.message_sanitized, "type": tipo, "code": e.info.code.value}}
