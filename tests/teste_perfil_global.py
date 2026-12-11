import hashlib
import os
from pathlib import Path
from teste_conversas import BaseConversas


class PerfilGlobal(BaseConversas):
    def test_precedencia_e_limite_do_perfil(self):
        self.sobe()
        self.pedir('PUT', '/v1/perfil', {'texto': 'Diretriz permanente. ' * 1000})
        _, projeto, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Projeto'})
        _, conv, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': projeto['id']})
        self.pedir('PUT', f"/v1/conversas/{conv['id']}", {'usar_global': True})
        self.pedir('POST', '/v1/memoria', {'projeto_id': projeto['id'], 'texto': 'fato especifico'})
        self.pedir('POST', '/v1/memoria', {'escopo': 'global', 'texto': 'fato compartilhado'})
        pacote = self.pedir('POST', f"/v1/conversas/{conv['id']}/contexto", {'texto': 'oi'})[1]
        item = next(x for x in pacote['itens'] if x['tipo'] == 'perfil')
        self.assertLessEqual(item['tokens'], 1200)
        corpo = pacote['texto']
        self.assertLess(corpo.index('## Perfil global'), corpo.index('## Memória do projeto'))
        self.assertLess(corpo.index('## Memória do projeto'), corpo.index('## Memória global'))

    def test_perfil_nao_le_symlink_e_gravacao_nao_altera_destino(self):
        self.sobe()
        caminho = Path(self.ponte.harness_http().local.pasta) / 'PERFIL.md'
        destino = self.dados / 'arquivo-pessoal'
        destino.write_text('conteúdo original')
        caminho.symlink_to(destino)
        self.assertEqual(self.pedir('GET', '/v1/perfil')[0], 400)
        self.assertEqual(self.pedir('PUT', '/v1/perfil', {'texto': 'perfil novo'})[0], 200)
        self.assertEqual(destino.read_text(), 'conteúdo original')
        self.assertFalse(caminho.is_symlink())
        self.assertEqual(caminho.read_text(), 'perfil novo')

    def test_perfil_redacao_hash_cota_e_opt_in(self):
        self.sobe()
        segredo = 'sk-canaryAAAA1111BBBB2222CCCC'
        conteudo = 'Responda em português. API_KEY=' + segredo
        st, perfil, _ = self.pedir('PUT', '/v1/perfil', {'texto': conteudo})
        self.assertEqual(st, 200)
        self.assertNotIn(segredo, perfil['texto'])
        self.assertEqual(perfil['sha256'], hashlib.sha256(perfil['texto'].encode()).hexdigest())
        caminho = Path(self.ponte.harness_http().local.pasta) / 'PERFIL.md'
        self.assertEqual(os.stat(caminho).st_mode & 0o777, 0o600)
        self.assertNotIn(segredo, caminho.read_text())
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        def contexto():
            return self.pedir('POST', f"/v1/conversas/{c['id']}/contexto", {'texto': 'oi'})[1]
        self.assertNotIn('Responda em português', contexto()['texto'])
        self.pedir('PUT', f"/v1/conversas/{c['id']}", {'usar_global': True})
        pacote = contexto()
        self.assertIn('Responda em português', pacote['texto'])
        item = next(x for x in pacote['itens'] if x['tipo'] == 'perfil')
        self.assertEqual(item['fonte']['sha256'], perfil['sha256'])
        self.assertLessEqual(item['tokens'], 1200)
        self.assertEqual(self.pedir('PUT', '/v1/perfil', {'texto': 'x' * 32769})[0], 400)
        self.assertEqual(self.pedir('PUT', '/v1/perfil', [])[0], 400)
        self.assertEqual(self.pedir('PUT', '/v1/perfil', {'texto': '\ud800'})[0], 400)
        self.assertEqual(self.pedir('GET', '/v1/perfil')[1], perfil)
        self.claude.queue({"kind": "ok", "text": "Resposta de teste"})
        turno = self.turno(c['id'], 'Explique este assunto.', 'perfil-snapshot-1')
        self.assertEqual(turno['estado'], 'concluido')
        snap = self.pedir('GET', f"/v1/conversas/{c['id']}/turnos/{turno['id']}/contexto")[1]
        item = next(x for x in snap['pacote']['itens'] if x['tipo'] == 'perfil')
        self.assertEqual(item['fonte']['sha256'], perfil['sha256'])
        self.assertNotIn(segredo, str(snap))
