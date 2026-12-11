import os
import sqlite3
import tempfile
import unittest
from teste_conversas import BaseConversas
import alfred
import alfred_projetos


class MemoriaGlobal(BaseConversas):
    def test_memoria_global_limitada_a_600_tokens(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        self.pedir('PUT', f"/v1/conversas/{c['id']}", {'usar_global': True})
        for i in range(12):
            self.pedir('POST', '/v1/memoria', {'escopo': 'global', 'texto': f'{i} ' + ('palavra ' * 120)})
        pacote = self.pedir('POST', f"/v1/conversas/{c['id']}/contexto", {'texto': 'oi'})[1]
        globais = [x for x in pacote['itens'] if x['tipo'] == 'memoria_global']
        self.assertTrue(globais)
        self.assertLessEqual(sum(x['tokens'] for x in globais), 600)
        self.assertLess(len(globais), 12)

    def test_opt_in_isolamento_comando_e_remocao(self):
        self.sobe()
        _, p1, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Um'})
        _, p2, _ = self.pedir('POST', '/v1/projetos', {'nome': 'Dois'})
        _, c1, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': p1['id']})
        _, c2, _ = self.pedir('POST', '/v1/conversas', {'projeto_id': p2['id']})
        self.assertFalse(c1['usar_global'])
        self.pedir('POST', '/v1/memoria', {'projeto_id': p1['id'], 'texto': 'segredo do projeto um'})
        st, m, _ = self.pedir('POST', '/v1/memoria', {'escopo': 'global', 'texto': 'preferência transversal'})
        self.assertEqual(st, 201)
        def contexto(cid):
            return self.pedir('POST', f'/v1/conversas/{cid}/contexto', {'texto': 'oi'})[1]['texto']
        self.assertNotIn('preferência transversal', contexto(c1['id']))
        self.assertEqual(self.pedir('PUT', f"/v1/conversas/{c1['id']}", {'usar_global': True})[0], 200)
        self.assertIn('preferência transversal', contexto(c1['id']))
        self.assertNotIn('segredo do projeto um', contexto(c2['id']))
        self.assertNotIn('preferência transversal', contexto(c2['id']))
        self.assertEqual(self.pedir('GET', '/v1/memoria?escopo=global')[1]['data'][0]['id'], m['id'])
        t = self.turno(c1['id'], '/lembrar global preferência por clareza', 'global-1')
        self.assertEqual(t['estado'], 'concluido')
        self.assertIn('preferência por clareza', contexto(c1['id']))
        self.pedir('DELETE', f"/v1/memoria/{m['id']}")
        self.assertNotIn('preferência transversal', contexto(c1['id']))
        self.assertEqual(self.pedir('PUT', f"/v1/conversas/{c1['id']}", {'usar_global': 'false'})[0], 400)

class MigracaoGlobal(unittest.TestCase):
    def test_backup_quando_so_ha_projetos(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = os.path.join(tmp, 'alfred.db')
            memoria = alfred.Memoria(caminho)
            try:
                estudio = alfred_projetos.Estudio(memoria)
                projeto = estudio.criar_projeto({'nome': 'Projeto preservado'})
                # Reconstitui o esquema v6 sem as seis colunas novas.
                for tabela, colunas in {'conversas': ('usar_global', 'permitir_web_externa'),
                                         'projetos': ('navegador_politica',),
                                         'memoria': ('estado', 'conflito_com', 'confianca')}.items():
                    for coluna in colunas:
                        memoria.db.execute(f'ALTER TABLE {tabela} DROP COLUMN {coluna}')
                memoria.db.execute('PRAGMA user_version=6')
                migrado = alfred_projetos.Estudio(memoria)
                self.assertEqual(memoria.db.execute('PRAGMA user_version').fetchone()[0], 7)
                self.assertEqual(migrado.projeto(projeto['id'])['nome'], 'Projeto preservado')
                backup = migrado.backup_migracao['caminho']
                self.assertEqual(os.stat(backup).st_mode & 0o777, 0o600)
                with sqlite3.connect(backup) as copia:
                    self.assertEqual(copia.execute('PRAGMA user_version').fetchone()[0], 6)
                    self.assertEqual(copia.execute('SELECT nome FROM projetos').fetchone()[0], 'Projeto preservado')
                    self.assertEqual(copia.execute('PRAGMA quick_check').fetchone()[0], 'ok')
            finally:
                memoria.fechar()

if __name__ == '__main__':
    unittest.main()
