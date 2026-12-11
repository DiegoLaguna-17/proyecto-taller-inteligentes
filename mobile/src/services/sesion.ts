// Sesión en almacenamiento seguro: ids, rol y, para médico y paciente, el token y su vencimiento (ADR-0014).
// El correo y la contraseña nunca se guardan. El token nunca se registra en logs.
import * as SecureStore from 'expo-secure-store';
import { API_BASE_URL, NLP_API_BASE_URL } from './config.ts';
import { fijarTokenSesion } from './http.ts';
import { esSesionValida, type SesionUsuario } from './auth.ts';

export { esSesionValida };

const CLAVE = 'glucotracker_sesion';
// El token va al backend de negocio y al servicio NLP (TASK-014d), y a ningún otro origen
const BASES_DEL_TOKEN = [API_BASE_URL, NLP_API_BASE_URL];

export async function guardarSesion(sesion: SesionUsuario): Promise<void> {
  // Primero en memoria: las peticiones que siguen al login ya llevan el token
  fijarTokenSesion(sesion.token, BASES_DEL_TOKEN);
  try {
    await SecureStore.setItemAsync(CLAVE, JSON.stringify(sesion));
  } catch {
    // Sin almacenamiento seguro (p. ej. web): la sesión vive solo en memoria.
  }
}

export async function leerSesion(): Promise<SesionUsuario | null> {
  try {
    const crudo = await SecureStore.getItemAsync(CLAVE);
    if (!crudo) return null;
    const dato: unknown = JSON.parse(crudo);
    // Sin token (médico o paciente) o vencida: se pide iniciar sesión de nuevo
    if (!esSesionValida(dato)) {
      fijarTokenSesion(null, '');
      return null;
    }
    fijarTokenSesion(dato.token, BASES_DEL_TOKEN);
    return dato;
  } catch {
    return null;
  }
}

export async function borrarSesion(): Promise<void> {
  fijarTokenSesion(null, '');
  try {
    await SecureStore.deleteItemAsync(CLAVE);
  } catch {
    // nada que borrar
  }
}
