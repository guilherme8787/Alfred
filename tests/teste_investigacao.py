import hashlib
import os
from unittest.mock import patch
from teste_conversas import BaseConversas, repo_exemplo
from teste_app import FakeSandbox
import alfred_investigacao as inv
import alfred_projetos as ap


class ConsultaInvestigativa(BaseConversas):
    def test_pedido_misto_nao_rouba_fluxo_do_agente(self):
        self.assertFalse(inv.atalhos.e_investigativa('Analise o arquivo e implemente uma verificação'))
        self.assertFalse(inv.atalhos.e_investigativa('Analise o código, depois corrija o erro'))
        self.assertTrue(inv.atalhos.e_investigativa('Analise o código e explique o resultado'))

    def test_arquivo_real_citado_e_nenhuma_alteracao(self):
        self.sobe()
        repo = repo_exemplo(self.dados)
        _, c, _ = self.pedir('POST', '/v1/conversas', {'pasta': str(repo)})
        alvo = repo / 'src/util.py'
        antes = hashlib.sha256(alvo.read_bytes()).hexdigest()
        self.claude.queue({'kind': 'ok', 'text': 'A função soma retorna a soma (src/util.py:1).'})
        t = self.turno(c['id'], 'Analise o código do arquivo src/util.py e explique.', 'investigar-1')
        self.assertEqual((t['tipo'], t['estado']), ('consulta_investigativa', 'concluido'))
        self.assertIn('src/util.py:1', t['resposta'])
        self.assertIn('src/util.py:1', t['trabalho']['investigacao']['fontes'])
        self.assertLessEqual(len(t['trabalho']['investigacao']['passos']), 4)
        enviado = self.claude.calls()[0]['stdin']
        self.assertIn('def soma(a, b):', enviado)
        st, snap, _ = self.pedir('GET', f"/v1/conversas/{c['id']}/turnos/{t['id']}/contexto")
        self.assertEqual(st, 200)
        self.assertIn('def soma(a, b):', snap['texto'])
        self.assertIn('src/util.py:1', snap['texto'])
        self.assertIn(snap['texto'], enviado)
        self.assertLess(enviado.index('<<<DADOS'), enviado.index('def soma(a, b):'))
        self.assertEqual(antes, hashlib.sha256(alvo.read_bytes()).hexdigest())
        self.assertFalse(t['trabalho'].get('pontos'))

    def test_comando_de_consulta_usa_sandbox_sem_escrita_na_pasta(self):
        self.sobe()
        repo = repo_exemplo(self.dados)
        _, c, _ = self.pedir('POST', '/v1/conversas', {'pasta': str(repo)})
        fake = FakeSandbox()
        self.ponte.harness_http().sandbox_factory = lambda cfg: fake
        self.claude.queue({'kind': 'ok', 'text': 'A saída foi verificada.'})
        alvo = repo / 'src/util.py'
        antes = alvo.read_bytes()
        t = self.turno(c['id'], 'Analise o código em src/util.py e confira `cat src/util.py`.', 'investigar-cmd')
        self.assertEqual(t['estado'], 'concluido')
        self.assertEqual(fake.chamadas, [['cat', 'src/util.py']])
        self.assertTrue(any(f.startswith('saída de cat src/util.py') for f in t['trabalho']['investigacao']['fontes']))
        self.assertEqual(antes, alvo.read_bytes())
        self.assertLessEqual(len(t['trabalho']['investigacao']['passos']), 4)

    def test_tentativas_de_escrita_bloqueadas_antes_de_executar(self):
        for comando in ('sh -c touch x', 'sed -i x arquivo.txt', 'git clean -fd', 'find . -delete',
                        'cat /etc/passwd', 'ls --sort=version', 'python -c print(1)'):
            with self.subTest(comando=comando), self.assertRaises(ap.Erro):
                inv.validar_comando(comando, {'arquivo.txt': b'dados'})
        self.assertEqual(inv.validar_comando('cat arquivo.txt', {'arquivo.txt': b'dados'}), ['cat', 'arquivo.txt'])

    def test_citacoes_limitadas_as_linhas_e_saidas_incluidas(self):
        itens = [{'fonte': {'investigacao': True, 'referencia': 'src/util.py:1'},
                  'texto': 'Evidência verificada:\n1: primeira\n2: segunda'},
                 {'fonte': {'investigacao': True, 'referencia': 'saída de cat src/util.py (exit 0)'},
                  'texto': 'primeira'}]
        self.assertTrue(inv.conferir_citacoes('Veja src/util.py:1-2', itens))
        self.assertTrue(inv.conferir_citacoes('Veja saída de cat src/util.py (exit 0)', itens))
        self.assertFalse(inv.conferir_citacoes('Veja src/util.py:1-3', itens))
        self.assertFalse(inv.conferir_citacoes('Veja src/util.py:1 e outro.py:1', itens))
        self.assertFalse(inv.conferir_citacoes('Conclusão sem fonte.', itens))

    def test_referencia_inventada_nao_e_exibida_como_resposta(self):
        self.sobe()
        repo = repo_exemplo(self.dados)
        _, c, _ = self.pedir('POST', '/v1/conversas', {'pasta': str(repo)})
        self.claude.queue({'kind': 'ok', 'text': 'O segredo está em src/util.py:999.'})
        t = self.turno(c['id'], 'Analise o código src/util.py e explique.', 'investigar-invalida')
        self.assertIn('Não foi possível validar', t['resposta'])
        self.assertNotIn('src/util.py:999', t['resposta'])
        self.assertTrue(t['trabalho']['citacoes_nao_validadas'])

    def test_sem_fontes_nao_inventa_resposta(self):
        self.sobe()
        _, c, _ = self.pedir('POST', '/v1/conversas', {})
        t = self.turno(c['id'], 'Investigue o código do projeto inexistente.', 'investigar-sem')
        self.assertEqual(t['tipo'], 'consulta_investigativa')
        self.assertIn('Não encontrei evidências', t['resposta'])
        self.assertEqual(self.claude.calls(), [])

if __name__ == '__main__':
    import unittest
    unittest.main()
