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
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

AQUI = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(AQUI), "harness", "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from harness.contracts.config import HarnessConfig, RuntimeEndpoint  # noqa: E402
from harness.contracts.errors import (  # noqa: E402
    ChoiceAction, CliKind, ErrorCode, HarnessError, HarnessStatus, sanitize_text,
)
from harness.contracts.protocols import CancelToken  # noqa: E402
from harness.contracts.result import HarnessResult, UserChoice  # noqa: E402
from harness.integration.bridge import present  # noqa: E402
from harness.integration.composition import build_dependencies  # noqa: E402
from harness.integration.store import FileChoiceStore  # noqa: E402
from harness.orchestration.harness import FALHAS_SEM_GERACAO, cancel_choice, execute_harness, resume_with_choice  # noqa: E402
from alfred_config import (  # noqa: E402
    CEM_ANOS_S, POLITICAS_SANDBOX, ConfigLocal, ErroConfig, OrcamentoDiario, aplicar_preset, depende_reparo_local, gravar_atomico,
)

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


def _modelo_local_padrao(url):
    """(nome, MiB declarados) do primeiro modelo local de conversa (nem :cloud, nem de embedding) do Ollama em
    loopback — sem instalar nada. MiB = tamanho do blob informado pelo Ollama + 10% (None se o Ollama não informar)."""
    locais = modelos_ollama(url)
    return locais[0] if locais else (None, None)


RE_MODELO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,79}$")
# 2.3.0: modelos que o CLI aceita como nome curto (não há comando de listagem no CLI); campo livre para os demais.
MODELOS_CURADOS = {"claude": ["haiku", "sonnet", "opus", "fable"], "codex": ["gpt-6-luna", "gpt-6.2-sol"]}


def tags_ollama(url):
    """Lista /api/tags do Ollama em loopback, ou None se ele não responde."""
    import urllib.request
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=1.5) as r:
            doc = json.loads(r.read(4 * 1024 * 1024))
    except (OSError, ValueError):
        return None
    return [m for m in (doc.get("models") or []) if isinstance(m, dict)] if isinstance(doc, dict) else []


def modelos_ollama(url, tags=None):
    """[(nome, MiB declarados)] dos modelos locais de conversa do Ollama (nem :cloud, nem de embedding)."""
    from harness.runtimes.ollama import is_embedding_model, is_remote_model
    tags = tags_ollama(url) if tags is None else tags
    out = []
    for m in tags or []:
        nome = str(m.get("name") or "")
        if nome and not is_remote_model(nome) and not is_embedding_model(nome, m.get("details")):
            tam = m.get("size")
            out.append((nome, int(tam * 1.1 / (1024 * 1024)) + 1 if isinstance(tam, int) and tam > 0 else None))
    return out


def _ollama_do_config(config):
    return next((e for e in config.runtime_endpoints if e.runtime == "ollama" and _loopback(e.base_url)), None)


def aplicar_classificador(config, app, padrao):
    """2.3.0: a escolha feita em tela (app.classificador_modelo) manda; sem escolha, vale o que já estava —
    harness.json de quem configurou, ou o padrão de fábrica. 'auto' = primeiro modelo local; 'desligado'."""
    from harness.contracts.config import RefusalDetectorConfig
    app = app or {}
    escolha = app.get("classificador_modelo")
    if escolha is None and padrao and app.get("classificador_recusa", True) is False:
        escolha = "desligado"  # interruptor da 2.2.0
    if escolha is None:
        return config
    if escolha == "desligado":
        return dataclasses.replace(config, refusal_detector=RefusalDetectorConfig())
    ep = _ollama_do_config(config)
    if ep is None:
        return dataclasses.replace(config, refusal_detector=RefusalDetectorConfig())
    modelo = escolha
    if escolha == "auto":
        locais = modelos_ollama(ep.base_url)
        if not locais:
            return dataclasses.replace(config, refusal_detector=RefusalDetectorConfig())
        modelo = locais[0][0]
    endpoints = tuple(config.runtime_endpoints)
    eid = ep.endpoint_id
    if ep.models and modelo not in ep.models:
        # endpoint próprio do classificador: o do Ollama padrão restringe o complete() à lista dele
        endpoints += (RuntimeEndpoint("ollama-classificador", "ollama", ep.base_url, models=(modelo,)),)
        eid = "ollama-classificador"
    return dataclasses.replace(config, runtime_endpoints=endpoints, refusal_detector=RefusalDetectorConfig(
        model_id=modelo, endpoint_id=eid, semantic_scope=config.refusal_detector.semantic_scope or "suspicious_only"))


def config_com_modelos(config, modelos):
    """2.3.0: o modelo escolhido por provedor entra nos destinos de recusa e, no local, restringe o endpoint a
    ele (com a estimativa declarada se ninguém declarou). O modelo do CLI principal é aplicado no adaptador."""
    from harness.contracts.config import ModelRequirements
    modelos = dict(modelos or {})
    alvos = []
    for t in config.choice_targets:
        if t.kind == "frontier_cli" and t.cli is not None and modelos.get(t.cli.value):
            t = dataclasses.replace(t, model_id=modelos[t.cli.value])
        elif t.kind == "local_runtime" and modelos.get("local"):
            t = dataclasses.replace(t, model_id=modelos["local"])
        alvos.append(t)
    config = dataclasses.replace(config, choice_targets=tuple(alvos))
    local = modelos.get("local")
    ep = _ollama_do_config(config)
    if local and ep is not None:
        eps = tuple(dataclasses.replace(e, models=(local,)) if e.endpoint_id == ep.endpoint_id else e
                    for e in config.runtime_endpoints)
        config = dataclasses.replace(config, runtime_endpoints=eps)
        mib = dict(modelos_ollama(ep.base_url)).get(local)
        if mib:  # estimativa do modelo escolhido (mesma regra de fábrica: blob + 10%)
            config = dataclasses.replace(config, model_requirements=dataclasses.replace(
                config.model_requirements, estimated_memory_mib=mib))
    return config


def alvos_padrao(cfg, com_ollama, cli_principal="claude"):
    """Fase S (A3): sem onboarding, a instalação nova já oferece as saídas de uma recusa — o outro CLI de
    fronteira (se instalado) e um modelo local (se houver). Custo do CLI desconhecido, nunca zero."""
    from harness.contracts.config import ChoiceTargetConfig
    alvos = []
    for nome in ("codex", "claude"):
        if nome == cli_principal:
            continue  # quem recusou não é "outra IA"
        exe = getattr(cfg, nome, "") or nome
        if shutil.which(exe) or os.path.isfile(exe):
            alvos.append(ChoiceTargetConfig(target_id=f"{nome}-cli", kind="frontier_cli",
                                            label=f"{nome.capitalize()} CLI", external_send=True, cli=nome))
    if com_ollama:
        modelo, _ = _modelo_local_padrao(cfg.ollama)
        if modelo:
            alvos.append(ChoiceTargetConfig(target_id="local", kind="local_runtime", label=f"Modelo local ({modelo})",
                                            external_send=False, endpoint_id="ollama-local", model_id=modelo,
                                            cost_per_call_usd=0.0))
    return tuple(alvos)


def carregar_config(cfg, harness_doc=None, modo=None, app=None):
    """A configuração do operador: --harness-config, senão <config>/harness.json, senão
    o padrão com o Ollama do alfred. Decisões pendentes nunca expiram (política A5)."""
    if getattr(cfg, "harness_config", ""):
        with open(cfg.harness_config, encoding="utf-8") as f:
            config = HarnessConfig.from_json(f.read())
    elif harness_doc is not None:
        config = HarnessConfig.from_dict(harness_doc)
    else:
        endpoints, req = (), None
        if _loopback(cfg.ollama):
            # Fase S/2.3.1: sem harness.json (instalação nova) todos os modelos locais de conversa do Ollama entram;
            # a estimativa de memória de cada um é declarada por modelo nas dependências (blob + 10%, ver
            # HarnessHttp.deps). O harness continua somando KV cache + margem e conferindo a memória livre.
            modelo, _ = _modelo_local_padrao(cfg.ollama)
            endpoints = (RuntimeEndpoint("ollama-local", "ollama", cfg.ollama.rstrip("/")),)
        config = HarnessConfig(runtime_endpoints=endpoints, max_calls=None, total_budget_s=None)
        if req is not None:
            config = dataclasses.replace(config, model_requirements=req)
        if endpoints and modelo and (app or {}).get("classificador_recusa", True):
            # N3: com modelo local, o classificador semântico de recusa fica ligado por padrão — só nas respostas
            # que a heurística acha suspeitas (sem custo em toda resposta). harness.json manda sobre isto.
            from harness.contracts.config import RefusalDetectorConfig
            config = dataclasses.replace(config, refusal_detector=RefusalDetectorConfig(
                model_id=modelo, endpoint_id="ollama-local", semantic_scope="suspicious_only"))
        config = dataclasses.replace(config, choice_targets=alvos_padrao(cfg, bool(endpoints), config.cli.value))
    config = dataclasses.replace(config, choice_ttl_s=float(CEM_ANOS_S))
    padrao = not getattr(cfg, "harness_config", "") and harness_doc is None
    config = aplicar_classificador(config, app, padrao)
    return aplicar_modo(config, modo or getattr(cfg, "modo", "normal"))


def principal(res):
    """O código de erro que explica o resultado (o último erro registrado)."""
    if res.status in POR_STATUS:
        return POR_STATUS[res.status]
    return res.errors[-1].code if res.errors else ErrorCode.UNKNOWN


def config_recuperacao(cfg):
    """Somente config local cujo único erro é um modo de validação legado desconhecido.

    Não cria um harness utilizável: o chamador pode apresentar e corrigir a configuração,
    mas pedidos de modelo continuam indisponíveis até ela ser validada e gravada.
    """
    if getattr(cfg, "harness_config", ""):
        return None
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    estado = getattr(cfg, "harness_estado", "") or os.path.join(base, "alfred", "harness")
    pasta = getattr(cfg, "config_dir", "") or os.path.join(os.environ.get("XDG_CONFIG_HOME") or
                                                              os.path.expanduser("~/.config"), "alfred")
    local = ConfigLocal(pasta, estado)
    doc = local.harness_doc()
    if not isinstance(doc, dict) or doc.get("validator_mode") in (None, "none", "json", "python", "bash", "custom"):
        return None
    modo = doc.get("validator_mode")
    if not isinstance(modo, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", modo):
        return None
    try:
        validado = HarnessConfig.from_dict({**doc, "validator_mode": "none"})
    except HarnessError:
        return None
    def redigir(valor):
        if isinstance(valor, str):
            return sanitize_text(valor, 65536)
        if isinstance(valor, list):
            return [redigir(v) for v in valor]
        if isinstance(valor, dict):
            return {k: redigir(v) for k, v in valor.items()}
        return valor
    original_seguro = validado.to_dict()
    seguro = redigir(original_seguro)
    if seguro != original_seguro:
        return None  # nunca expor nem sobrescrever um possível segredo durante recuperação
    seguro["validator_mode"] = modo
    return local, seguro


def http_de(res, extra=None):
    """(status HTTP, corpo, cabeçalhos extras) de um HarnessResult."""
    corpo = present(res)
    if extra:
        corpo.update(extra)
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


class Andamento:
    """Fase atual e tentativas de cada pedido em execução (G02), a partir do log."""

    def __init__(self, barramento=None):
        self._lock = threading.Lock()
        self._d = {}
        self.barramento = barramento

    def registrar(self, rid, *, fase=None, tentativa=None):
        with self._lock:
            a = self._d.setdefault(rid, {"fase": "received", "tentativas": 0, "ultima": None})
            if fase:
                a["fase"] = fase
            if tentativa:
                a["tentativas"] += 1
                a["ultima"] = tentativa
            a["atualizado"] = time.time()
            copia = dict(a)
            if len(self._d) > 2000:  # memória limitada: some o mais antigo
                del self._d[min(self._d, key=lambda k: self._d[k].get("atualizado", 0))]
        if self.barramento is not None:
            self.barramento.publicar("fase", {"request_id": rid, **{k: copia[k] for k in ("fase", "tentativas")}})

    def get(self, rid):
        with self._lock:
            a = self._d.get(rid)
            return dict(a) if a else None


class _LogHarness:
    """Os logs JSON (já com allowlist) do harness vão para o log do alfred; fases e
    tentativas alimentam o andamento ao vivo."""

    def __init__(self, log, andamento=None):
        self.log, self.andamento = log, andamento

    def write(self, texto):
        for linha in texto.splitlines():
            if not linha.strip():
                continue
            if self.andamento is not None:
                try:
                    ev = json.loads(linha)
                    if ev.get("event") == "phase_change":
                        self.andamento.registrar(ev.get("correlation_id", ""), fase=ev.get("phase"))
                        continue  # fase vai para o andamento, não polui o log
                    if ev.get("event") == "attempt":
                        self.andamento.registrar(ev.get("correlation_id", ""),
                                                 tentativa={"fonte": ev.get("source"), "modelo": ev.get("model"),
                                                            "resultado": ev.get("error_code")})
                except ValueError:
                    pass
            self.log("harness:", linha)

    def flush(self):
        pass


RE_TESTE = re.compile(r"^test_[a-z0-9_]{1,40}\.py$")


def _chave(rid):
    return hashlib.sha256(rid.encode("utf-8")).hexdigest()[:40]


class HarnessHTTP:
    def __init__(self, cfg, ponte, log, barramento=None):
        self.cfg, self.ponte, self.log = cfg, ponte, log
        self.modo = getattr(cfg, "modo", "normal")
        if self.modo not in MODOS:
            raise ValueError(f"ALFRED_MODO deve ser um de {MODOS}")
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
        self.estado = getattr(cfg, "harness_estado", "") or os.path.join(base, "alfred", "harness")
        os.makedirs(self.estado, mode=0o700, exist_ok=True)
        os.chmod(self.estado, 0o700)
        pasta_cfg = getattr(cfg, "config_dir", "") or os.path.join(
            os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "alfred")
        self.local = ConfigLocal(pasta_cfg, self.estado)
        self.migracao_limites_erro = False
        if not getattr(cfg, "harness_config", ""):
            try:
                self.local.migrar_limites_legados(HarnessConfig.from_dict)
            except (ErroConfig, HarnessError, OSError, ValueError, TypeError):
                self.migracao_limites_erro = True
                self.log("migração dos limites antigos não pôde ser concluída; confira a configuração")
        self.app = self.local.app()
        self.presets = self.local.presets()
        self.config = carregar_config(cfg, self.local.harness_doc(), self.modo, self.app)
        # Sem --harness-config nem harness.json: a configuração é o padrão de fábrica, redetectável (N5)
        self.config_padrao = not getattr(cfg, "harness_config", "") and self.local.harness_doc() is None
        self.barramento = barramento
        self.andamento = Andamento(barramento)
        self.diario = OrcamentoDiario(self.estado)
        self.sandbox_factory = None  # testes injetam um sandbox falso
        self._deps = {}
        self._lock = threading.Lock()
        self._config_lock = threading.Lock()
        self._locais = None  # 2.3.1: [(nome, MiB)] do Ollama na última checagem (muda → dependências refeitas)

    def recarregar(self):
        """Presets, orçamento diário e política do sandbox valem sem reiniciar."""
        self.app = self.local.app()
        self.presets = self.local.presets()
        self.redetectar()

    def redetectar(self):
        """N5/N3: no padrão de fábrica, refaz a detecção do modelo local (e do classificador) sem reiniciar.
        Só troca as dependências quando algo mudou (modelo apareceu/sumiu, interruptor do classificador)."""
        novo = carregar_config(self.cfg, self.local.harness_doc(), self.modo, self.app)
        chave = lambda c: (c.runtime_endpoints, c.model_requirements, c.refusal_detector, c.choice_targets)  # noqa: E731
        with self._lock:
            if chave(novo) == chave(self.config):
                return False
            self.config = novo
            self._deps = {}
        return True

    def deps(self, ator, frontier=True, cli=None, modelos=()):
        """Dependências por ator (com/sem frontier e, D5, por CLI escolhido no turno), criadas uma
        vez: reservas de memória, cache de hardware, budget, idempotência e escolhas são os mesmos
        entre pedidos concorrentes e entre CLIs (a troca de modelo não reinicia saldo)."""
        frontier = frontier and self.modo == "normal"
        cli = cli if frontier else None
        modelos = tuple(sorted((k, v) for k, v in dict(modelos or ()).items() if v))
        base = self.deps(ator, frontier, None) if (cli is not None or modelos) else None
        estimativas = self.estimativas(self.config)  # fora do lock (consulta o Ollama)
        with self._lock:
            d = self._deps.get((ator, frontier, cli, modelos))
            if d is None:
                config = self.config if frontier else aplicar_modo(self.config, "privado")
                if cli is not None:
                    config = dataclasses.replace(config, cli=cli)
                if modelos:
                    config = config_com_modelos(config, dict(modelos))
                d = build_dependencies(
                    config, self.estado, verified_actor_id=ator, cwd=self.ponte.dir,
                    log_stream=_LogHarness(self.log, self.andamento), frontier_enabled=frontier,
                    executables={"claude": self.cfg.claude, "codex": self.cfg.codex},
                    model_overrides=estimativas)
                if base is not None:
                    d = dataclasses.replace(d, hardware=base.hardware, selector=base.selector,
                                            budget_ledger=base.budget_ledger, idempotency=base.idempotency,
                                            choice_store=base.choice_store, metrics=base.metrics)
                modelo_cli = dict(modelos).get(config.cli.value)
                if modelo_cli and d.frontier is not None and hasattr(d.frontier, "model"):
                    import copy
                    adaptador = copy.copy(d.frontier)   # o CLI principal com o modelo escolhido (--model)
                    adaptador.model = modelo_cli
                    d = dataclasses.replace(d, frontier=adaptador)
                self._deps[(ator, frontier, cli, modelos)] = d
            return d

    def estimativa_declarada(self):
        """O operador declarou estimated_memory_mib (harness.json ou --harness-config)? Então ela manda."""
        try:
            if getattr(self.cfg, "harness_config", ""):
                with open(self.cfg.harness_config, encoding="utf-8") as f:
                    doc = json.load(f)
            else:
                doc = self.local.harness_doc() or {}
        except (OSError, ValueError):
            return False
        return (doc.get("model_requirements") or {}).get("estimated_memory_mib") is not None

    def locais(self, forcar=False):
        """2.3.1: modelos locais de conversa do Ollama ([(nome, MiB)]); None = Ollama não respondeu. Lista
        diferente da anterior (modelo baixado/removido) refaz as dependências — sem reiniciar o app."""
        ep = _ollama_do_config(self.config)
        if ep is None:
            return None
        tags = tags_ollama(ep.base_url)
        atual = None if tags is None else tuple(modelos_ollama(ep.base_url, tags))
        with self._lock:
            if atual is not None and atual != self._locais:
                if self._locais is not None:
                    self._deps = {}
                self._locais = atual
        return list(atual) if atual is not None else None

    def estimativas(self, config):
        """{chave do modelo: ModelOverride} com a estimativa de memória de CADA modelo local (blob + 10%) quando o
        operador não declarou uma — "automático" escolhe o primeiro que cabe na memória livre (2.3.1)."""
        from harness.runtimes.registry import ModelOverride
        if self.estimativa_declarada():
            return None
        if self._locais is None:
            self.locais()
        mib = dict(self._locais or ())
        out = {}
        for ep in config.runtime_endpoints:
            if ep.runtime == "ollama" and _loopback(ep.base_url):
                for nome, m in mib.items():
                    if m:
                        out[f"ollama/{ep.endpoint_id}/{nome}"] = ModelOverride(estimated_memory_mib=m)
        return out or None

    def problema_local(self, modelos=None):
        """2.3.1: checagem ANTES da chamada quando a resposta precisa de modelo local. None = tudo certo; senão
        {"tipo", "msg"} com a explicação técnica (a conversa mostra a versão em português claro)."""
        ep = _ollama_do_config(self.config)
        if ep is None:
            return {"tipo": "sem_ollama", "msg": "setup_required: nenhum runtime local (Ollama) configurado"}
        locais = self.locais()
        if locais is None:
            return {"tipo": "sem_ollama", "msg": f"unavailable: o Ollama não respondeu em {ep.base_url}"}
        if not locais:
            return {"tipo": "sem_modelo", "msg": "setup_required: nenhum modelo local de conversa no Ollama "
                                                 "(modelos de embedding e :cloud não servem)"}
        escolhido = (modelos or {}).get("local")
        if escolhido and escolhido not in dict(locais):
            return {"tipo": "modelo_inexistente", "modelo": escolhido,
                    "msg": f"setup_required: o modelo local escolhido '{escolhido}' não está no Ollama"}
        return None

    def conversa_so_local(self, conversa):
        """A conversa está em "Só local"? (teto rígido: nada externo em nenhum caminho)."""
        e = getattr(self.ponte, "estudio", None)
        if e is None or not conversa:
            return False
        try:
            return e.conversa(conversa)["destino"] == "local"
        except Exception:  # noqa: BLE001 — conversa de outra origem (API) não tem destino
            return False

    @staticmethod
    def modelos_do_pedido(doc):
        """2.3.0: {'claude'|'codex'|'local': nome} escolhidos na conversa; nomes validados (o CLI confere o resto)."""
        m = doc.get("modelos")
        if m is None:
            return {}
        if not isinstance(m, dict) or set(m) - {"claude", "codex", "local"}:
            raise ErroPedido(400, "modelos deve ser {claude, codex, local: nome}")
        for k, v in m.items():
            if v is not None and (not isinstance(v, str) or not RE_MODELO.match(v)):
                raise ErroPedido(400, f"nome de modelo inválido para {k}: use letras, números e . _ : / @ + -")
        return {k: v for k, v in m.items() if v}

    def destino_do_pedido(self, doc, frontier):
        """D5: troca manual de modelo por turno. 'auto' = o preset decide; 'local' = sem frontier;
        'claude'/'codex' = esse CLI. Fora do modo normal, destino externo é recusado antes de qualquer envio."""
        destino = doc.get("destino") or "auto"
        if destino not in ("auto", "local", "claude", "codex"):
            raise ErroPedido(400, "destino deve ser auto, local, claude ou codex")
        if destino in ("claude", "codex"):
            if self.modo != "normal":
                raise ErroPedido(403, f"modo {self.modo}: destino externo ({destino}) recusado; nada foi enviado. "
                                      "Use destino local", "privacy_mode")
            if not frontier:
                raise ErroPedido(403, f"o preset desliga o frontier: destino {destino} recusado; nada foi enviado",
                                 "permission_error")
            return destino, True, CliKind(destino)
        if destino == "local":
            return destino, False, None
        return destino, frontier, None

    def preset(self, ident):
        return next((p for p in self.presets if p["id"] == ident), None)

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

    @staticmethod
    def testes_do_pedido(doc):
        testes = doc.get("testes") or []
        if not isinstance(testes, list) or len(testes) > 20:
            raise ErroPedido(400, "testes deve ser lista (até 20 arquivos)")
        out = {}
        for t in testes:
            if not isinstance(t, dict) or not RE_TESTE.match(str(t.get("nome", ""))) \
                    or not isinstance(t.get("conteudo"), str) or len(t["conteudo"]) > 65536:
                raise ErroPedido(400, "cada teste: {nome: test_*.py, conteudo: texto até 64 KiB}")
            out[t["nome"]] = t["conteudo"]
        return out

    def verificar_diario(self):
        est = self.diario.estado(self.app)
        if est["bloqueado"]:
            raise ErroPedido(429, f"orçamento diário esgotado ({est['percentual']}%): aumente o teto pela Caixa de "
                                  "decisões ou aguarde o próximo dia (UTC); nada foi enviado", "insufficient_quota")
        return est

    def contabilizar(self, rid, res):
        """Soma no orçamento diário uma vez por request_id (replay idempotente não conta)."""
        if res is None or not res.attempts:
            return
        marca = os.path.join(self.diario.pasta, "ids-" + datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        os.makedirs(marca, mode=0o700, exist_ok=True)
        try:
            os.close(os.open(os.path.join(marca, _chave(rid)), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            return
        antes = self.diario.estado(self.app)["percentual"]
        codigos = {c.value for c in FALHAS_SEM_GERACAO}
        nao_debitadas = sum(1 for a in res.attempt_log if a.outcome == "error" and a.error_code in codigos)
        debitadas = max(0, res.attempts - nao_debitadas)
        custos_gerados = [a.cost_usd for a in res.attempt_log
                          if not (a.outcome == "error" and a.error_code in codigos) and a.cost_usd is not None]
        custo_limite = (0.0 if not debitadas else
                        (sum(custos_gerados) if custos_gerados else res.cost_usd) if nao_debitadas else res.cost_usd)
        conhecidos = [a.cost_usd for a in res.attempt_log if a.cost_usd is not None]
        depois = self.diario.registrar(res.attempts, res.cost_usd, debitadas, custo_limite,
                                      sum(conhecidos) if conhecidos else None)
        est = self.diario.estado(self.app)
        if self.barramento is not None and est["percentual"] is not None:
            for limiar in (80, 100):
                if (antes or 0) < limiar <= est["percentual"]:
                    self.barramento.publicar("orcamento_alerta", {"escopo": "diario", "limiar": limiar,
                                                                  "percentual": est["percentual"]})
        return depois

    def executar(self, doc, ator, cancel=None):
        """(HarnessResult, extras) — extras = prova/execução no sandbox, preset aplicado."""
        rid, tarefa, contexto, conversa = self.pedido(doc)
        preset = None
        if doc.get("preset") is not None:
            preset = self.preset(str(doc["preset"]))
            if preset is None:
                raise ErroPedido(400, f"preset desconhecido: {doc['preset']}")
        testes = self.testes_do_pedido(doc)
        self.verificar_diario()
        base = self.config_conversa(conversa)
        config, frontier = (aplicar_preset(base, preset, self.modo) if preset
                            else (base, self.modo == "normal"))
        if self.conversa_so_local(conversa):
            # 2.3.1: "Só local" é teto rígido — trabalhador, juiz, reparo, fallback, troca: nada sai da máquina.
            if (doc.get("destino") or "auto") not in ("auto", "local"):
                raise ErroPedido(403, f"Só local: destino externo ({doc.get('destino')}) recusado; nada foi enviado",
                                 "privacy_mode")
            doc = {**doc, "destino": "local"}
        destino, frontier, cli = self.destino_do_pedido(doc, frontier)
        if destino == "local":
            # Não diagnosticar ausência de modelo com prazo/saldo já esgotado:
            # nesse caso nenhuma descoberta pode provar que o modelo sumiu.
            saldo = self.deps(ator, frontier, cli).budget_ledger.budget_for(conversa or rid, config).snapshot()
            if ((saldo.max_calls is not None and saldo.calls_used >= saldo.max_calls) or
                    (saldo.total_budget_s is not None and (saldo.seconds_debited if saldo.seconds_debited is not None else saldo.seconds_used) >= saldo.total_budget_s) or
                    (saldo.max_cost_usd is not None and (saldo.cost_usd_debited if saldo.cost_usd_debited is not None else saldo.cost_usd_known) >= saldo.max_cost_usd)):
                raise ErroPedido(429, "budget_exhausted: limite desta conversa atingido; nada foi enviado",
                                 "insufficient_quota")
            prob = self.problema_local(self.modelos_do_pedido(doc))
            if prob is not None:
                raise ErroPedido(503, prob["msg"], "local_" + prob["tipo"])
        if not frontier:
            config = dataclasses.replace(config, choice_targets=tuple(t for t in config.choice_targets
                                                                      if not t.external_send))
        if cli is not None:
            config = dataclasses.replace(config, cli=cli)
        modelos = self.modelos_do_pedido(doc)
        if modelos:
            config = config_com_modelos(config, modelos)
        extra_fp = {"preset": preset, "testes": testes} if (preset or testes) else None
        if modelos:
            extra_fp = {**(extra_fp or {}), "modelos": modelos}
        if destino != "auto":
            extra_fp = {**(extra_fp or {}), "destino": destino}
        res = execute_harness(tarefa, contexto, config, self.deps(ator, frontier, cli, modelos), request_id=rid,
                              cancel_token=cancel or CancelToken(), conversation_id=conversa or rid,
                              actor_id=ator, idempotency_extra=extra_fp)
        self.contabilizar(rid, res)
        extras = self.extras(rid)
        if extras is None:
            extras = {"preset": preset["id"] if preset else None}
            if preset and preset.get("prova") and res.valid and res.output is not None:
                extras["prova"] = self.provar(rid, res.output, testes, bool(preset.get("executar")))
            self.salvar_extras(rid, extras, testes, res.output if res.valid else None)
        else:
            extras.pop("_testes", None)
            extras.pop("_artefato", None)
        if res.status is HarnessStatus.AWAITING_USER_CHOICE and self.barramento is not None:
            self.barramento.publicar("decisao_nova", {"choice_id": res.user_choice_request.choice_id,
                                                      "request_id": rid})
        return res, extras

    def config_conversa(self, conversa):
        """Limites removidos por escolha explícita nesta conversa; presets ainda restringem."""
        e = getattr(self.ponte, "estudio", None)
        if conversa and e is not None and e.pref("limites_liberados:" + conversa, False):
            return dataclasses.replace(self.config, max_calls=None, total_budget_s=None, max_cost_usd=None)
        return self.config

    # --------------------------------------------------- extras persistidos
    def _arq_extras(self, rid):
        pasta = os.path.join(self.estado, "extras")
        os.makedirs(pasta, mode=0o700, exist_ok=True)
        return os.path.join(pasta, _chave(rid) + ".json")

    def salvar_extras(self, rid, extras, testes, artefato):
        gravar_atomico(self._arq_extras(rid), {**extras, "_testes": testes, "_artefato": artefato})

    def extras(self, rid, internos=False):
        try:
            with open(self._arq_extras(rid), encoding="utf-8") as f:
                doc = json.load(f)
        except FileNotFoundError:
            return None
        return doc if internos else {k: v for k, v in doc.items() if not k.startswith("_")}

    def resultado(self, rid):
        """G17: reabrir o resultado de um pedido pelo request_id."""
        from harness.integration.store import FileIdempotencyStore
        if not isinstance(rid, str) or not rid or len(rid) > 128:
            raise ErroPedido(404, "pedido não existe", "not_found")
        res = FileIdempotencyStore(self.estado).get("req:" + rid)
        if res is None:
            a = self.andamento.get(rid)
            if a is not None:
                return 202, {"object": "alfred.harness.andamento", "request_id": rid, **a}, {}
            raise ErroPedido(404, "pedido não existe (ou ainda não começou)", "not_found")
        return http_de(res, self.extras(rid) or {})

    # ----------------------------------------------------------- sandbox
    def _sandbox(self):
        if self.sandbox_factory is not None:
            return self.sandbox_factory(self.app["sandbox"]), None
        from harness.execution.isolation import ContainerSandbox, ExecutionLimits
        sb = self.app["sandbox"]
        engine = sb["engine"] or next((e for e in ("podman", "docker") if shutil.which(e)), None)
        if engine is None or not shutil.which(engine):
            return None, {"estado": "indisponivel", "motivo": "nenhum engine de container (podman ou docker)",
                          "sugestao": "instale o podman (rootless) — não é instalado automaticamente"}
        try:
            ok = subprocess.run([engine, "image", "inspect", sb["imagem"]], capture_output=True,
                                timeout=20).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        if not ok:
            return None, {"estado": "indisponivel", "motivo": f"imagem {sb['imagem']} não está baixada",
                          "sugestao": f"{engine} pull {sb['imagem']} (não executado automaticamente)"}
        return ContainerSandbox(sb["imagem"], engine=engine,
                                limits=ExecutionLimits(timeout_s=sb["timeout_s"], memory_mib=sb["memoria_mib"])), None

    def provar(self, rid, artefato, testes, executar, aprovado=False):
        """Testes do usuário contra o artefato, no sandbox isolado (rede desligada,
        sem privilégio). Política: manual exige aprovação; testes_verdes só executa o
        artefato se os testes passarem; automática executa direto."""
        politica = self.app["sandbox"]["politica"]
        if politica == "manual" and not aprovado:
            return {"estado": "aguardando_aprovacao", "politica": politica,
                    "aprovar_em": f"/v1/harness/run/{rid}/provar"}
        if not testes:
            return {"estado": "sem_testes", "politica": politica}
        sandbox, problema = self._sandbox()
        if problema is not None:
            return {**problema, "politica": politica}
        import time as _t
        limite = self.app["sandbox"]["timeout_s"] + 10
        arquivos = {"artefato.py": artefato.encode("utf-8"), **{n: c.encode("utf-8") for n, c in testes.items()}}
        r = sandbox.run(["python", "-m", "unittest", "discover", "-s", "/work", "-p", "test_*.py"], arquivos,
                        deadline=_t.monotonic() + limite, cancel=CancelToken())
        verde = r.exit_code == 0 and not r.timed_out
        prova = {"estado": "verde" if verde else "vermelho", "politica": politica, "timeout": r.timed_out,
                 "saida": sanitize_text((r.stderr or r.stdout)[-2000:], 2000)}
        if executar:
            if politica == "testes_verdes" and not verde:
                prova["execucao"] = {"estado": "barrada", "motivo": "testes vermelhos (política: só com testes verdes)"}
            else:
                e = sandbox.run(["python", "/work/artefato.py"], arquivos, deadline=_t.monotonic() + limite,
                                cancel=CancelToken())
                prova["execucao"] = {"estado": "executada", "exit_code": e.exit_code, "timeout": e.timed_out,
                                     "stdout": sanitize_text(e.stdout[-4000:], 4000),
                                     "stderr": sanitize_text(e.stderr[-2000:], 2000)}
        return prova

    def provar_aprovado(self, rid):
        """POST /v1/harness/run/<rid>/provar — aprovação humana da política manual."""
        interno = self.extras(rid, internos=True)
        if interno is None or not interno.get("_artefato"):
            raise ErroPedido(404, "nada a provar para este pedido (sem artefato válido)", "not_found")
        preset = self.preset(interno.get("preset") or "") or {}
        prova = self.provar(rid, interno["_artefato"], interno.get("_testes") or {}, bool(preset.get("executar")),
                            aprovado=True)
        interno["prova"] = prova
        gravar_atomico(self._arq_extras(rid), interno)
        self.local.auditar({"evento": "sandbox_aprovado", "request_id_hash": _chave(rid), "estado": prova["estado"]})
        return {"object": "alfred.harness.prova", "request_id": rid, "prova": prova}

    # ------------------------------------------------------------- presets
    def presets_info(self, ator):
        """G01: presets com aviso de dependência de reparo local."""
        import time as _t
        try:
            modelos = self.deps(ator).registry.list_models(deadline=_t.monotonic() + 5)
        except HarnessError:
            modelos = []
        local = bool(modelos)
        return {"object": "list", "data": [
            {**p, "depende_reparo_local": depende_reparo_local(p), "reparo_local_disponivel": local,
             "aviso": (None if local or not depende_reparo_local(p) else
                       "este preset depende de reparo/execução local e não há modelo local compatível: "
                       "o frontier não é chamado de novo; sem modelo local a resposta inválida não é reparada")}
            for p in self.presets]}

    # -------------------------------------------------------- configuração
    def config_efetiva(self):
        """G07: configuração efetiva, sem segredos."""
        chaves = getattr(self.cfg, "chaves", None) or {}
        campos = ("max_calls", "total_budget_s", "max_cost_usd")
        try:
            salvo = self.local.harness_doc() if not getattr(self.cfg, "harness_config", "") else None
            gravada = HarnessConfig.from_dict(salvo) if isinstance(salvo, dict) else self.config
        except (HarnessError, ErroConfig, ValueError, TypeError):
            gravada = self.config
        limites = {k: getattr(gravada, k) for k in campos}
        return {"object": "alfred.config", "modo": self.modo, "app": self.app, "harness": self.config.to_dict(),
                "limites_harness_gravados": limites,
                "presets": self.presets, "perfis": self.local.perfis(),
                "token_configurado": bool(getattr(self.cfg, "token", "")),
                "chaves_api": {k: bool(v) for k, v in chaves.items()},
                "decisor_configurado": False,
                "redacao_segredos": "sempre ligada (chaves, tokens, senhas, chaves privadas, JWT)",
                "sandbox_rede": "desligada (travada)",
                "caminhos": {"config": self.local.pasta, "estado": self.estado}}

    def modo_navegador(self):
        """Nunca relaxa o modo em execução nem uma alteração pendente."""
        with self.local.trava_modo:
            pendente = self.local.app()['modo']
            if 'offline' in (self.modo, pendente):
                return 'offline'
            if 'privado' in (self.modo, pendente):
                return 'privado'
            return 'normal' if self.modo == pendente == 'normal' else None

    def salvar_config(self, doc):
        """G08: grava tudo ou nada. Modo e harness exigem reiniciar o sidecar."""
        limites_escolhidos = None
        try:
            with self._config_lock, self.local.trava_modo:
                if isinstance(doc, dict) and "limites_harness" in doc:
                    limites = doc["limites_harness"]
                    campos = {"max_calls", "total_budget_s", "max_cost_usd"}
                    if set(doc) != {"limites_harness"} or not isinstance(limites, dict) or set(limites) != campos:
                        raise ErroConfig("envie apenas os três limites do harness")
                    if getattr(self.cfg, "harness_config", ""):
                        raise ErroConfig("os limites são controlados pelo arquivo indicado em --harness-config; altere esse arquivo")
                    limites_escolhidos = dict(limites)
                    # Preservar inclusive alterações já gravadas que aguardam reinício.
                    base = self.local.harness_doc()
                    if base is None:
                        # Não gravar como padrão permanente as restrições temporárias do modo privado.
                        base = carregar_config(self.cfg, None, "normal", self.app).to_dict()
                    doc = {"harness": {**base, **limites}}
                mudou, reiniciar = self.local.salvar(doc, HarnessConfig.from_dict)
                if limites_escolhidos is not None:
                    try:
                        gravar_atomico(os.path.join(self.local.pasta, "origem-limites-harness.json"), {
                            k: {"origem": "explicito", "valor": v} for k, v in limites_escolhidos.items()})
                    except Exception:  # noqa: BLE001 — na ausência de origem, futuras migrações preservam o valor
                        self.log("não foi possível registrar a origem dos limites")
        except ErroConfig as e:
            raise ErroPedido(400, str(e)) from None
        except HarnessError as e:
            raise ErroPedido(400, f"harness inválido: {e.info.message_sanitized}") from None
        if not reiniciar:
            self.recarregar()
        if self.barramento is not None:
            self.barramento.publicar("config_alterada", {"secoes": mudou, "reiniciar": reiniciar})
        return {"object": "alfred.config.gravada", "secoes": mudou, "reiniciar": reiniciar}

    def perfil(self, acao, nome):
        try:
            if acao == "salvar":
                self.local.salvar_perfil(nome)
                return {"object": "alfred.config.perfil", "perfil": nome, "salvo": True}
            mudou, reiniciar = self.local.aplicar_perfil(nome, HarnessConfig.from_dict)
        except ErroConfig as e:
            raise ErroPedido(400, str(e)) from None
        if not reiniciar:
            self.recarregar()
        return {"object": "alfred.config.perfil", "perfil": nome, "aplicado": True, "secoes": mudou,
                "reiniciar": reiniciar}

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
        if acao is ChoiceAction.CONSULT_OTHER:
            self.verificar_diario()
        deps = self.deps(ator)
        try:
            escolha = UserChoice(choice_id, ator, acao, alvo, deps.clock.now())
        except ValueError as e:
            raise ErroPedido(400, str(e)) from None
        res = resume_with_choice(escolha, deps)
        self.contabilizar(res.request_id, res)
        return res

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
               "pergunta": s.context.task,  # G18: só para o dono (checado acima)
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
    h.redetectar()  # N5: abrir as Opções (que leem esta rota) já percebe um modelo local novo
    det = h.config.refusal_detector
    # Lacuna 19: UMA fonte para "modelo local disponível" — os runtimes que o harness usa de fato no
    # fallback/reparo. O /healthz mede outra coisa (a URL --ollama da bridge OpenAI-compatível).
    locais = [m["model_id"] for r in runtimes if r.get("disponivel") for m in r["modelos"] if not m["remoto"]]
    local = {"disponivel": bool(locais), "modelos": locais,
             "motivo": None if locais else ("nenhum runtime local configurado" if not runtimes else
                                            "runtime local fora do ar ou sem modelo local baixado")}
    return {"object": "alfred.harness.provedores", "modo": h.modo, "cli_frontier": h.config.cli.value,
            "local": local,
            "frontier_habilitado": h.modo == "normal",
            "clis": {"claude": {"versao": ponte.versao_claude(), "login": login_cli(h.cfg.claude, "claude")},
                     "codex": {"versao": ponte.versao_codex(), "login": login_cli(h.cfg.codex, "codex")}},
            "runtimes": runtimes,
            "destinos": [{"target_id": t.target_id, "label": t.label, "kind": t.kind, "model": t.model_id,
                          "external_send": t.external_send, "cost_usd": t.cost_per_call_usd,
                          "cost_known": t.cost_per_call_usd is not None} for t in h.config.choice_targets],
            "classificador": {"configurado": det.model_id is not None, "model_id": det.model_id,
                              "endpoint_id": det.endpoint_id, "escopo": det.semantic_scope,
                              "escolha": h.app.get("classificador_modelo"),
                              "origem": "tela" if h.app.get("classificador_modelo") is not None else (
                                  "padrão" if getattr(h, "config_padrao", False) else "harness.json"),
                              "opcoes": [n for n, _ in modelos_ollama(_ollama_do_config(h.config).base_url)]
                              if _ollama_do_config(h.config) else [],
                              "padrao": bool(getattr(h, "config_padrao", False)),
                              "interruptor": bool(h.app.get("classificador_recusa", True)),
                              "motivo": None if det.model_id else (
                                  "desligado nas Opções" if h.app.get("classificador_modelo") == "desligado" or (
                                      getattr(h, "config_padrao", False) and not h.app.get("classificador_recusa", True)) else
                                  "sem modelo local detectado (resposta evasiva aparece como incerta, com as saídas)"
                                  if h.app.get("classificador_modelo") == "auto" else
                                  "sem modelo local (resposta evasiva aparece como incerta, com as saídas)"
                                  if getattr(h, "config_padrao", False) else "não configurado no harness.json")}}


def reservas(h, ator):
    import time as _t
    deps = h.deps(ator)
    inv = deps.hardware.inventory(refresh=False, deadline=_t.monotonic() + 10)
    agora = _t.monotonic()
    ativas = deps.selector.reservations.active() if hasattr(deps.selector, "reservations") else []
    from harness.models.tiers import resolve_tier
    try:
        tier = resolve_tier(inv, margin_mib=h.config.resources.memory_margin_mib,
                            allow_cpu=h.config.resources.allow_cpu)
        tier_doc = {"tier": tier.tier.value, "dispositivo": tier.device_id, "utilizavel_mib": tier.usable_mib,
                    "base": tier.basis, "avisos": list(tier.warnings), "indicativo": True}
    except HarnessError as e:
        tier_doc = {"erro": e.info.code.value}
    rejeicoes = [{"modelo": r.model_key, "motivo": r.reason}
                 for r in getattr(deps.selector, "last_rejections", [])][-20:]
    return {"object": "alfred.harness.reservas", "tier": tier_doc, "rejeicoes": rejeicoes,
            "reservas": [{"reservation_id": r.reservation_id, "device_id": r.device_id, "mib": r.mib,
                          "model": r.model_key, "expira_em_s": max(0, int(r.expires_at_mono - agora))} for r in ativas],
            "dispositivos": [{"id": d.id, "kind": d.kind, "free_mib": d.free_mib, "total_mib": d.total_mib,
                              "reservado_mib": sum(r.mib for r in ativas if r.device_id == d.id), "fonte": d.source}
                             for d in inv.devices],
            "observado_em": inv.observed_at.isoformat().replace("+00:00", "Z"), "avisos": list(inv.warnings)}


def orcamento(h, ator, conversa):
    if not conversa:
        # G20: todas as conversas com saldo gravado
        ledger = h.deps(ator).budget_ledger
        itens = []
        for conv, snap in (ledger.conversations() if hasattr(ledger, "conversations") else []):
            itens.append({"conversa": conv, "chamadas": {"usadas": snap.calls_used, "maximo": snap.max_calls},
                          **_custo(snap.cost_usd_known, snap.unknown_cost_calls)})
        return {"object": "list", "data": sorted(itens, key=lambda d: d["conversa"]), "diario": h.diario.estado(h.app)}
    if len(conversa) > 128:
        raise ErroPedido(400, "conversa inválida")
    snap = h.deps(ator).budget_ledger.budget_for(conversa, h.config_conversa(conversa)).snapshot()
    return {"object": "alfred.harness.orcamento", "conversa": conversa,
            "chamadas": {"usadas": snap.calls_used, "maximo": snap.max_calls,
                         "restantes": max(0, snap.max_calls - snap.calls_used) if snap.max_calls is not None else None},
            "tempo_s": {"usado": round(snap.seconds_used, 3),
                        "debitado": round(snap.seconds_debited if snap.seconds_debited is not None else snap.seconds_used, 3),
                        "total": snap.total_budget_s,
                        "restante": round(max(0.0, snap.total_budget_s - (snap.seconds_debited if snap.seconds_debited is not None else snap.seconds_used)), 3) if snap.total_budget_s is not None else None},
            **_custo(snap.cost_usd_known, snap.unknown_cost_calls), "teto_custo_usd": snap.max_cost_usd,
            "custo_debitado_conhecido_usd": snap.cost_usd_debited if snap.cost_usd_debited is not None else snap.cost_usd_known}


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


def telemetria(h, ator, ponte, desde=None, ate=None):
    agregado = ponte.memoria.agregado(desde, ate) if ponte.memoria is not None else None
    metricas = h.deps(ator).metrics
    with ponte.lock:
        processo = {"chamadas": ponte.chamadas, "falhas": ponte.falhas, "em_voo": ponte.em_voo,
                    **_custo(ponte.custo, ponte.sem_custo)}
    snap = metricas.snapshot() if hasattr(metricas, "snapshot") else None
    return {"object": "alfred.harness.telemetria", "processo": processo, "historico": agregado,
            "harness": {"contadores": snap["counters"], "custo": snap["cost"]} if snap else None,
            "periodo": {"desde": desde, "ate": ate}, "diario": h.diario.estado(h.app)}


_LOGIN_CACHE = {}
_LOGIN_LOCK = threading.Lock()


def login_cli(exe, tipo, ttl=60):
    """G06: o CLI está logado? True/False/None (desconhecido). Não chama modelo:
    `claude auth status` (JSON loggedIn) e `codex login status` (código de saída)."""
    agora = time.monotonic()
    with _LOGIN_LOCK:
        c = _LOGIN_CACHE.get((exe, tipo))
        if c and agora - c[0] < ttl:
            return c[1]
    argv = [exe, "auth", "status"] if tipo == "claude" else [exe, "login", "status"]
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "XDG_CONFIG_HOME", "CODEX_HOME")}
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=10, env=env, stdin=subprocess.DEVNULL)
        if tipo == "claude":
            try:
                valor = bool(json.loads(r.stdout).get("loggedIn"))
            except ValueError:
                valor = None if r.returncode not in (0, 1) else r.returncode == 0 and "logged in" in r.stdout.lower()
        else:
            valor = r.returncode == 0 and "logged in" in (r.stdout + r.stderr).lower()
    except (OSError, subprocess.TimeoutExpired):
        valor = None
    with _LOGIN_LOCK:
        _LOGIN_CACHE[(exe, tipo)] = (agora, valor)
    return valor


def rotas_extras(handler, h, ator, metodo, rota, consulta):
    """Rotas do grupo 2 (B3): esteiras, diagnóstico, validadores, orçamento diário."""
    if metodo == "GET" and rota == "/v1/harness/validadores":
        return 200, validadores(h), {}
    if rota == "/v1/harness/diagnostico":
        return 200, diagnostico(h, ator, handler.ponte), {}
    if metodo == "GET" and rota == "/v1/harness/orcamento-diario":
        return 200, {"object": "alfred.harness.orcamento_diario", **h.diario.estado(h.app),
                     "auditoria": [a for a in h.local.auditoria(50) if a.get("evento") == "teto_aumentado"]}, {}
    if metodo == "POST" and rota == "/v1/harness/orcamento-diario/aumento":
        doc = handler.corpo()
        if doc is None:
            return None
        return 200, aumentar_teto(h, doc), {}
    if rota.startswith("/v1/backlog/"):
        doc = handler.corpo() if metodo == "POST" else {}
        if doc is None:
            return None
        return esteira(h, rota.rsplit("/", 1)[-1], doc, consulta)
    return None


def validadores(h):
    """G09/G21/G26: o que valida cada saída e se o sandbox pode rodar."""
    sb = h.app["sandbox"]
    engine = sb["engine"] or next((e for e in ("podman", "docker") if shutil.which(e)), None)
    imagem = False
    if engine and shutil.which(engine):
        try:
            imagem = subprocess.run([engine, "image", "inspect", sb["imagem"]], capture_output=True,
                                    timeout=20).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            imagem = False
    disponivel = bool(engine and shutil.which(engine) and imagem)
    return {"object": "alfred.harness.validadores", "modo_padrao": h.config.validator_mode.value,
            "validadores": {"none": True, "json": True, "python": True, "bash": bool(shutil.which("bash")),
                            "schema": True, "funcional": disponivel},
            "decisor_configurado": False,
            "sandbox": {"engine": engine if engine and shutil.which(engine) else None, "imagem": sb["imagem"],
                        "imagem_presente": imagem, "disponivel": disponivel, "politica": sb["politica"],
                        "politicas": list(POLITICAS_SANDBOX), "rede": "desligada (travada)", "privilegiado": False,
                        "socket_docker": False, "limites": {"memoria_mib": sb["memoria_mib"], "timeout_s": sb["timeout_s"],
                                                            "pids": 64, "cpus": 1.0},
                        "sugestao": None if disponivel else (
                            "instale o podman (rootless)" if not engine else
                            f"{engine} pull {sb['imagem']} (não executado automaticamente)")}}


def diagnostico(h, ator, ponte):
    """G11: checagens só de leitura, cada uma com próximo passo."""
    itens = []

    def item(nome, ok, detalhe, proximo=None):
        itens.append({"item": nome, "ok": ok, "detalhe": detalhe, "proximo_passo": None if ok else proximo})
    for tipo, exe in (("claude", h.cfg.claude), ("codex", h.cfg.codex)):
        versao = ponte.versao_claude() if tipo == "claude" else ponte.versao_codex()
        presente = not str(versao).startswith("indisponível")
        item(f"cli_{tipo}", presente, versao, f"instale o {tipo} CLI (não é instalado automaticamente)")
        if presente:
            login = login_cli(exe, tipo)
            item(f"login_{tipo}", bool(login), {True: "logado", False: "sem login", None: "desconhecido"}[login],
                 "rode `claude` e faça login" if tipo == "claude" else "rode `codex login`")
    prov = provedores(h, ator, ponte)
    for r in prov["runtimes"]:
        item(f"runtime_{r['endpoint_id']}", r.get("disponivel", False),
             f"{len(r.get('modelos', []))} modelo(s)" if r.get("disponivel") else r.get("erro", "indisponível"),
             f"inicie o {r['runtime']} em {r.get('base_url')}")
    v = validadores(h)["sandbox"]
    item("sandbox", v["disponivel"], f"{v['engine'] or 'sem engine'} / {v['imagem']}", v["sugestao"])
    for nome, caminho in (("pasta_estado", h.estado), ("pasta_config", h.local.pasta)):
        try:
            modo = oct(os.stat(caminho).st_mode & 0o777)
            item(nome, modo == "0o700", f"{caminho} {modo}", f"chmod 700 {caminho}")
        except OSError as e:
            item(nome, False, str(e), f"verifique {caminho}")
    item("modo", True, h.modo)
    d = h.diario.estado(h.app)
    item("orcamento_diario", not d["bloqueado"], "sem teto" if d["sem_teto"] else f"{d['percentual']}%",
         "aumente o teto pela Caixa de decisões")
    sugestoes = []
    try:
        from harness.runtimes.provisioning import diagnose
        snap = h.deps(ator).registry.discover(deadline=time.monotonic() + 5)
        sugestoes = list(diagnose(snap, h.config.model_requirements).suggestions)
    except Exception:  # noqa: BLE001 — diagnóstico nunca derruba
        pass
    return {"object": "alfred.harness.diagnostico", "itens": itens, "ok": all(i["ok"] for i in itens),
            "sugestoes": sugestoes}


def aumentar_teto(h, doc):
    """G25: aumento do teto diário pela Caixa de decisões, com auditoria."""
    if not isinstance(doc, dict) or not isinstance(doc.get("motivo"), str) or not doc["motivo"].strip():
        raise ErroPedido(400, "informe o motivo do aumento (fica na auditoria)")
    novo = {}
    for campo in ("limite_usd", "limite_chamadas"):
        if doc.get(campo) is not None:
            novo["orcamento_diario_" + ("usd" if campo == "limite_usd" else "chamadas")] = doc[campo]
    if not novo:
        raise ErroPedido(400, "informe limite_usd e/ou limite_chamadas")
    antes = {k: h.app.get(k) for k in novo}
    for k, v in novo.items():
        if antes[k] is not None and v is not None and v < antes[k]:
            raise ErroPedido(400, "aumento não pode reduzir o teto (use as Configurações)")
    try:
        h.local.salvar({"app": novo}, HarnessConfig.from_dict)
    except ErroConfig as e:
        raise ErroPedido(400, str(e)) from None
    h.recarregar()
    h.local.auditar({"evento": "teto_aumentado", "antes": antes, "depois": novo, "motivo": doc["motivo"][:300]})
    return {"object": "alfred.harness.orcamento_diario", **h.diario.estado(h.app)}


def esteira(h, acao, doc, consulta):
    """G10/G28: controlador de backlog. Concluir exige checagens verdes (o próprio
    controlador roda os gates) e confirmação humana explícita."""
    repo = doc.get("repo") or (consulta.get("repo") or [""])[0]
    permitidos = list(h.app.get("esteiras") or [])
    if not repo and permitidos:
        repo = permitidos[0]
    if repo not in permitidos:
        raise ErroPedido(403, "repositório fora da lista de esteiras das Configurações", "permission_error")
    py = shutil.which("python3")
    ctl = os.path.join(AQUI, "esteiras", "alfred_backlog.py")
    if not py or not os.path.isfile(ctl):
        raise ErroPedido(503, "esteiras indisponíveis: precisa do python3 do sistema e de esteiras/alfred_backlog.py",
                         "setup_required")
    argv = [py, ctl, "--repo", repo]
    if acao == "status":
        argv.append("status")
    elif acao in ("iniciar", "retomar"):
        argv.append("iniciar")
    elif acao == "pausar":
        if not doc.get("id") or not str(doc.get("motivo") or "").strip():
            raise ErroPedido(400, "pausar exige id e motivo (condição de retomada)")
        argv += ["pausar", str(doc["id"]), "--reason", str(doc["motivo"])[:500]]
    elif acao == "concluir":
        if doc.get("confirmacao") != "REVISADO":
            raise ErroPedido(400, "concluir exige revisão humana: envie confirmacao=REVISADO depois de revisar "
                                  "os critérios da tarefa")
        argv += ["concluir", str(doc.get("id") or ""), "--accept-reviewed"]
    else:
        raise ErroPedido(404, f"ação de esteira desconhecida: {acao}", "not_found")
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                                                        "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")}
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=900, cwd=repo, env=env)
    except subprocess.TimeoutExpired:
        return 504, {"error": {"message": "a esteira passou de 15 min", "type": "timeout_error"}}, {}
    saida = sanitize_text(r.stdout[-6000:], 6000)
    erro = sanitize_text(r.stderr[-3000:], 3000)
    if h.barramento is not None and acao != "status":
        h.barramento.publicar("esteira", {"acao": acao, "ok": r.returncode == 0})
    if r.returncode != 0:
        return 409, {"error": {"message": erro or "a esteira recusou a operação", "type": "esteira_recusada",
                               "code": acao}, "saida": saida}, {}
    doc_status = None
    try:
        doc_status = json.loads(r.stdout[r.stdout.rfind("\n{") + 1:] if acao != "status" else r.stdout)
    except ValueError:
        pass
    return 200, {"object": "alfred.esteira", "acao": acao, "repo": repo, "status": doc_status, "saida": saida}, {}


def ator_de(cfg, cliente):
    """Identidade do pedido. Com ALFRED_TOKEN, quem tem o token é o operador; sem
    token só esta máquina chega aqui. Nunca vem do corpo do pedido."""
    return "operador" if getattr(cfg, "token", "") else "local"


def harness_erro(e):
    """HarnessError -> (status, corpo) no formato OpenAI, sem vazar detalhe interno."""
    status, tipo = HTTP_ERRO.get(e.info.code, (500, "server_error"))
    return status, {"error": {"message": e.info.message_sanitized, "type": tipo, "code": e.info.code.value}}
