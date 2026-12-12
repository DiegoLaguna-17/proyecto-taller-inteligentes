// Recuperación de contraseña en modo simulado (EXPO_PUBLIC_USE_MOCK=true): sin red, código 123456.
import test from 'node:test';
import assert from 'node:assert/strict';

process.env.EXPO_PUBLIC_USE_MOCK = 'true';
process.env.EXPO_PUBLIC_API_URL = 'http://api.test';

const R = await import('./recuperacion.ts');

const original = globalThis.fetch;
let llamadas = 0;
test.beforeEach(() => {
  llamadas = 0;
  globalThis.fetch = (async () => { llamadas += 1; throw new Error('el modo simulado no debe usar la red'); }) as unknown as typeof fetch;
});
test.afterEach(() => { globalThis.fetch = original; });

test('modo simulado: el flujo completo sin red', async () => {
  assert.equal(await R.solicitarCodigo('cualquiera@ejemplo.test'), R.MENSAJE_SOLICITUD);
  const t = await R.verificarCodigo('cualquiera@ejemplo.test', R.CODIGO_SIMULADO);
  assert.equal(t.expiraEn, 300);
  await R.restablecerContrasena(t.token, 'abcdefghij12');
  assert.equal(llamadas, 0);
});

test('modo simulado: otro código, correo vacío o contraseña débil fallan sin red', async () => {
  await assert.rejects(R.verificarCodigo('a@ejemplo.test', '000000'), (e: Error) => e.message === R.MENSAJE_CODIGO_INVALIDO);
  await assert.rejects(R.solicitarCodigo('  '), (e: Error) => e.message === R.MENSAJE_CORREO_INVALIDO);
  await assert.rejects(R.restablecerContrasena('x', 'corta1'), (e: Error) => e.message === R.REGLA_LONGITUD);
  assert.equal(llamadas, 0);
});
