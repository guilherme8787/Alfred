import assert from 'node:assert/strict';
import { build } from 'esbuild';
const resultado = await build({ entryPoints: ['src/telas/trabalho-falha.ts'], bundle: true,
  platform: 'node', format: 'cjs', write: false, logLevel: 'silent' });
const modulo = { exports: {} };
new Function('module', 'exports', resultado.outputFiles[0].text)(modulo, modulo.exports);
const { deveAbrirDetalhes } = modulo.exports;
for (const causa of ['login_necessario', 'captcha_detectado']) {
  assert.equal(deveAbrirDetalhes({ estado: 'falhou', trabalho: { causa_erro: causa, passos_log: [{ falha: causa }] } }), false);
  assert.equal(deveAbrirDetalhes({ estado: 'falhou', trabalho: { retomada: { falha: causa, passo: 2 }, passos_log: [{ n: 2, falha: true }] } }), false);
  assert.equal(deveAbrirDetalhes({ estado: 'falhou', trabalho: { retomada: { falha: causa, passo: 2 }, passos_log: [{ n: 1, falha: true }, { n: 2, falha: true }] } }), true);
  assert.equal(deveAbrirDetalhes({ estado: 'falhou', trabalho: { causa_erro: causa, terminal: [{ exit: 1 }] } }), true);
  assert.equal(deveAbrirDetalhes({ estado: 'falhou', trabalho: { causa_erro: causa, passos_log: [{ falha: 'timeout' }] } }), true);
}
assert.equal(deveAbrirDetalhes({ estado: 'falhou', trabalho: {} }), true);
assert.equal(deveAbrirDetalhes({ estado: 'concluido', trabalho: { terminal: [{ exit: 0 }] } }), false);
console.log('handoff visual: login e CAPTCHA não escondem outras falhas');
