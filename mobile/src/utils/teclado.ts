// Cálculos del teclado en pantalla (REQ-010, ADR-0016, TASK-075). Funciones puras, sin React Native: se prueban con
// node --test. Todas las coordenadas son verticales, en puntos (dp), en el sistema de la ventana: 0 arriba.

/** Contenido que siempre queda a la vista aunque el teclado sea más alto que la ventana. */
export const MINIMO_VISIBLE = 120;
/** Aire entre el campo enfocado (o el botón) y el borde visible al desplazar. */
export const MARGEN_CAMPO = 16;

export interface Franja {
  arriba: number;
  abajo: number;
}

const finito = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n);
const franjaValida = (f: Franja | null | undefined): f is Franja => !!f && finito(f.arriba) && finito(f.abajo) && f.abajo > f.arriba;
const acotar = (n: number, min: number, max: number) => Math.min(Math.max(n, min), max);

export interface EntradaEspacio {
  tecladoVisible: boolean;
  /** Alto del teclado que informa el evento. */
  tecladoAlto: number;
  /** Borde superior del teclado (endCoordinates.screenY); null o 0 si el evento no lo trae. */
  tecladoArriba: number | null;
  alturaVentana: number;
  /** Franja del contenedor en la ventana (measureInWindow); null si la medición falló. */
  contenedor: Franja | null;
  /** Solo para el respaldo sin medición: lo que ya queda reservado bajo el contenedor (p. ej. una barra visible). */
  reservaInferior?: number;
}

/**
 * Espacio que hay que dejar abajo para que el teclado no tape el contenido del contenedor: lo que el teclado se
 * solapa con él. Nunca negativo y con un tope que deja siempre MINIMO_VISIBLE de contenido. Si la medición falla,
 * cae a la altura del teclado (menos lo ya reservado): mejor sobrar que dejar el campo tapado.
 */
export function espacioInferior(e: EntradaEspacio): number {
  if (!e.tecladoVisible || !finito(e.tecladoAlto) || e.tecladoAlto <= 0) return 0;
  const ventana = finito(e.alturaVentana) && e.alturaVentana > 0 ? e.alturaVentana : 0;
  const arribaTeclado = finito(e.tecladoArriba) && e.tecladoArriba > 0 ? e.tecladoArriba : ventana - e.tecladoAlto;
  let solape: number;
  let altoDisponible: number;
  if (franjaValida(e.contenedor) && ventana > 0) {
    solape = e.contenedor.abajo - arribaTeclado;
    altoDisponible = e.contenedor.abajo - e.contenedor.arriba;
  } else {
    const reserva = finito(e.reservaInferior) && e.reservaInferior > 0 ? e.reservaInferior : 0;
    solape = e.tecladoAlto - reserva;
    altoDisponible = ventana > 0 ? ventana : e.tecladoAlto + MINIMO_VISIBLE;
  }
  const tope = Math.max(0, altoDisponible - MINIMO_VISIBLE);
  return Math.round(acotar(solape, 0, tope));
}

export interface EntradaDesplazamiento {
  campo: Franja;
  /** Botón principal; si cabe junto con el campo, también se deja a la vista. */
  boton?: Franja | null;
  /** Franja visible del área desplazable (ya por encima del teclado). */
  visible: Franja;
  scrollActual: number;
  margen?: number;
}

/**
 * Nuevo desplazamiento para ver el campo enfocado (y el botón principal si cabe con él), o null si ya se ven.
 * Si el campo es más alto que lo visible, se prioriza su borde superior.
 */
export function desplazamientoAlCampo(e: EntradaDesplazamiento): number | null {
  if (!franjaValida(e.campo) || !franjaValida(e.visible) || !finito(e.scrollActual)) return null;
  const margen = finito(e.margen) && e.margen >= 0 ? e.margen : MARGEN_CAMPO;
  const minimo = e.visible.arriba + margen;
  const maximo = e.visible.abajo - margen;
  const conBoton = franjaValida(e.boton) && e.boton.abajo - e.campo.arriba <= maximo - minimo;
  const abajoObjetivo = conBoton ? Math.max(e.campo.abajo, (e.boton as Franja).abajo) : e.campo.abajo;

  let delta = 0;
  if (abajoObjetivo > maximo) delta = abajoObjetivo - maximo;
  if (e.campo.arriba - delta < minimo) delta = e.campo.arriba - minimo; // nunca esconder el borde superior del campo
  if (Math.abs(delta) < 1) return null;
  return Math.max(0, Math.round(e.scrollActual + delta));
}

/** La barra inferior se oculta con el teclado abierto solo en Android y solo en las pantallas que la muestran. */
export function mostrarBarraInferior(e: { android: boolean; tecladoVisible: boolean; pantallaConBarra: boolean }): boolean {
  return e.pantallaConBarra && !(e.android && e.tecladoVisible);
}
