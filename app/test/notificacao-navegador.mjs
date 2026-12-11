import assert from 'node:assert/strict';
import { build } from 'esbuild';
const resultado = await build({ entryPoints: ['electron/navegador-eventos.ts'], bundle: true,
  platform: 'node', format: 'cjs', write: false, logLevel: 'silent' });
const modulo = { exports: {} };
new Function('module', 'exports', resultado.outputFiles[0].text)(modulo, modulo.exports);
const h = new modulo.exports.HandoffsNavegador();
const evento = { conversa_id: 'c123', estado: 'aguardando_handoff' };
assert.deepEqual(h.atualizar(evento), { novo: true, alterado: true, conversa: 'c123' });
assert.deepEqual(h.atualizar(evento), { novo: false, alterado: false, conversa: 'c123' });
assert.equal(h.quantidade, 1);
assert.equal(h.primeira, 'c123');
for (const invalido of [
  { ...evento, url: 'https://privado.test/' },
  { ...evento, conversa_id: 'https://privado.test/' },
  { ...evento, conversa_id: 'c123\n' },
  { ...evento, estado: 'https://privado.test/' },
  { ...evento, projeto_id: 'p-123456789abc\n' },
]) assert.equal(h.atualizar(invalido), null);
assert.equal(h.quantidade, 1);
assert.deepEqual(h.atualizar({ conversa_id: 'c123', estado: 'fechado' }),
  { novo: false, alterado: true, conversa: 'c123' });
assert.equal(h.quantidade, 0);
h.atualizar(evento); h.limpar();
assert.equal(h.quantidade, 0);
const { avisoSaida } = modulo.exports;
assert.equal(avisoSaida(0, 0), null);
assert.match(avisoSaida(0, 1).message, /navegador/);
assert.match(avisoSaida(1, 1).message, /trabalho.*navegador/);
assert.match(avisoSaida(1, 0).detail, /serviço local/);
console.log('notificação de navegador: transições e dados inválidos verificados');
