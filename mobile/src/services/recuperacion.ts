// Recuperación de contraseña (REQ-009, ADR-0015, TASK-073): las tres llamadas públicas, la política de la contraseña
// y la lógica del flujo como funciones puras (se prueban con node --test sin renderizar pantallas).
// El código y el token viven solo en el estado de la pantalla: este módulo no guarda nada ni registra nada.
import { API_BASE_URL, USE_MOCK } from './config.ts';
import { solicitar, ErrorApi, MENSAJES } from './http.ts';

export const MENSAJE_SOLICITUD = 'Si el correo está registrado, te enviamos un código.';
export const MENSAJE_CORREO_INVALIDO = 'Escribe un correo válido.';
export const MENSAJE_CODIGO_INVALIDO = 'Código incorrecto o vencido.';
export const MENSAJE_LIMITE = 'Demasiados intentos. Espera un momento e intenta de nuevo.';
export const MENSAJE_TIEMPO_TERMINADO = 'El tiempo terminó. Pide un código nuevo.';
export const MENSAJE_CODIGO_VENCIDO = 'El código venció. Pide uno nuevo con «Reenviar código».';
export const MENSAJE_NO_COINCIDEN = 'Las contraseñas no coinciden.';
export const MENSAJE_ACTUALIZADA = 'Contraseña actualizada. Inicia sesión.';

export const VIGENCIA_SEGUNDOS = 300;
export const ESPERA_REENVIO_SEGUNDOS = 60;
/** Modo simulado (EXPO_PUBLIC_USE_MOCK=true): sin red, este es el único código válido. */
export const CODIGO_SIMULADO = '123456';
const TOKEN_SIMULADO = 'token-de-restablecimiento-simulado';

// ---- política de la contraseña (la misma que valida el servidor) ----

export const REGLA_LONGITUD = 'La contraseña debe tener al menos 12 caracteres.';
export const REGLA_BYTES = 'La contraseña es demasiado larga (máximo 72 bytes).';
export const REGLA_LETRA_NUMERO = 'La contraseña debe incluir al menos una letra y un número.';

const LONGITUD_MINIMA = 12;
const MAX_BYTES = 72;

export function bytesUtf8(texto: string): number {
  return new TextEncoder().encode(texto).length;
}

const tieneLetra = (c: string) => /\p{L}/u.test(c);
const tieneNumero = (c: string) => /\p{Nd}/u.test(c);
// Longitud en caracteres (puntos de código), como len() en el servidor
const largo = (c: string) => Array.from(c).length;

/** Reglas visibles en la pantalla 3: se marcan al cumplirse. */
export const REGLAS_VISIBLES: { id: 'longitud' | 'letra' | 'numero'; texto: string; cumple: (c: string) => boolean }[] = [
  { id: 'longitud', texto: 'Al menos 12 caracteres', cumple: (c) => largo(c) >= LONGITUD_MINIMA },
  { id: 'letra', texto: 'Al menos una letra', cumple: tieneLetra },
  { id: 'numero', texto: 'Al menos un número', cumple: tieneNumero },
];

/** Primera regla incumplida (mismos textos que el servidor), o null. «Distinta de la actual» solo la sabe el servidor. */
export function reglaIncumplida(contrasena: string): string | null {
  if (largo(contrasena) < LONGITUD_MINIMA) return REGLA_LONGITUD;
  if (bytesUtf8(contrasena) > MAX_BYTES) return REGLA_BYTES;
  if (!tieneLetra(contrasena) || !tieneNumero(contrasena)) return REGLA_LETRA_NUMERO;
  return null;
}

// ---- llamadas al backend (públicas, sin Authorization) ----

const MENSAJES_COMUNES = { 429: MENSAJE_LIMITE };

/** Paso 1. Devuelve siempre la misma frase, exista o no la cuenta. */
export async function solicitarCodigo(correo: string): Promise<string> {
  const limpio = correo.trim();
  if (!limpio || limpio.length > 254) throw new ErrorApi('http', MENSAJE_CORREO_INVALIDO, 400);
  if (USE_MOCK) return MENSAJE_SOLICITUD;
  await solicitar<unknown>({
    base: API_BASE_URL,
    ruta: '/api/password/solicitar-codigo',
    metodo: 'POST',
    cuerpo: { correo: limpio },
    mensajes: { ...MENSAJES_COMUNES, 400: MENSAJE_CORREO_INVALIDO },
  });
  return MENSAJE_SOLICITUD;
}

export interface TokenRestablecimiento {
  token: string;
  /** Segundos de vigencia que informa el servidor. */
  expiraEn: number;
}

/** Paso 2. El servidor consume el código y devuelve el token de restablecimiento. */
export async function verificarCodigo(correo: string, codigo: string): Promise<TokenRestablecimiento> {
  const limpio = codigo.trim();
  if (!/^\d{6}$/.test(limpio)) throw new ErrorApi('http', MENSAJE_CODIGO_INVALIDO, 400);
  if (USE_MOCK) {
    if (limpio !== CODIGO_SIMULADO) throw new ErrorApi('http', MENSAJE_CODIGO_INVALIDO, 400);
    return { token: TOKEN_SIMULADO, expiraEn: VIGENCIA_SEGUNDOS };
  }
  const datos = await solicitar<{ token_restablecimiento?: unknown; expira_en?: unknown }>({
    base: API_BASE_URL,
    ruta: '/api/password/verificar-codigo',
    metodo: 'POST',
    cuerpo: { correo: correo.trim(), codigo: limpio },
    mensajes: { ...MENSAJES_COMUNES, 400: MENSAJE_CODIGO_INVALIDO },
  });
  if (typeof datos?.token_restablecimiento !== 'string' || !datos.token_restablecimiento) {
    throw new ErrorApi('respuesta', MENSAJES.respuesta);
  }
  const expiraEn = typeof datos.expira_en === 'number' && datos.expira_en > 0 ? datos.expira_en : VIGENCIA_SEGUNDOS;
  return { token: datos.token_restablecimiento, expiraEn };
}

/** Paso 3. El 400 trae la regla incumplida o «Código incorrecto o vencido.» (ver esTokenVencido). */
export async function restablecerContrasena(token: string, contrasena: string): Promise<void> {
  const regla = reglaIncumplida(contrasena);
  if (regla) throw new ErrorApi('http', regla, 400);
  if (USE_MOCK) return;
  await solicitar<unknown>({
    base: API_BASE_URL,
    ruta: '/api/password/restablecer',
    metodo: 'POST',
    cuerpo: { token_restablecimiento: token, contrasena_nueva: contrasena },
    mensajes: MENSAJES_COMUNES,
  });
}

/** true si el servidor rechazó el token del paso 3 (vencido o ya usado): hay que volver a la pantalla 1. */
export function esTokenVencido(e: unknown): boolean {
  return e instanceof ErrorApi && e.estado === 400 && e.message === MENSAJE_CODIGO_INVALIDO;
}

// ---- lógica del flujo (pura) ----

export type PasoRecuperacion = 'correo' | 'codigo' | 'nueva';

export interface EstadoRecuperacion {
  paso: PasoRecuperacion;
  correo: string;
  codigo: string;
  /** Token de restablecimiento: solo en memoria, nunca en SecureStore ni en logs. */
  token: string;
  /** Instantes en ms (Date.now()). 0 = sin valor. */
  codigoVenceEn: number;
  reenvioDisponibleEn: number;
  tokenVenceEn: number;
  mensaje: string;
}

export function estadoInicial(mensaje = ''): EstadoRecuperacion {
  return { paso: 'correo', correo: '', codigo: '', token: '', codigoVenceEn: 0, reenvioDisponibleEn: 0, tokenVenceEn: 0, mensaje };
}

/** Código enviado (o reenviado): pasa al paso 2 y reinicia la cuenta de 5:00 y la espera de 60 s. */
export function conCodigoEnviado(e: EstadoRecuperacion, correo: string, ahora: number): EstadoRecuperacion {
  return {
    ...e,
    paso: 'codigo',
    correo: correo.trim(),
    codigo: '',
    token: '',
    codigoVenceEn: ahora + VIGENCIA_SEGUNDOS * 1000,
    reenvioDisponibleEn: ahora + ESPERA_REENVIO_SEGUNDOS * 1000,
    tokenVenceEn: 0,
    mensaje: MENSAJE_SOLICITUD,
  };
}

/** Código verificado: el código se borra y se guarda el token con su vencimiento. */
export function conToken(e: EstadoRecuperacion, t: TokenRestablecimiento, ahora: number): EstadoRecuperacion {
  return { ...e, paso: 'nueva', codigo: '', token: t.token, tokenVenceEn: ahora + t.expiraEn * 1000, mensaje: '' };
}

/** El token venció o el servidor lo rechazó: vuelta a la pantalla 1, sin código ni token. */
export function tiempoTerminado(e: EstadoRecuperacion): EstadoRecuperacion {
  return { ...estadoInicial(MENSAJE_TIEMPO_TERMINADO), correo: e.correo };
}

/** «Volver» o «atrás» desde el paso 2 o 3: vuelve al paso 1 sin código ni token (nunca a un paso cuyo código ya
 * se consumió). Conserva solo el correo escrito. */
export function retrocederRecuperacion(e: EstadoRecuperacion): EstadoRecuperacion {
  return { ...estadoInicial(), correo: e.correo };
}

/** Segundos que faltan hasta `instante` (0 si ya pasó). */
export function segundosRestantes(instante: number, ahora: number): number {
  return Math.max(0, Math.ceil((instante - ahora) / 1000));
}

/** 300 -> «5:00», 59 -> «0:59». */
export function formatoCuenta(segundos: number): string {
  const s = Math.max(0, Math.floor(segundos));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** Texto de accesibilidad de la cuenta regresiva. */
export function cuentaParaLector(segundos: number): string {
  const s = Math.max(0, Math.floor(segundos));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `Tiempo restante: ${m} ${m === 1 ? 'minuto' : 'minutos'} y ${r} ${r === 1 ? 'segundo' : 'segundos'}`;
}

export function tokenVencido(e: EstadoRecuperacion, ahora: number): boolean {
  return e.paso === 'nueva' && e.tokenVenceEn > 0 && ahora >= e.tokenVenceEn;
}
