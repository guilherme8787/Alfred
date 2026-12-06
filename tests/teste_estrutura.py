#!/usr/bin/env python3
# TE1 — reestruturação: base sem resíduo do projeto antigo, README do produto novo,
# caminhos do build e do CI apontando para a estrutura nova.
import json
import os
import re
import subprocess
import unittest


def ler(rel):
    with open(os.path.join(RAIZ, rel), encoding="utf-8") as f:
        return f.read()


RAIZ = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

RAIZ_PERMITIDA = {".github", ".gitignore", "AGENTS.md", "README.md", "app", "backend", "docs", "harness", "tests",
                  "LICENSE", "NOTICE"}  # licença Apache-2.0 (2.2.0, decisão do operador)
LEGADO = ("backlog/", "deploy/", "tools/", ".agents/", ".alfred/", "START.md", "TASKS.md", "executar-backlog.sh",
          "iniciar.sh", "alfred.conf.exemplo", "docs/ux-harness.md", "docs/ux-blueprint.md",
          "docs/ARQUITETURA-HARNESS.md", "docs/BACKLOG-INTEGRATION.md", "docs/REFUSAL-USER-CHOICE.md")


def rastreados():
    r = subprocess.run(["git", "ls-files"], cwd=RAIZ, capture_output=True, text=True)
    if r.returncode != 0:
        raise unittest.SkipTest("fora de um repositório git: " + r.stderr.strip()[:200])
    return [l for l in r.stdout.splitlines() if l]


class Estrutura(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.arquivos = rastreados()

    def test_raiz_minima(self):
        raiz = {a.split("/", 1)[0] for a in self.arquivos}
        self.assertEqual(raiz - RAIZ_PERMITIDA, set(), "item novo na raiz sem justificativa")

    def test_sem_residuo_do_projeto_antigo(self):
        sobras = [a for a in self.arquivos if any(a == l or a.startswith(l) for l in LEGADO)]
        self.assertEqual(sobras, [])

    def test_sem_licenca_banco_ou_segredo_versionado(self):
        # Licença decidida pelo operador (2.2.0): só o LICENSE da raiz, Apache-2.0 com o copyright; banco, .env e
        # alfred.conf continuam proibidos como antes.
        proibidos = [a for a in self.arquivos if a != "LICENSE"
                     and re.search(r"(^|/)(LICENSE|COPYING)(\.|$)|\.db$|\.db-(wal|shm)$|(^|/)\.env|alfred\.conf$", a)]
        self.assertEqual(proibidos, [])
        lic = ler("LICENSE")
        self.assertIn("Apache License\n                           Version 2.0, January 2004", lic)
        self.assertIn("   Copyright 2026 Guilherme\n", lic)
        self.assertIn("Apache License 2.0", ler("README.md"))
        self.assertIn("Copyright 2026 Guilherme", ler("NOTICE"))

    def test_backend_e_testes_no_lugar(self):
        for a in ("backend/alfred.py", "backend/alfred_harness.py", "backend/alfred_config.py",
                  "backend/alfred_eventos.py", "backend/esteiras/alfred_backlog.py",
                  "backend/esteiras/backlog_gate.py", "harness/pyproject.toml", "docs/logo.svg",
                  "docs/decisoes-execucao.md", "docs/brief-novo-projeto.md"):
            self.assertIn(a, self.arquivos)
        self.assertFalse([a for a in self.arquivos if re.fullmatch(r"teste_[^/]+\.py", a)], "teste solto na raiz")

    def test_readme_do_produto_novo(self):
        txt = ler("README.md")
        self.assertIn("docs/logo.svg", txt)
        self.assertIn("Projetos", txt)
        self.assertNotRegex(txt, r"(?i)\bponte\b|iniciar\.sh|alfred\.conf")

    def test_build_e_ci_apontam_para_a_estrutura_nova(self):
        sh = ler("app/build/build-sidecar.sh")
        self.assertIn('$RAIZ/backend', sh)
        self.assertIn('$RAIZ/backend/esteiras:esteiras', sh)
        main = ler("app/electron/main.ts")
        self.assertIn('"backend", "alfred.py"', main)
        ci = ler(".github/workflows/ci.yml")
        self.assertNotRegex(ci, r"\btools/")
        self.assertIn("discover -s tests", ci)
        pkg = json.loads(ler("app/package.json"))
        self.assertEqual(pkg["build"]["extraResources"][0]["to"], "sidecar/alfred-sidecar")


    def test_bandeja_e_silhueta_branca_do_logo(self):
        """2.2.0 (pedido do operador): o ícone da bandeja é só a silhueta branca do ícone atual."""
        import hashlib
        with open(os.path.join(RAIZ, "docs", "logo.svg"), "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        man = json.loads(ler("app/build/bandeja/manifesto.json"))
        self.assertEqual(man["sha256_origem"], h, "silhueta desatualizada: rode npm run icones")
        self.assertEqual(sorted(i["tamanho"] for i in man["icones"]), [16, 22, 24, 32, 44, 48])
        sil = ler("app/build/bandeja/bandeja.svg")
        self.assertNotIn("url(#fundo)", sil)                                  # sem o fundo escuro
        cores = set(re.findall(r'(?:fill|stroke)="(#[0-9A-Fa-f]{3,6})"', sil))
        self.assertTrue(cores <= {"#FFFFFF", "#FFF", "#000"}, cores)          # só branco (e o preto da máscara)
        self.assertIn('mask="url(#recorte)"', sil)                           # o prompt >_ vazado
        self.assertIn("bandeja", ler("app/electron/main.ts"))

if __name__ == "__main__":
    unittest.main()


class G39Logo(unittest.TestCase):
    """O logo de docs/logo.svg é a origem de todos os ícones, sem redesenho nem troca de cor."""

    def test_icones_gerados_do_svg_original(self):
        import hashlib
        import struct
        svg = os.path.join(RAIZ, "docs", "logo.svg")
        with open(svg, "rb") as f:
            original = f.read()
        h = hashlib.sha256(original).hexdigest()
        man = json.loads(ler("app/build/icons/manifesto.json"))
        self.assertEqual(man["sha256_origem"], h, "ícones desatualizados: rode npm run icones")
        self.assertEqual(man["viewBox"], "0 0 512 512")
        with open(os.path.join(RAIZ, "app", "public", "logo.svg"), "rb") as f:
            self.assertEqual(f.read(), original)  # a interface usa o SVG idêntico
        tamanhos = {i["tamanho"] for i in man["icones"]}
        self.assertTrue({16, 22, 32, 44, 48, 64, 128, 256, 512, 1024} <= tamanhos)
        for i in man["icones"]:
            with open(os.path.join(RAIZ, "app", "build", "icons", i["arquivo"]), "rb") as f:
                png = f.read()
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", png[16:24]), (i["tamanho"], i["tamanho"]))
            self.assertEqual(hashlib.sha256(png).hexdigest(), i["sha256"])
        for cor in ("#1B2A4A", "#0E1628", "#F2C46B", "#C98A2B", "#E2A947"):  # paleta registrada no C0
            self.assertIn(cor.encode(), original)
        pkg = json.loads(ler("app/package.json"))
        self.assertEqual(pkg["build"]["linux"]["icon"], "build/icons")
