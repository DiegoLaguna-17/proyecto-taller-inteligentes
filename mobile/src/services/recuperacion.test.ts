// Recuperación de contraseña en la app (REQ-009, ADR-0015, TASK-073): contratos, mensajes por código de respuesta,
// política, lógica del flujo y limpieza, sin Authorization, y nada sensible en los logs. fetch simulado.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

process.env.EXPO_PUBLIC_API_URL = 'http://api.test';
process.env.EXPO_PUBLIC_NLP_URL = 'http://nlp.test';
delete process.env.EXPO_PUBLIC_USE_MOCK;

const R = await import('./recuperacion.ts');
const H = await import('./http.ts');

const API = 'http://api.test';
const CORREO = 'usuaria.prueba@ejemplo.test';
const CODIGO = '048213';
const TOKEN_REST = 'tokenDeRestablecimientoDePrueba_0123456789-abcdefghijklm';
const TOKEN_SESION = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIyMCJ9.firmaDePrueba_0123456789-abcdefghijklmnop';
const NUEVA = 'NuevaClave2027x';

type Visto = { url: string; metodo: string; cuerpo: unknown; cabeceras: Record<string, string> };
const vistos: Visto[] = [];
const original = globalThis.fetch;
const json = (c: unknown, s = 200, h: Record<string, string> = {}) =>
  new Response(JSON.stringify(c), { status: s, headers: { 'content-type': 'application/json', ...h } });

function simular(respuesta: (v: Visto) => Response) {
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const v = {
      url,
      metodo: init?.method ?? 'GET',
      cuerpo: init?.body ? JSON.parse(String(init.body)) : undefined,
      cabeceras: { ...(init?.headers as Record<string, string>) },
    };
    vistos.push(v);
    return respuesta(v);
  }) as unknown as typeof fetch;
}

let cierres = 0;
test.beforeEach(() => {
  vistos.length = 0;
  cierres = 0;
  H.alTerminarLaSesion(() => { cierres += 1; });
});
test.afterEach(() => {
  globalThis.fetch = original;
  H.fijarTokenSesion(null, '');
  H.alTerminarLaSesion(null);
  delete (globalThis as { __DEV__?: boolean }).__DEV__;
});

const conMensaje = (m: string) => (e: InstanceType<typeof H.ErrorApi>) => e.message === m;

// ------------------------------ paso 1 ------------------------------
test('paso 1: POST exacto, sin Authorization aunque haya sesión, y siempre la misma frase', async () => {
  H.fijarTokenSesion(TOKEN_SESION, [API]);
  simular(() => json({ mensaje: 'cualquier otra cosa' }));
  assert.equal(await R.solicitarCodigo(`  ${CORREO} `), R.MENSAJE_SOLICITUD);
  assert.deepEqual(vistos[0], {
    url: 'http://api.test/api/password/solicitar-codigo',
    metodo: 'POST',
    cuerpo: { correo: CORREO },
    cabeceras: vistos[0].cabeceras,
  });
  assert.equal(vistos[0].cabeceras.Authorization, undefined);
});

test('paso 1: correo vacío o demasiado largo → «Escribe un correo válido.» sin llamar a la red', async () => {
  simular(() => json({}));
  for (const c of ['', '   ', 'a'.repeat(255)]) await assert.rejects(R.solicitarCodigo(c), conMensaje(R.MENSAJE_CORREO_INVALIDO));
  assert.equal(vistos.length, 0);
});

test('paso 1: 400 del servidor → «Escribe un correo válido.»; 429 → demasiados intentos', async () => {
  simular(() => json({ error: 'otro texto' }, 400));
  await assert.rejects(R.solicitarCodigo(CORREO), conMensaje(R.MENSAJE_CORREO_INVALIDO));
  simular(() => json({ error: 'otro texto' }, 429, { 'retry-after': '60' }));
  await assert.rejects(R.solicitarCodigo(CORREO), conMensaje(R.MENSAJE_LIMITE));
});

test('pasos 1 a 3: red y 5xx con los mensajes genéricos (sin texto técnico)', async () => {
  simular(() => json({ error: 'Traceback: fila con usuaria.prueba@ejemplo.test' }, 500));
  await assert.rejects(R.solicitarCodigo(CORREO), conMensaje(H.MENSAJES.servidor));
  await assert.rejects(R.verificarCodigo(CORREO, CODIGO), conMensaje(H.MENSAJES.servidor));
  await assert.rejects(R.restablecerContrasena(TOKEN_REST, NUEVA), conMensaje(H.MENSAJES.servidor));
  globalThis.fetch = (async () => { throw new TypeError('Network request failed'); }) as unknown as typeof fetch;
  await assert.rejects(R.solicitarCodigo(CORREO), conMensaje(H.MENSAJES.red));
});

// ------------------------------ paso 2 ------------------------------
test('paso 2: POST exacto y devuelve el token con su vigencia', async () => {
  simular(() => json({ token_restablecimiento: TOKEN_REST, expira_en: 300 }));
  assert.deepEqual(await R.verificarCodigo(` ${CORREO}`, ` ${CODIGO} `), { token: TOKEN_REST, expiraEn: 300 });
  assert.equal(vistos[0].url, 'http://api.test/api/password/verificar-codigo');
  assert.deepEqual(vistos[0].cuerpo, { correo: CORREO, codigo: CODIGO });
  assert.equal(vistos[0].cabeceras.Authorization, undefined);
});

test('paso 2: 400 → «Código incorrecto o vencido.»; 429 → demasiados intentos', async () => {
  simular(() => json({ error: 'texto distinto' }, 400));
  await assert.rejects(R.verificarCodigo(CORREO, CODIGO), conMensaje(R.MENSAJE_CODIGO_INVALIDO));
  simular(() => json({}, 429));
  await assert.rejects(R.verificarCodigo(CORREO, CODIGO), conMensaje(R.MENSAJE_LIMITE));
});

test('paso 2: código que no son 6 dígitos → error sin llamar a la red', async () => {
  simular(() => json({}));
  for (const c of ['', '12345', '1234567', '12a456']) await assert.rejects(R.verificarCodigo(CORREO, c), conMensaje(R.MENSAJE_CODIGO_INVALIDO));
  assert.equal(vistos.length, 0);
});

test('paso 2: respuesta sin token → respuesta inesperada', async () => {
  simular(() => json({ expira_en: 300 }));
  await assert.rejects(R.verificarCodigo(CORREO, CODIGO), conMensaje(H.MENSAJES.respuesta));
});

// ------------------------------ paso 3 ------------------------------
test('paso 3: POST exacto (el token solo en el cuerpo) y sin Authorization', async () => {
  H.fijarTokenSesion(TOKEN_SESION, [API]);
  simular(() => json({ mensaje: 'Contraseña actualizada.' }));
  await R.restablecerContrasena(TOKEN_REST, NUEVA);
  assert.equal(vistos[0].url, 'http://api.test/api/password/restablecer');
  assert.ok(!vistos[0].url.includes(TOKEN_REST));
  assert.deepEqual(vistos[0].cuerpo, { token_restablecimiento: TOKEN_REST, contrasena_nueva: NUEVA });
  assert.equal(vistos[0].cabeceras.Authorization, undefined);
});

test('paso 3: la política se valida antes de enviar (sin red)', async () => {
  simular(() => json({}));
  await assert.rejects(R.restablecerContrasena(TOKEN_REST, 'abcdefghi12'), conMensaje(R.REGLA_LONGITUD));
  await assert.rejects(R.restablecerContrasena(TOKEN_REST, 'abcdefghijkl'), conMensaje(R.REGLA_LETRA_NUMERO));
  assert.equal(vistos.length, 0);
});

test('paso 3: 400 con la regla del servidor la muestra; 400 de token inválido → vuelta a la pantalla 1', async () => {
  simular(() => json({ error: 'La contraseña nueva debe ser distinta de la actual.' }, 400));
  await assert.rejects(R.restablecerContrasena(TOKEN_REST, NUEVA), (e: InstanceType<typeof H.ErrorApi>) =>
    e.message === 'La contraseña nueva debe ser distinta de la actual.' && !R.esTokenVencido(e));
  simular(() => json({ error: R.MENSAJE_CODIGO_INVALIDO }, 400));
  await assert.rejects(R.restablecerContrasena(TOKEN_REST, NUEVA), (e: unknown) => R.esTokenVencido(e));
});

test('un 401 en estas rutas nunca cierra una sesión (no llevan token)', async () => {
  H.fijarTokenSesion(TOKEN_SESION, [API]);
  simular(() => json({ error: 'x' }, 401));
  await assert.rejects(R.solicitarCodigo(CORREO));
  await assert.rejects(R.restablecerContrasena(TOKEN_REST, NUEVA));
  assert.equal(cierres, 0);
});

// ------------------------------ política ------------------------------
test('política: 11 caracteres falla, 12 con letra y número pasa, más de 72 bytes falla', () => {
  assert.equal(R.reglaIncumplida('abcdefghi12'), R.REGLA_LONGITUD);
  assert.equal(R.reglaIncumplida('abcdefghij12'), null);
  assert.equal(R.reglaIncumplida('ñandú segura 9'), null);
  assert.equal(R.reglaIncumplida('a1' + 'x'.repeat(70)), null); // 72 bytes
  assert.equal(R.reglaIncumplida('a1' + 'x'.repeat(71)), R.REGLA_BYTES);
  assert.equal(R.reglaIncumplida('ñ'.repeat(37) + '1'), R.REGLA_BYTES); // 38 caracteres, 75 bytes
  assert.equal(R.reglaIncumplida('123456789012'), R.REGLA_LETRA_NUMERO);
  assert.equal(R.reglaIncumplida('abcdefghijkl'), R.REGLA_LETRA_NUMERO);
  assert.equal(R.bytesUtf8('ñ'), 2);
});

test('reglas visibles: se marcan al cumplirse', () => {
  const marcadas = (c: string) => R.REGLAS_VISIBLES.filter((r) => r.cumple(c)).map((r) => r.id);
  assert.deepEqual(marcadas(''), []);
  assert.deepEqual(marcadas('abc'), ['letra']);
  assert.deepEqual(marcadas('abcdefghij12'), ['longitud', 'letra', 'numero']);
});

// ------------------------------ flujo y limpieza ------------------------------
test('flujo: estado inicial vacío; código enviado reinicia 5:00 y 60 s; el token borra el código', () => {
  const inicio = R.estadoInicial();
  assert.deepEqual({ codigo: inicio.codigo, token: inicio.token, paso: inicio.paso }, { codigo: '', token: '', paso: 'correo' });
  const t = 1_000_000;
  const e2 = R.conCodigoEnviado({ ...inicio, correo: ` ${CORREO} ` }, ` ${CORREO} `, t);
  assert.equal(e2.paso, 'codigo');
  assert.equal(e2.correo, CORREO);
  assert.equal(R.segundosRestantes(e2.codigoVenceEn, t), 300);
  assert.equal(R.segundosRestantes(e2.reenvioDisponibleEn, t), 60);
  assert.equal(e2.mensaje, R.MENSAJE_SOLICITUD);
  const e3 = R.conToken({ ...e2, codigo: CODIGO }, { token: TOKEN_REST, expiraEn: 300 }, t + 5000);
  assert.equal(e3.paso, 'nueva');
  assert.equal(e3.codigo, '');
  assert.equal(e3.token, TOKEN_REST);
});

test('flujo: el token vencido vuelve a la pantalla 1 sin código ni token y con el aviso', () => {
  const t = 1_000_000;
  const e3 = R.conToken(R.conCodigoEnviado(R.estadoInicial(), CORREO, t), { token: TOKEN_REST, expiraEn: 300 }, t);
  assert.equal(R.tokenVencido(e3, t + 299_000), false);
  assert.equal(R.tokenVencido(e3, t + 300_000), true);
  const e1 = R.tiempoTerminado(e3);
  assert.deepEqual(
    { paso: e1.paso, codigo: e1.codigo, token: e1.token, tokenVenceEn: e1.tokenVenceEn, mensaje: e1.mensaje },
    { paso: 'correo', codigo: '', token: '', tokenVenceEn: 0, mensaje: R.MENSAJE_TIEMPO_TERMINADO },
  );
});

test('flujo: reenviar desde el paso 2 borra el código escrito y reinicia la cuenta', () => {
  const t = 1_000_000;
  const e2 = { ...R.conCodigoEnviado(R.estadoInicial(), CORREO, t), codigo: '123' };
  const reenviado = R.conCodigoEnviado(e2, e2.correo, t + 61_000);
  assert.equal(reenviado.codigo, '');
  assert.equal(R.segundosRestantes(reenviado.codigoVenceEn, t + 61_000), 300);
});

test('cuenta regresiva: formato y texto para el lector de pantalla', () => {
  assert.equal(R.formatoCuenta(300), '5:00');
  assert.equal(R.formatoCuenta(59), '0:59');
  assert.equal(R.formatoCuenta(-3), '0:00');
  assert.equal(R.segundosRestantes(1000, 5000), 0);
  assert.equal(R.cuentaParaLector(61), 'Tiempo restante: 1 minuto y 1 segundo');
});

// ------------------------------ nada sensible en logs ------------------------------
test('ni el correo, ni el código, ni el token, ni la contraseña aparecen en el registro de desarrollo', async () => {
  (globalThis as { __DEV__?: boolean }).__DEV__ = true;
  const lineas: string[] = [];
  const log = console.log;
  console.log = (...a: unknown[]) => { lineas.push(a.map(String).join(' ')); };
  try {
    simular(() => json({ mensaje: 'ok' }));
    await R.solicitarCodigo(CORREO);
    simular(() => json({ token_restablecimiento: TOKEN_REST, expira_en: 300 }));
    await R.verificarCodigo(CORREO, CODIGO);
    simular(() => json({ error: `fallo token_restablecimiento=${TOKEN_REST} codigo=${CODIGO} contrasena_nueva: ${NUEVA}`, details: CORREO }, 500));
    await R.restablecerContrasena(TOKEN_REST, NUEVA).catch(() => {});
    await R.verificarCodigo(CORREO, CODIGO).catch(() => {});
  } finally {
    console.log = log;
  }
  assert.ok(lineas.length >= 4);
  const todo = lineas.join(' | ');
  for (const dato of [CORREO, CODIGO, TOKEN_REST, NUEVA]) assert.ok(!todo.includes(dato));
});

test('enmascarar cubre código, token de restablecimiento y contraseña nueva', () => {
  const texto = H.enmascarar(`{"codigo": "${CODIGO}", "token_restablecimiento": "${TOKEN_REST}", "contrasena_nueva": "${NUEVA}"}`);
  for (const dato of [CODIGO, TOKEN_REST, NUEVA]) assert.ok(!texto.includes(dato));
  assert.ok(!H.enmascarar(`contrasena_nueva=${NUEVA}`).includes(NUEVA));
});

test('el código y el token no se guardan fuera del estado de la pantalla ni se registran', () => {
  const archivos = [
    './recuperacion.ts',
    '../screens/RecuperacionContrasena/RecuperacionContrasena.tsx',
    '../screens/RecuperacionContrasena/PasoCorreo.tsx',
    '../screens/RecuperacionContrasena/PasoCodigo.tsx',
    '../screens/RecuperacionContrasena/PasoNuevaContrasena.tsx',
  ];
  for (const ruta of archivos) {
    const fuente = readFileSync(new URL(ruta, import.meta.url), 'utf8');
    // Usos reales, no comentarios: almacenamiento persistente, logs y parámetros de navegación
    assert.ok(!/expo-secure-store|SecureStore\.|AsyncStorage|console\.|navigation\.|setParams/.test(fuente), ruta);
  }
});
