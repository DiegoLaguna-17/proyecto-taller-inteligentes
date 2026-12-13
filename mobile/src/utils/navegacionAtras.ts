// Botón o gesto «atrás» de Android (REQ-010, ADR-0016, TASK-076): función pura que recibe el estado de navegación y
// devuelve la acción. App.tsx la ejecuta desde un único listener de BackHandler. Sin React Native: node --test.
//
// Prioridad: (1) un <Modal> abierto lo cierra su propio onRequestClose (React Native le entrega el «atrás» antes que
// al BackHandler, así que no llega aquí); (2) subpantalla; (3) pasos de autenticación; (4) pestaña secundaria;
// (5) raíz con doble pulsación. Mientras se restaura la sesión, se ignora. App.tsx devuelve siempre true: la
// acción «salir» la ejecuta la propia app con BackHandler.exitApp().

export type RolNav = 'paciente' | 'medico' | 'admin';
export type Subpantalla =
  | 'editarPerfil'
  | 'registrarToma'
  | 'editarMedico'
  | 'registrandoPaciente'
  | 'detallePaciente'
  | 'detalleSolicitud';
export type PantallaAuth = 'login' | 'registro' | 'recuperar';
/** Paso que informan InicioSesion (credenciales | otp) y RecuperacionContrasena (correo | codigo | nueva). */
export type PasoInterno = 'credenciales' | 'otp' | 'correo' | 'codigo' | 'nueva';

/** Lo que InicioSesion y RecuperacionContrasena informan a App.tsx: su paso y su «Volver» (el de su botón). */
export interface RegistroAtras {
  paso: PasoInterno;
  volver: () => void;
}

export const VENTANA_SALIDA_MS = 2000;
export const MENSAJE_SALIR = 'Presiona otra vez para salir';

export const PESTANA_INICIO: Record<RolNav, string> = { paciente: 'Inicio', medico: 'Pacientes', admin: 'Solicitudes' };

export interface EstadoNavegacion {
  /** Restaurando la sesión (o cargando las fuentes): pantalla de carga. */
  restaurando: boolean;
  rol: RolNav | null;
  pantallaAuth: PantallaAuth;
  pasoInterno: PasoInterno | null;
  /** Subpantalla visible (la de encima), o null. */
  subpantalla: Subpantalla | null;
  pestanaActiva: string;
  /** Instante (ms) del último «atrás» en la raíz que mostró el aviso, o null. */
  ultimoAtrasRaiz: number | null;
}

export type AccionAtras =
  | { tipo: 'ignorar' }
  | { tipo: 'cerrarSubpantalla'; subpantalla: Subpantalla }
  | { tipo: 'pasoAnterior' } // lo resuelve la pantalla de autenticación (su mismo botón «Volver»)
  | { tipo: 'irALogin' }
  | { tipo: 'irAPestana'; pestana: string }
  | { tipo: 'avisarSalida' }
  | { tipo: 'salir' };

/** Banderas de App.tsx: la subpantalla visible es la que muestra renderScreen, con su misma prioridad. */
export interface BanderasSubpantalla {
  rol: RolNav | null;
  editarPerfil: boolean;
  hayPerfilPaciente: boolean;
  registrarToma: boolean;
  editarMedico: boolean;
  hayPerfilMedico: boolean;
  registrandoPaciente: boolean;
  detallePaciente: boolean;
  detalleSolicitud: boolean;
}

export function subpantallaVisible(b: BanderasSubpantalla): Subpantalla | null {
  if (b.rol === 'paciente') {
    if (b.editarPerfil && b.hayPerfilPaciente) return 'editarPerfil';
    if (b.registrarToma) return 'registrarToma';
  } else if (b.rol === 'medico') {
    if (b.editarMedico && b.hayPerfilMedico) return 'editarMedico';
    if (b.registrandoPaciente) return 'registrandoPaciente'; // encima del detalle: vuelve a él
    if (b.detallePaciente) return 'detallePaciente';
  } else if (b.rol === 'admin') {
    if (b.detalleSolicitud) return 'detalleSolicitud';
  }
  return null;
}

function raiz(ultimo: number | null, ahora: number): AccionAtras {
  if (ultimo !== null && Number.isFinite(ultimo) && Number.isFinite(ahora)) {
    const transcurrido = ahora - ultimo;
    if (transcurrido >= 0 && transcurrido < VENTANA_SALIDA_MS) return { tipo: 'salir' };
  }
  return { tipo: 'avisarSalida' };
}

export function decidirAtras(e: EstadoNavegacion, ahora: number): AccionAtras {
  if (e.restaurando) return { tipo: 'ignorar' };

  // Sin sesión: autenticación
  if (e.rol === null) {
    if (e.pantallaAuth === 'registro') return { tipo: 'irALogin' };
    if (e.pantallaAuth === 'recuperar') {
      // Pasos 2 y 3 → paso 1 (la pantalla borra el código y el token); paso 1 → login
      return e.pasoInterno === 'codigo' || e.pasoInterno === 'nueva' ? { tipo: 'pasoAnterior' } : { tipo: 'irALogin' };
    }
    if (e.pasoInterno === 'otp') return { tipo: 'pasoAnterior' };
    return raiz(e.ultimoAtrasRaiz, ahora);
  }

  // Con sesión
  if (e.subpantalla) return { tipo: 'cerrarSubpantalla', subpantalla: e.subpantalla };
  const inicio = PESTANA_INICIO[e.rol];
  if (e.pestanaActiva !== inicio) return { tipo: 'irAPestana', pestana: inicio };
  return raiz(e.ultimoAtrasRaiz, ahora);
}
