#!/usr/bin/env python3
# R3 (G44) — TD5 supervisora delega, trabalhador erra, julgamento pede retrabalho, segunda entrega aprovada
# com critérios registrados. TD6 esgota rodadas ou orçamento e escala para o usuário sem laço infinito.
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from teste_conversas import BaseConversas  # noqa: E402

CRITERIOS = ["a função se chama soma", "tem docstring", "não usa bibliotecas externas"]


def juiz(aprovado, feedback="", falhos=()):
    return {"kind": "ok", "text": json.dumps({
        "aprovado": aprovado, "feedback": feedback,
        "criterios": [{"criterio": c, "ok": c not in falhos, "motivo": "ok" if c not in falhos else "faltou"}
                      for c in CRITERIOS]})}


class BaseSup(BaseConversas):
    def preparar(self, **over):
        self.sobe(max_calls=20, **over)
        st, self.conv, _ = self.pedir("POST", "/v1/conversas", {})
        self.cid = self.conv["id"]

    def supervisionar(self, cmd="sv-1", **extra):
        st, s, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/supervisao", {
            "command_id": cmd, "objetivo": "Escreva uma função Python de soma", "criterios": CRITERIOS, **extra})
        self.assertEqual(st, 202, s)
        return s

    def esperar_estado(self, sid, *estados, prazo=30):
        fim = time.time() + prazo
        while time.time() < fim:
            s = self.pedir("GET", f"/v1/supervisao/{sid}")[1]
            if s["estado"] in estados:
                return s
            time.sleep(0.05)
        self.fail(f"supervisão não chegou a {estados}: {s['estado']}")


class TD5Retrabalho(BaseSup):
    def test_delega_reprova_retrabalha_e_aprova(self):
        self.preparar()
        self.claude.queue({"kind": "ok", "text": "def somar(a, b): return a + b"},
                          {"kind": "ok", "text": 'def soma(a, b):\n    """Soma."""\n    return a + b'})
        self.codex.queue(juiz(False, "renomeie para soma e adicione docstring", falhos=CRITERIOS[:2]), juiz(True))
        s = self.supervisionar()
        self.assertEqual((s["trabalhador"], s["juiz"]), ("claude", "codex"))   # juiz de modelo diferente
        s = self.esperar_estado(s["id"], "concluida")
        self.assertEqual([r["veredito"] for r in s["rodadas"]], ["retrabalho", "aprovado"])
        j1 = s["rodadas"][0]["julgamento"]
        self.assertEqual([c["ok"] for c in j1["criterios"]], [False, False, True])  # critérios registrados
        self.assertIn("renomeie", s["rodadas"][0]["feedback"])
        self.assertIn("renomeie para soma", self.claude.calls()[1]["stdin"])        # feedback específico no retrabalho
        self.assertIn("a função se chama soma", self.codex.calls()[0]["stdin"])     # juiz vê os critérios
        self.assertEqual((len(self.claude.calls()), len(self.codex.calls())), (2, 2))
        self.assertEqual(s["gasto"]["chamadas"], 4)
        t = self.pedir("GET", f"/v1/conversas/{self.cid}/turnos/{s['turno_id']}")[1]
        self.assertEqual(t["estado"], "concluido")
        self.assertIn("def soma", t["resposta"])
        orc = self.pedir("GET", "/v1/harness/orcamento?conversa=" + self.cid)[1]
        self.assertEqual(orc["chamadas"]["usadas"], 4)                             # orçamento compartilhado
        arts = self.pedir("GET", f"/v1/conversas/{self.cid}/artefatos")[1]["data"]
        self.assertEqual(sorted(a["nome"] for a in arts), ["supervisao-rodada-1.md", "supervisao-rodada-2.md"])


class TD6Escalacao(BaseSup):
    def test_rodadas_esgotadas_escalam_sem_laco(self):
        self.preparar()
        self.claude.queue(*[{"kind": "ok", "text": "errado"} for _ in range(5)])
        self.codex.queue(*[juiz(False, "ainda errado", falhos=CRITERIOS) for _ in range(5)])
        s = self.supervisionar(max_rodadas=2)
        s = self.esperar_estado(s["id"], "escalada")
        self.assertIn("rodadas esgotadas", s["motivo"])
        time.sleep(0.5)
        self.assertEqual((len(self.claude.calls()), len(self.codex.calls())), (2, 2))  # parou: nada além do limite
        ap = next(a for a in self.pedir("GET", f"/v1/conversas/{self.cid}/aprovacoes")[1]["data"] if a["acao"] == "supervisao")
        self.assertEqual(ap["estado"], "pendente")
        self.assertFalse(ap["duravel_permitido"])
        t = self.pedir("GET", f"/v1/conversas/{self.cid}/turnos/{s['turno_id']}")[1]
        self.assertEqual(t["estado"], "aguardando_aprovacao")
        st, r, _ = self.pedir("POST", f"/v1/aprovacoes/{ap['id']}", {"decisao": "recusar", "command_id": "esc-1"})
        self.assertEqual((st, r["efeito"]["supervisao"]), (200, "encerrada"))
        self.assertEqual(self.pedir("GET", f"/v1/conversas/{self.cid}/turnos/{s['turno_id']}")[1]["estado"], "cancelado")

    def test_teto_de_chamadas_escala_antes_de_estourar(self):
        self.preparar()
        self.claude.queue(*[{"kind": "ok", "text": "errado"} for _ in range(5)])
        self.codex.queue(*[juiz(False, "errado", falhos=CRITERIOS) for _ in range(5)])
        s = self.supervisionar(max_rodadas=5, teto_chamadas=3)
        s = self.esperar_estado(s["id"], "escalada")
        self.assertIn("teto de chamadas", s["motivo"])
        self.assertLessEqual(s["gasto"]["chamadas"], 3)
        self.assertEqual(len(self.claude.calls()) + len(self.codex.calls()), 2)

    def test_pausa_intervencao_e_retomada(self):
        self.preparar()
        self.claude.queue({"kind": "sleep", "seconds": 1.5}, {"kind": "ok", "text": "def soma(a, b):\n    '''S.'''\n    return a+b"})
        self.codex.queue(juiz(False, "falta docstring", falhos=CRITERIOS[1:2]), juiz(True))
        s = self.supervisionar(max_rodadas=3)
        fim = time.time() + 10
        while not self.claude.calls() and time.time() < fim:  # pausa no meio da rodada 1
            time.sleep(0.02)
        st, p, _ = self.pedir("POST", f"/v1/supervisao/{s['id']}/pausar", {"command_id": "p-1"})
        self.assertEqual((st, p["estado"]), (200, "pausada"))
        time.sleep(2.5)
        s2 = self.pedir("GET", f"/v1/supervisao/{s['id']}")[1]
        self.assertEqual((s2["estado"], s2["rodada"]), ("pausada", 1))             # parou entre rodadas
        self.assertEqual(len(self.claude.calls()), 1)
        self.pedir("POST", f"/v1/supervisao/{s['id']}/intervir", {"command_id": "i-1", "feedback": "use aspas triplas simples"})
        st, r, _ = self.pedir("POST", f"/v1/supervisao/{s['id']}/retomar", {"command_id": "r-1"})
        self.assertEqual(st, 200, r)
        fim = self.esperar_estado(s["id"], "concluida")
        self.assertEqual(fim["rodada"], 2)
        self.assertIn("use aspas triplas simples", self.claude.calls()[1]["stdin"])  # intervenção do usuário chegou


class F1JulgamentoIncompleto(BaseSup):
    def test_juiz_sem_criterios_nao_aprova(self):
        self.preparar()
        self.claude.queue(*[{"kind": "ok", "text": "qualquer"} for _ in range(3)])
        self.codex.queue({"kind": "ok", "text": json.dumps({"aprovado": True, "criterios": [], "feedback": ""})},
                         {"kind": "ok", "text": json.dumps({"aprovado": True, "feedback": "", "criterios": [
                             {"criterio": CRITERIOS[0], "ok": True, "motivo": "ok"}]})})
        s = self.supervisionar(max_rodadas=2)
        s = self.esperar_estado(s["id"], "escalada")
        self.assertEqual([r["veredito"] for r in s["rodadas"]], ["retrabalho", "retrabalho"])
        self.assertEqual(len(s["rodadas"][0]["julgamento"]["incompleto"]), 3)
        self.assertEqual(len(s["rodadas"][1]["julgamento"]["incompleto"]), 2)


class SupervisoraDualLocal(BaseSup):
    def test_dois_modelos_e_rubrica_do_perfil(self):
        self.preparar()
        self.ollama.models = ['qwen2.5:7b', 'llama3.2:3b']
        self.ponte.harness_http().modo = 'privado'
        st, conv, _ = self.pedir('PUT', f'/v1/conversas/{self.cid}', {'supervisora': {
            'ligada': True, 'juiz': 'local', 'perfil': 'auditor_financeiro', 'modelo_juiz_local': 'llama3.2:3b'}})
        self.assertEqual(st, 200)
        self.assertEqual(conv['supervisora']['perfil'], 'auditor_financeiro')
        self.ollama.enqueue({'text': 'Entrega para auditoria.'}, {'text': json.dumps({
            'aprovado': True, 'feedback': '', 'criterios': [{'criterio': c, 'ok': True, 'motivo': 'ok'} for c in CRITERIOS]})})
        s = self.supervisionar('dual-local')
        fim = self.esperar_estado(s['id'], 'concluida')
        chamadas = self.ollama.chat_calls()
        self.assertEqual([r['body']['model'] for r in chamadas], ['qwen2.5:7b', 'llama3.2:3b'])
        self.assertIn('reconciliação', json.dumps(chamadas[1]['body'], ensure_ascii=False))
        self.assertFalse(fim['gasto']['autoavaliacao'])
        reservas = self.ponte.harness_http().deps(self.ponte.executor.ator(), frontier=False).selector.reservations
        self.assertEqual(reservas.active(), [])
        self.assertGreaterEqual(len(reservas.released), 2)
        self.assertEqual((self.claude.calls(), self.codex.calls()), ([], []))

    def test_automatico_prefere_segundo_modelo_local(self):
        self.preparar()
        self.ollama.models = ['qwen2.5:7b', 'llama3.2:3b']
        self.ponte.harness_http().modo = 'privado'
        self.ollama.enqueue({'text': 'Entrega.'}, {'text': json.dumps({
            'aprovado': True, 'feedback': '', 'criterios': [{'criterio': c, 'ok': True, 'motivo': 'ok'} for c in CRITERIOS]})})
        fim = self.esperar_estado(self.supervisionar('auto-dois')['id'], 'concluida')
        self.assertEqual([r['body']['model'] for r in self.ollama.chat_calls()], ['qwen2.5:7b', 'llama3.2:3b'])
        self.assertFalse(fim['gasto']['autoavaliacao'])

    def test_aliases_do_mesmo_digest_sinalizam_autoavaliacao(self):
        self.preparar()
        self.ollama.models = ['qwen2.5:7b', 'apelido:latest']
        self.ollama.digests = {'qwen2.5:7b': 'sha256:igual', 'apelido:latest': 'sha256:igual'}
        self.ponte.harness_http().modo = 'privado'
        self.ollama.enqueue({'text': 'Entrega.'}, {'text': json.dumps({
            'aprovado': True, 'feedback': '', 'criterios': [{'criterio': c, 'ok': True, 'motivo': 'ok'} for c in CRITERIOS]})})
        fim = self.esperar_estado(self.supervisionar('alias-dois')['id'], 'concluida')
        self.assertTrue(fim['gasto']['autoavaliacao'])

    def test_um_modelo_registra_autoavaliacao(self):
        self.preparar()
        self.ponte.harness_http().modo = 'privado'
        self.ollama.enqueue({'text': 'Entrega.'}, {'text': json.dumps({
            'aprovado': True, 'feedback': '', 'criterios': [{'criterio': c, 'ok': True, 'motivo': 'ok'} for c in CRITERIOS]})})
        s = self.supervisionar('auto-local')
        fim = self.esperar_estado(s['id'], 'concluida')
        self.assertTrue(fim['gasto']['autoavaliacao'])
        self.assertEqual(fim['gasto']['modelo_trabalhador'], fim['gasto']['modelo_juiz'])


class TD6Privado(BaseSup):
    def test_modo_privado_so_local_e_juiz_mesmo_modelo_sinalizado(self):
        self.preparar()
        self.ponte.harness_http().modo = "privado"
        st, doc, _ = self.pedir("POST", f"/v1/conversas/{self.cid}/supervisao", {
            "command_id": "pv", "objetivo": "x", "criterios": ["y"], "trabalhador": "claude"})
        self.assertEqual(st, 403)
        self.assertEqual(self.claude.calls(), [])
        # padrão no privado: trabalhador e juiz locais; o juiz igual ao trabalhador fica sinalizado
        self.ollama.enqueue({"text": "def soma(a, b): return a + b"},
                            {"text": json.dumps({"aprovado": True, "feedback": "", "criterios": [
                                {"criterio": c, "ok": True, "motivo": "ok"} for c in CRITERIOS]})})
        s = self.supervisionar("pv-2")
        self.assertEqual((s["trabalhador"], s["juiz"], s["gasto"]["juiz_mesmo_modelo"]), ("local", "local", True))
        fim = self.esperar_estado(s["id"], "concluida")
        self.assertEqual(fim["rodadas"][0]["veredito"], "aprovado")
        self.assertEqual((self.claude.calls(), self.codex.calls()), ([], []))


if __name__ == "__main__":
    unittest.main()
