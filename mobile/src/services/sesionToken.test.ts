// Token de sesión en la app (ADR-0014, TASK-014c y TASK-014d): sesión válida, lectura de verify-otp, encabezado Authorization
// solo hacia el backend, 401 de sesión terminada (salvo login y verify-otp), 403 sin cerrar sesión y token fuera
// de los logs. fetch y XMLHttpRequest simulados; sesion.ts no se importa (usa un módulo nativo).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

process.env.EXPO_PUBLIC_API_URL = 'http://api.test';
process.env.EXPO_PUBLIC_NLP_URL = 'http://nlp.test';
delete process.env.EXPO_PUBLIC_USE_MOCK;

const { verificarOtp, esSesionValida, pareceToken, MENSAJE_SIN_TOKEN } = await import('./auth.ts');
const H = await import('./http.ts');
const { obtenerRegistros } = await import('./glucosa.ts');
const { consultarChatbot } = await import('./chatbot.ts');

const API = 'http://api.test';
const TOKEN = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIyMCJ9.firmaDePrueba_0123456789-abcdefghijklmnop';

type Visto = { url: string; metodo: string; cabeceras: Record<string, string> };
const vistos: Visto[] = [];
const original = globalThis.fetch;
const json = (c: unknown, s = 200) => new Response(JSON.stringify(c), { status: s, headers: { 'content-type': 'application/json' } });

function simular(respuesta: (v: Visto) => Response) {
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const v = { url, metodo: init?.method ?? 'GET', cabeceras: { ...(init?.headers as Record<string, string>) } };
    vistos.push(v);
    return respuesta(v);
  }) as unknown as typeof fetch;
}
const auth = (v: Visto | undefined) => v?.cabeceras.Authorization;

let cierres = 0;
test.beforeEach(() => {
  vistos.length = 0;
  cierres = 0;
  H.fijarTokenSesion(null, '');
  H.alTerminarLaSesion(() => { cierres += 1; });
});
test.afterEach(() => {
  globalThis.fetch = original;
  H.alTerminarLaSesion(null);
  H.fijarTokenSesion(null, '');
  delete (globalThis as { XMLHttpRequest?: unknown }).XMLHttpRequest;
  delete (globalThis as { __DEV__?: boolean }).__DEV__;
});

// ------------------------------ sesión válida ------------------------------
test('médico o paciente sin token: sesión inválida; con token: válida', () => {
  for (const rol of ['medico', 'paciente'] as const) {
    assert.equal(esSesionValida({ id_usuario: 20, id_rol: 8, rol }), false);
    assert.equal(esSesionValida({ id_usuario: 20, id_rol: 8, rol, token: '' }), false);
    assert.equal(esSesionValida({ id_usuario: 20, id_rol: 8, rol, token: 'no-es-un-jwt' }), false);
    assert.equal(esSesionValida({ id_usuario: 20, id_rol: 8, rol, token: TOKEN }), true);
  }
});

test('administrador sin token: la sesión sigue siendo válida', () => {
  assert.equal(esSesionValida({ id_usuario: 1, id_rol: 1, rol: 'admin' }), true);
});

test('sesión vencida: inválida (se pide iniciar sesión de nuevo)', () => {
  const ahora = 1_000_000;
  assert.equal(esSesionValida({ id_usuario: 20, id_rol: 8, rol: 'medico', token: TOKEN, expira: ahora - 1 }, ahora), false);
  assert.equal(esSesionValida({ id_usuario: 20, id_rol: 8, rol: 'medico', token: TOKEN, expira: ahora + 1 }, ahora), true);
  assert.equal(esSesionValida({ id_usuario: 20, id_rol: 8, rol: 'medico', token: TOKEN, expira: 'mañana' }, ahora), false);
});

test('pareceToken: tres partes base64url y longitud razonable', () => {
  assert.equal(pareceToken(TOKEN), true);
  for (const x of [undefined, null, 5, '', 'a.b', 'a.b.c.d', 'a b.c.d', 'a.' + 'b'.repeat(5000) + '.c']) assert.equal(pareceToken(x), false);
});

// ------------------------------ verify-otp ------------------------------
test('verify-otp de médico y paciente: guarda token y vencimiento', async () => {
  for (const [rol, id_rol] of [['medico', 8], ['paciente', 7]] as const) {
    simular(() => json({ id_usuario: 20, rol, id_rol, message: 'Login exitoso', token: TOKEN, expires_in: 18000 }));
    const antes = Date.now();
    const s = await verificarOtp(20, '123456');
    assert.equal(s.token, TOKEN);
    assert.ok(s.expira! >= antes + 18000 * 1000 && s.expira! <= Date.now() + 18000 * 1000);
    assert.equal(esSesionValida(s), true);
  }
});

test('verify-otp de médico o paciente SIN token: no crea la sesión y da un mensaje genérico', async () => {
  for (const rol of ['medico', 'paciente']) {
    simular(() => json({ id_usuario: 20, rol, id_rol: 8, message: 'Login exitoso' }));
    await assert.rejects(verificarOtp(20, '123456'), (e: InstanceType<typeof H.ErrorApi>) => e.message === MENSAJE_SIN_TOKEN);
  }
});

test('verify-otp del administrador: como siempre, sin token', async () => {
  simular(() => json({ id_usuario: 1, rol: 'administrador', id_rol: 1, message: 'Login exitoso' }));
  assert.deepEqual(await verificarOtp(1, '123456'), { id_usuario: 1, id_rol: 1, rol: 'admin' });
});

// ------------------------------ encabezado ------------------------------
test('con sesión: Authorization: Bearer en las peticiones al backend', async () => {
  H.fijarTokenSesion(TOKEN, API);
  simular(() => json([]));
  await obtenerRegistros(7);
  assert.equal(vistos[0].url, 'http://api.test/api/pacientes/registros/7');
  assert.equal(auth(vistos[0]), `Bearer ${TOKEN}`);
});

test('sin sesión, o con el administrador (sin token): no hay encabezado', async () => {
  simular(() => json([]));
  await obtenerRegistros(7);
  H.fijarTokenSesion(undefined, API); // administrador: la sesión no trae token
  await obtenerRegistros(7);
  assert.equal(auth(vistos[0]), undefined);
  assert.equal(auth(vistos[1]), undefined);
});

test('el token solo va a las bases registradas: sin la del NLP no va al chatbot, y nunca a otro origen', async () => {
  H.fijarTokenSesion(TOKEN, API);
  simular(() => json({ respuesta: 'Hola.' }));
  await consultarChatbot('hola');
  await H.solicitar({ base: 'http://otro.test', ruta: '/api/pacientes/registros/7' });
  await H.solicitar({ base: 'http://api.test.evil', ruta: '/x' });
  assert.equal(vistos[0].url, 'http://nlp.test/api/chatbot/consulta');
  assert.deepEqual(vistos.map(auth), [undefined, undefined, undefined]);
});

test('login y verify-otp nunca llevan el encabezado', async () => {
  H.fijarTokenSesion(TOKEN, API);
  simular(() => json({ id_usuario: 7 }));
  await H.solicitar({ base: API, ruta: '/api/login', metodo: 'POST', cuerpo: {} });
  await H.solicitar({ base: API, ruta: '/api/verify-otp', metodo: 'POST', cuerpo: {} });
  assert.deepEqual(vistos.map(auth), [undefined, undefined]);
});

class XhrFalso {
  static enviados: Record<string, string>[] = [];
  status = 200;
  responseText = '{}';
  timeout = 0;
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  ontimeout: (() => void) | null = null;
  private h: Record<string, string> = {};
  open() {}
  setRequestHeader(k: string, v: string) { this.h[k] = v; }
  getResponseHeader() { return null; }
  send() { XhrFalso.enviados.push(this.h); queueMicrotask(() => this.onload?.()); }
}

test('FormData por XMLHttpRequest: encabezado con sesión y sin él cuando no hay sesión', async () => {
  XhrFalso.enviados = [];
  (globalThis as { XMLHttpRequest?: unknown }).XMLHttpRequest = XhrFalso;
  H.fijarTokenSesion(TOKEN, API);
  await H.solicitar({ base: API, ruta: '/api/medicos/actualizar/8', metodo: 'PUT', cuerpo: new FormData() });
  H.fijarTokenSesion(null, '');
  await H.solicitar({ base: API, ruta: '/api/pacientes/registrarPaciente', metodo: 'POST', cuerpo: new FormData() });
  assert.equal(XhrFalso.enviados[0].Authorization, `Bearer ${TOKEN}`);
  assert.equal(XhrFalso.enviados[1].Authorization, undefined);
});

// ------------------------------ 401 y 403 ------------------------------
test('401 en una ruta protegida: sesión terminada, se avisa a la app y se olvida el token', async () => {
  H.fijarTokenSesion(TOKEN, API);
  simular(() => json({ error: 'Tu sesión no es válida o terminó. Inicia sesión de nuevo.' }, 401));
  await assert.rejects(obtenerRegistros(7), (e: InstanceType<typeof H.ErrorApi>) =>
    e.codigo === 'sesion' && e.estado === 401 && e.message === H.MENSAJE_SESION_TERMINADA);
  assert.equal(cierres, 1);
  simular(() => json([]));
  await obtenerRegistros(7);
  assert.equal(auth(vistos.at(-1)), undefined);
});

test('401 de login y de verify-otp: credenciales u OTP incorrectos, NO cierra la sesión', async () => {
  H.fijarTokenSesion(TOKEN, API);
  simular(() => json({ error: 'Código incorrecto o expirado' }, 401));
  await assert.rejects(verificarOtp(7, '000000'), (e: InstanceType<typeof H.ErrorApi>) => e.message === 'Código incorrecto o expirado.');
  await assert.rejects(
    H.solicitar({ base: API, ruta: '/api/login', metodo: 'POST', cuerpo: {}, mensajes: { 401: 'Correo o contraseña incorrectos.' } }),
    (e: InstanceType<typeof H.ErrorApi>) => e.message === 'Correo o contraseña incorrectos.' && e.codigo === 'http',
  );
  assert.equal(cierres, 0);
  simular(() => json([]));
  await obtenerRegistros(7);
  assert.equal(auth(vistos.at(-1)), `Bearer ${TOKEN}`); // el token sigue
});

test('403: «No tienes permiso para esta acción.», sin el texto del servidor y sin cerrar la sesión', async () => {
  H.fijarTokenSesion(TOKEN, API);
  simular(() => json({ error: 'detalle del servidor con id 99' }, 403));
  await assert.rejects(
    H.solicitar({ base: API, ruta: '/api/pacientes/registros/99', mensajes: { 403: 'otro texto' } }),
    (e: InstanceType<typeof H.ErrorApi>) => e.codigo === 'permiso' && e.message === H.MENSAJE_SIN_PERMISO,
  );
  assert.equal(cierres, 0);
  simular(() => json([]));
  await obtenerRegistros(7);
  assert.equal(auth(vistos.at(-1)), `Bearer ${TOKEN}`);
});

test('401 sin token (administrador): comportamiento de siempre, no cierra nada', async () => {
  simular(() => json({ error: 'No autorizado' }, 401));
  await assert.rejects(H.solicitar({ base: API, ruta: '/api/administradores/medicos/activos' }),
    (e: InstanceType<typeof H.ErrorApi>) => e.codigo === 'http' && e.message === 'No autorizado');
  assert.equal(cierres, 0);
});

test('5xx con token: los mensajes técnicos siguen ocultos', async () => {
  H.fijarTokenSesion(TOKEN, API);
  simular(() => json({ error: 'duplicate key value violates unique constraint' }, 500));
  await assert.rejects(obtenerRegistros(7), (e: InstanceType<typeof H.ErrorApi>) => e.message === H.MENSAJES.servidor);
});

// ------------------------------ el token nunca en logs ------------------------------
test('el token no aparece en el registro de desarrollo (éxito, 401, 403, 500 y fallo de red)', async () => {
  (globalThis as { __DEV__?: boolean }).__DEV__ = true;
  const lineas: string[] = [];
  const log = console.log;
  console.log = (...a: unknown[]) => { lineas.push(a.map(String).join(' ')); };
  try {
    for (const estado of [200, 403, 500, 401]) {
      H.fijarTokenSesion(TOKEN, API);
      simular(() => json(estado === 500 ? { error: `fallo con token=${TOKEN}`, details: `Bearer ${TOKEN}` } : [], estado));
      await obtenerRegistros(7).catch(() => {});
    }
    H.fijarTokenSesion(TOKEN, API);
    globalThis.fetch = (async () => { throw new TypeError(`Network request failed Bearer ${TOKEN}`); }) as unknown as typeof fetch;
    await obtenerRegistros(7).catch(() => {});
  } finally {
    console.log = log;
  }
  assert.ok(lineas.length >= 5);
  const todo = lineas.join('\n');
  assert.ok(!todo.includes(TOKEN));
  assert.ok(!todo.includes(TOKEN.split('.')[2]));
});

test('enmascarar oculta tokens y sesion.ts no escribe en la consola', () => {
  assert.ok(!H.enmascarar(`Authorization: Bearer ${TOKEN}`).includes(TOKEN.split('.')[2]));
  assert.ok(!H.enmascarar(`token=${TOKEN}`).includes(TOKEN));
  const fuente = readFileSync(new URL('./sesion.ts', import.meta.url), 'utf8');
  assert.ok(!/console\./.test(fuente));
});

// ------------------------------ chatbot (TASK-014d) ------------------------------
const NLP = 'http://nlp.test';

test('chatbot con sesión: Authorization: Bearer hacia el NLP; sin sesión, sin encabezado', async () => {
  H.fijarTokenSesion(TOKEN, [API, NLP]);
  simular(() => json({ respuesta: 'Hola.' }));
  await consultarChatbot('hola');
  H.fijarTokenSesion(null, '');
  await consultarChatbot('hola');
  assert.equal(vistos[0].url, 'http://nlp.test/api/chatbot/consulta');
  assert.equal(auth(vistos[0]), `Bearer ${TOKEN}`);
  assert.equal(auth(vistos[1]), undefined);
});

test('con las bases del backend y del NLP, el token sigue sin ir a otro origen', async () => {
  H.fijarTokenSesion(TOKEN, [API, NLP]);
  simular(() => json({}));
  await H.solicitar({ base: 'http://otro.test', ruta: '/api/chatbot/consulta' });
  await H.solicitar({ base: 'http://nlp.test.evil', ruta: '/api/chatbot/consulta' });
  assert.deepEqual(vistos.map(auth), [undefined, undefined]);
});

test('chatbot 401 con token: sesión terminada, se avisa a la app y se olvida el token', async () => {
  H.fijarTokenSesion(TOKEN, [API, NLP]);
  simular(() => json({ detail: 'Tu sesión no es válida o terminó. Inicia sesión de nuevo.' }, 401));
  await assert.rejects(consultarChatbot('hola'), (e: InstanceType<typeof H.ErrorApi>) =>
    e.codigo === 'sesion' && e.message === H.MENSAJE_SESION_TERMINADA);
  assert.equal(cierres, 1);
  simular(() => json({ respuesta: 'Hola.' }));
  await consultarChatbot('hola');
  assert.equal(auth(vistos.at(-1)), undefined);
});

test('chatbot 403 con token: «No tienes permiso para esta acción.» sin cerrar la sesión', async () => {
  H.fijarTokenSesion(TOKEN, [API, NLP]);
  simular(() => json({ detail: 'prohibido' }, 403));
  await assert.rejects(consultarChatbot('hola'), (e: InstanceType<typeof H.ErrorApi>) =>
    e.codigo === 'permiso' && e.message === H.MENSAJE_SIN_PERMISO);
  assert.equal(cierres, 0);
});

test('chatbot 401 sin token (administrador): mensaje propio, no cierra la sesión', async () => {
  simular(() => json({ detail: 'Tu sesión no es válida o terminó. Inicia sesión de nuevo.' }, 401));
  await assert.rejects(consultarChatbot('hola'), (e: InstanceType<typeof H.ErrorApi>) =>
    e.codigo === 'http' && /médico o paciente/.test(e.message));
  assert.equal(cierres, 0);
});

test('el token no aparece en el registro de desarrollo de las consultas al chatbot', async () => {
  (globalThis as { __DEV__?: boolean }).__DEV__ = true;
  const lineas: string[] = [];
  const log = console.log;
  console.log = (...a: unknown[]) => { lineas.push(a.map(String).join(' ')); };
  try {
    for (const estado of [200, 403, 502, 401]) {
      H.fijarTokenSesion(TOKEN, [API, NLP]);
      simular(() => json(estado === 200 ? { respuesta: 'Hola.' } : { detail: `Bearer ${TOKEN}` }, estado));
      await consultarChatbot('mi glucosa marca 64').catch(() => {});
    }
  } finally {
    console.log = log;
  }
  assert.ok(lineas.length >= 4);
  const todo = lineas.join(' | ');
  assert.ok(!todo.includes(TOKEN) && !todo.includes(TOKEN.split('.')[2]) && !todo.includes('mi glucosa marca 64'));
});
