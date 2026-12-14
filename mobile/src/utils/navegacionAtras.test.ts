// Botón «atrás» de Android (REQ-010, ADR-0016, TASK-076): prioridad, subpantallas, autenticación, pestañas, raíz con
// doble pulsación, restauración de la sesión y que ninguna combinación de estados dé una acción inválida.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  decidirAtras,
  subpantallaVisible,
  PESTANA_INICIO,
  VENTANA_SALIDA_MS,
  type EstadoNavegacion,
  type AccionAtras,
  type RolNav,
  type Subpantalla,
  type PasoInterno,
  type PantallaAuth,
  type BanderasSubpantalla,
} from './navegacionAtras.ts';
import { estadoInicial, conCodigoEnviado, conToken, retrocederRecuperacion } from '../services/recuperacion.ts';

const T = 1_000_000;
const sinSesion: EstadoNavegacion = {
  restaurando: false,
  rol: null,
  pantallaAuth: 'login',
  pasoInterno: 'credenciales',
  subpantalla: null,
  pestanaActiva: 'Inicio',
  ultimoAtrasRaiz: null,
};
const conSesion = (rol: RolNav, cambios: Partial<EstadoNavegacion> = {}): EstadoNavegacion => ({
  ...sinSesion,
  rol,
  pasoInterno: null,
  pestanaActiva: PESTANA_INICIO[rol],
  ...cambios,
});

// ---- restauración ----
test('mientras se restaura la sesión, el «atrás» se ignora (con o sin sesión, en cualquier pantalla)', () => {
  assert.deepEqual(decidirAtras({ ...sinSesion, restaurando: true }, T), { tipo: 'ignorar' });
  assert.deepEqual(decidirAtras(conSesion('medico', { restaurando: true, subpantalla: 'detallePaciente' }), T), { tipo: 'ignorar' });
  assert.deepEqual(decidirAtras({ ...sinSesion, restaurando: true, ultimoAtrasRaiz: T - 10 }, T), { tipo: 'ignorar' });
});

// ---- subpantallas ----
test('cada subpantalla se cierra como su flecha', () => {
  const casos: [RolNav, Subpantalla][] = [
    ['paciente', 'editarPerfil'], ['paciente', 'registrarToma'],
    ['medico', 'editarMedico'], ['medico', 'registrandoPaciente'], ['medico', 'detallePaciente'],
    ['admin', 'detalleSolicitud'],
  ];
  for (const [rol, sub] of casos) {
    assert.deepEqual(decidirAtras(conSesion(rol, { subpantalla: sub }), T), { tipo: 'cerrarSubpantalla', subpantalla: sub });
    // la subpantalla gana a la pestaña secundaria y a la raíz
    assert.deepEqual(decidirAtras(conSesion(rol, { subpantalla: sub, pestanaActiva: 'Perfil', ultimoAtrasRaiz: T - 1 }), T),
      { tipo: 'cerrarSubpantalla', subpantalla: sub });
  }
});

const banderas = (b: Partial<BanderasSubpantalla>): BanderasSubpantalla => ({
  rol: null, editarPerfil: false, hayPerfilPaciente: true, registrarToma: false, editarMedico: false,
  hayPerfilMedico: true, registrandoPaciente: false, detallePaciente: false, detalleSolicitud: false, ...b,
});

test('subpantalla visible: la misma prioridad que renderScreen (la de encima primero)', () => {
  assert.equal(subpantallaVisible(banderas({ rol: 'paciente', editarPerfil: true, registrarToma: true })), 'editarPerfil');
  assert.equal(subpantallaVisible(banderas({ rol: 'paciente', editarPerfil: true, hayPerfilPaciente: false, registrarToma: true })), 'registrarToma');
  assert.equal(subpantallaVisible(banderas({ rol: 'paciente', registrarToma: true })), 'registrarToma');
  assert.equal(subpantallaVisible(banderas({ rol: 'medico', registrandoPaciente: true, detallePaciente: true })), 'registrandoPaciente');
  assert.equal(subpantallaVisible(banderas({ rol: 'medico', editarMedico: true, detallePaciente: true })), 'editarMedico');
  assert.equal(subpantallaVisible(banderas({ rol: 'medico', editarMedico: true, hayPerfilMedico: false, detallePaciente: true })), 'detallePaciente');
  assert.equal(subpantallaVisible(banderas({ rol: 'admin', detalleSolicitud: true })), 'detalleSolicitud');
  // banderas de otro rol no cuentan
  assert.equal(subpantallaVisible(banderas({ rol: 'admin', detallePaciente: true, registrarToma: true })), null);
  assert.equal(subpantallaVisible(banderas({ rol: 'paciente', detalleSolicitud: true })), null);
  assert.equal(subpantallaVisible(banderas({ rol: null, registrarToma: true })), null);
});

test('médico: registrando toma vuelve al detalle, y el detalle vuelve a la lista', () => {
  const b = banderas({ rol: 'medico', registrandoPaciente: true, detallePaciente: true });
  const primero = decidirAtras(conSesion('medico', { subpantalla: subpantallaVisible(b) }), T);
  assert.deepEqual(primero, { tipo: 'cerrarSubpantalla', subpantalla: 'registrandoPaciente' });
  const segundo = decidirAtras(conSesion('medico', { subpantalla: subpantallaVisible({ ...b, registrandoPaciente: false }) }), T);
  assert.deepEqual(segundo, { tipo: 'cerrarSubpantalla', subpantalla: 'detallePaciente' });
});

// ---- autenticación ----
test('login: el paso del código vuelve a las credenciales; las credenciales son la raíz', () => {
  assert.deepEqual(decidirAtras({ ...sinSesion, pasoInterno: 'otp' }, T), { tipo: 'pasoAnterior' });
  assert.deepEqual(decidirAtras(sinSesion, T), { tipo: 'avisarSalida' });
  assert.deepEqual(decidirAtras({ ...sinSesion, pasoInterno: null }, T), { tipo: 'avisarSalida' });
});

test('solicitud de registro: vuelve al login', () => {
  assert.deepEqual(decidirAtras({ ...sinSesion, pantallaAuth: 'registro', pasoInterno: null }, T), { tipo: 'irALogin' });
});

test('recuperación: paso 2 y paso 3 → paso anterior (pantalla 1); paso 1 → login', () => {
  assert.deepEqual(decidirAtras({ ...sinSesion, pantallaAuth: 'recuperar', pasoInterno: 'codigo' }, T), { tipo: 'pasoAnterior' });
  assert.deepEqual(decidirAtras({ ...sinSesion, pantallaAuth: 'recuperar', pasoInterno: 'nueva' }, T), { tipo: 'pasoAnterior' });
  assert.deepEqual(decidirAtras({ ...sinSesion, pantallaAuth: 'recuperar', pasoInterno: 'correo' }, T), { tipo: 'irALogin' });
  assert.deepEqual(decidirAtras({ ...sinSesion, pantallaAuth: 'recuperar', pasoInterno: null }, T), { tipo: 'irALogin' });
  // la recuperación nunca sale de la app ni con doble pulsación
  assert.deepEqual(decidirAtras({ ...sinSesion, pantallaAuth: 'recuperar', pasoInterno: 'correo', ultimoAtrasRaiz: T - 1 }, T), { tipo: 'irALogin' });
});

test('recuperación: retroceder desde el paso 2 (código sin consumir) y desde el 3 (ya consumido) lleva al paso 1 sin código ni token', () => {
  const e2 = { ...conCodigoEnviado(estadoInicial(), 'usuaria.prueba@ejemplo.test', T), codigo: '123' };
  const e3 = conToken(e2, { token: 'token-de-prueba', expiraEn: 300 }, T);
  for (const e of [e2, e3]) {
    const r = retrocederRecuperacion(e);
    assert.equal(r.paso, 'correo');
    assert.equal(r.codigo, '');
    assert.equal(r.token, '');
    assert.equal(r.tokenVenceEn, 0);
    assert.equal(r.correo, 'usuaria.prueba@ejemplo.test');
  }
  // desde el paso 3 nunca vuelve al 2 (su código ya se consumió)
  assert.notEqual(retrocederRecuperacion(e3).paso, 'codigo');
});

// ---- pestañas ----
test('pestaña secundaria → pestaña de inicio del rol', () => {
  const secundarias: Record<RolNav, string[]> = {
    paciente: ['Historial', 'ChatBot', 'Perfil'],
    medico: ['Alertas', 'Reportes', 'Perfil'],
    admin: ['Usuarios', 'Auditoria', 'Perfil'],
  };
  for (const rol of Object.keys(secundarias) as RolNav[]) {
    for (const p of secundarias[rol]) {
      assert.deepEqual(decidirAtras(conSesion(rol, { pestanaActiva: p }), T), { tipo: 'irAPestana', pestana: PESTANA_INICIO[rol] });
    }
  }
});

// ---- raíz y doble pulsación ----
test('raíz con sesión (pestaña de inicio): primera pulsación avisa, segunda dentro de la ventana sale', () => {
  for (const rol of ['paciente', 'medico', 'admin'] as RolNav[]) {
    assert.deepEqual(decidirAtras(conSesion(rol), T), { tipo: 'avisarSalida' });
    assert.deepEqual(decidirAtras(conSesion(rol, { ultimoAtrasRaiz: T }), T + 500), { tipo: 'salir' });
  }
});

test('doble pulsación: límites de la ventana de 2 s', () => {
  const en = (ms: number) => decidirAtras({ ...sinSesion, ultimoAtrasRaiz: T }, T + ms).tipo;
  assert.equal(en(0), 'salir');
  assert.equal(en(1), 'salir');
  assert.equal(en(VENTANA_SALIDA_MS - 1), 'salir');
  assert.equal(en(VENTANA_SALIDA_MS), 'avisarSalida');
  assert.equal(en(VENTANA_SALIDA_MS + 5000), 'avisarSalida');
  assert.equal(en(-1), 'avisarSalida'); // reloj hacia atrás: nunca sale por error
  assert.equal(decidirAtras({ ...sinSesion, ultimoAtrasRaiz: Number.NaN }, T).tipo, 'avisarSalida');
});

test('la doble pulsación no sale desde una subpantalla, un paso o una pestaña secundaria', () => {
  const reciente = { ultimoAtrasRaiz: T - 10 };
  assert.equal(decidirAtras(conSesion('paciente', { ...reciente, subpantalla: 'registrarToma' }), T).tipo, 'cerrarSubpantalla');
  assert.equal(decidirAtras(conSesion('medico', { ...reciente, pestanaActiva: 'Alertas' }), T).tipo, 'irAPestana');
  assert.equal(decidirAtras({ ...sinSesion, ...reciente, pasoInterno: 'otp' }, T).tipo, 'pasoAnterior');
  assert.equal(decidirAtras({ ...sinSesion, ...reciente, pantallaAuth: 'registro' }, T).tipo, 'irALogin');
});

// ---- todas las combinaciones ----
test('ninguna combinación de estados devuelve una acción inválida o ambigua', () => {
  const roles: (RolNav | null)[] = [null, 'paciente', 'medico', 'admin'];
  const pantallas: PantallaAuth[] = ['login', 'registro', 'recuperar'];
  const pasos: (PasoInterno | null)[] = [null, 'credenciales', 'otp', 'correo', 'codigo', 'nueva'];
  const subs: (Subpantalla | null)[] = [null, 'editarPerfil', 'registrarToma', 'editarMedico', 'registrandoPaciente', 'detallePaciente', 'detalleSolicitud'];
  const pestanas = ['Inicio', 'Pacientes', 'Solicitudes', 'Historial', 'ChatBot', 'Alertas', 'Reportes', 'Usuarios', 'Auditoria', 'Perfil'];
  const ultimos = [null, T, T - 1999, T - 2000, T + 1];
  const validos = new Set(['ignorar', 'cerrarSubpantalla', 'pasoAnterior', 'irALogin', 'irAPestana', 'avisarSalida', 'salir']);
  let n = 0;
  for (const restaurando of [false, true]) for (const rol of roles) for (const pantallaAuth of pantallas)
    for (const pasoInterno of pasos) for (const subpantalla of subs) for (const pestanaActiva of pestanas) for (const ultimoAtrasRaiz of ultimos) {
      const e: EstadoNavegacion = { restaurando, rol, pantallaAuth, pasoInterno, subpantalla, pestanaActiva, ultimoAtrasRaiz };
      const a: AccionAtras = decidirAtras(e, T);
      n += 1;
      assert.ok(validos.has(a.tipo), JSON.stringify(e));
      if (restaurando) { assert.equal(a.tipo, 'ignorar'); continue; }
      assert.notEqual(a.tipo, 'ignorar');
      if (rol === null) {
        assert.ok(!['cerrarSubpantalla', 'irAPestana'].includes(a.tipo), JSON.stringify(e)); // sin sesión no hay pestañas ni subpantallas
        if (pantallaAuth !== 'login') assert.ok(['pasoAnterior', 'irALogin'].includes(a.tipo)); // nunca sale desde registro o recuperación
      } else {
        assert.ok(!['pasoAnterior', 'irALogin'].includes(a.tipo), JSON.stringify(e)); // con sesión no hay pasos de autenticación
        if (a.tipo === 'cerrarSubpantalla') assert.equal(a.subpantalla, subpantalla);
        if (a.tipo === 'irAPestana') assert.equal(a.pestana, PESTANA_INICIO[rol]);
        if (subpantalla) assert.equal(a.tipo, 'cerrarSubpantalla');
      }
      if (a.tipo === 'salir') assert.ok(ultimoAtrasRaiz !== null && T - ultimoAtrasRaiz >= 0 && T - ultimoAtrasRaiz < VENTANA_SALIDA_MS);
    }
  assert.equal(n, 2 * 4 * 3 * 6 * 7 * 10 * 5);
});
