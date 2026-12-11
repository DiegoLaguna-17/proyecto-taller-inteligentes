import { API_BASE_URL, USE_MOCK } from './config.ts';
import { solicitar, ErrorApi, MENSAJES } from './http.ts';

export type RolApp = 'paciente' | 'medico' | 'admin';

/** Lo que devuelve el backend al verificar el OTP. Médico y paciente reciben además un token (ADR-0014). */
export interface SesionUsuario {
  id_usuario: number;
  /** id_paciente, id_medico o id_admin según el rol: es el que usan las demás llamadas. */
  id_rol: number;
  rol: RolApp;
  /** JWT de médico o paciente. El administrador no tiene. Nunca se registra en logs. */
  token?: string;
  /** Vencimiento del token en ms (Date.now() + expires_in). */
  expira?: number;
}

const FORMA_JWT = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;

/** true si parece un JWT (tres partes base64url). No lo verifica: eso lo hace el servidor. */
export function pareceToken(x: unknown): x is string {
  return typeof x === 'string' && x.length <= 4096 && FORMA_JWT.test(x);
}

/**
 * Sesión utilizable: ids y rol válidos, no vencida y, para médico y paciente, con token (una sesión sin token se
 * descarta y se pide iniciar sesión de nuevo). El administrador no tiene token. Función pura (sin módulos nativos).
 */
export function esSesionValida(x: unknown, ahora: number = Date.now()): x is SesionUsuario {
  const s = x as Partial<SesionUsuario> | null;
  if (
    !s ||
    typeof s.id_usuario !== 'number' ||
    typeof s.id_rol !== 'number' ||
    s.id_rol <= 0 ||
    (s.rol !== 'paciente' && s.rol !== 'medico' && s.rol !== 'admin')
  ) {
    return false;
  }
  if (s.expira !== undefined && (typeof s.expira !== 'number' || s.expira <= ahora)) return false;
  return s.rol === 'admin' || pareceToken(s.token);
}

/** "administrador" -> admin, "medico" -> medico, cualquier otro -> paciente (igual que el front web). */
export function rolDeBackend(rol: unknown): RolApp {
  if (rol === 'administrador') return 'admin';
  if (rol === 'medico') return 'medico';
  return 'paciente';
}

const MENSAJE_LOGIN_401 = 'Correo o contraseña incorrectos.';
const MENSAJE_OTP_401 = 'Código incorrecto o expirado.';
/** Médico o paciente sin token en la respuesta (p. ej. el backend no lo emite): no se crea la sesión. */
export const MENSAJE_SIN_TOKEN = 'No se pudo iniciar sesión. Intenta de nuevo más tarde.';

/** Paso 1: POST /api/login. El backend envía un OTP por correo y devuelve el id_usuario. */
export async function iniciarSesion(correo: string, contrasena: string): Promise<{ id_usuario: number }> {
  if (USE_MOCK) throw new ErrorApi('config', 'El modo simulado no usa el servidor.');
  const datos = await solicitar<{ id_usuario?: unknown }>({
    base: API_BASE_URL,
    ruta: '/api/login',
    metodo: 'POST',
    cuerpo: { correo: correo.trim(), contrasena },
    // El backend distingue "correo no encontrado" de "contraseña incorrecta": la app no lo revela.
    mensajes: { 401: MENSAJE_LOGIN_401 },
  });
  if (typeof datos?.id_usuario !== 'number') throw new ErrorApi('respuesta', MENSAJES.respuesta);
  return { id_usuario: datos.id_usuario };
}

/** Paso 2: POST /api/verify-otp con el código de 6 dígitos. */
export async function verificarOtp(idUsuario: number, codigo: string): Promise<SesionUsuario> {
  if (USE_MOCK) throw new ErrorApi('config', 'El modo simulado no usa el servidor.');
  const datos = await solicitar<{ id_usuario?: unknown; id_rol?: unknown; rol?: unknown; token?: unknown; expires_in?: unknown }>({
    base: API_BASE_URL,
    ruta: '/api/verify-otp',
    metodo: 'POST',
    cuerpo: { id_usuario: idUsuario, codigo: codigo.trim() },
    mensajes: { 401: MENSAJE_OTP_401 },
  });
  if (typeof datos?.id_usuario !== 'number' || typeof datos?.id_rol !== 'number') {
    throw new ErrorApi('respuesta', MENSAJES.respuesta);
  }
  // El backend devuelve id_rol = 0 cuando no encuentra el perfil del rol.
  if (datos.id_rol <= 0) throw new ErrorApi('http', 'No se encontró tu perfil. Contacta al administrador.', 200);
  const rol = rolDeBackend(datos.rol);
  if (rol === 'admin') return { id_usuario: datos.id_usuario, id_rol: datos.id_rol, rol };
  if (!pareceToken(datos.token)) throw new ErrorApi('http', MENSAJE_SIN_TOKEN, 200);
  const sesion: SesionUsuario = { id_usuario: datos.id_usuario, id_rol: datos.id_rol, rol, token: datos.token };
  if (typeof datos.expires_in === 'number' && datos.expires_in > 0) sesion.expira = Date.now() + datos.expires_in * 1000;
  return sesion;
}
