import assert from 'node:assert/strict';
import { build } from 'esbuild';

const resultado = await build({ entryPoints: ['electron/allowlist.ts'], bundle: true,
  platform: 'node', format: 'cjs', write: false, logLevel: 'silent' });
const modulo = { exports: {} };
new Function('module', 'exports', resultado.outputFiles[0].text)(modulo, modulo.exports);
const { permitido } = modulo.exports;
assert.equal(permitido('POST', '/v1/dicas/orcamento_migracao_falhou'), '/v1/dicas/orcamento_migracao_falhou');
assert.equal(permitido('POST', '/v1/dicas/orcamento_origem_desconhecida'), '/v1/dicas/orcamento_origem_desconhecida');
const projeto = '/v1/projetos/p-123456789abc/navegador';
const conversa = '/v1/conversas/c123/navegador/dominio';
assert.equal(permitido('PUT', projeto), projeto);
assert.equal(permitido('GET', projeto), projeto);
assert.equal(permitido('POST', conversa), conversa);
const estado = '/v1/conversas/c123/navegador';
assert.equal(permitido('GET', estado), estado);
for (const [metodo, rota] of [
  ['POST', estado], ['GET', `${estado}?url=exemplo.test`],
  ['DELETE', projeto], ['POST', projeto], ['DELETE', conversa], ['GET', conversa],
  ['PUT', `${projeto}?dominio=exemplo.test`], ['POST', `${conversa}?x=1`],
  ['PUT', '/v1/projetos/p-123456789abc/navegador/extra'],
  ['POST', '/v1/conversas/c123/navegador/handoff'],
]) assert.equal(permitido(metodo, rota), null, `${metodo} ${rota}`);
console.log('allowlist de domínios: 16 verificações aprovadas');
