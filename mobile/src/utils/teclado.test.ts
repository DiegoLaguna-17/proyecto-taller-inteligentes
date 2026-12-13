// Cálculos del teclado (REQ-010, ADR-0016, TASK-075): espacio inferior, desplazamiento al campo y barra inferior.
import test from 'node:test';
import assert from 'node:assert/strict';
import { espacioInferior, desplazamientoAlCampo, mostrarBarraInferior, MINIMO_VISIBLE, type EntradaEspacio } from './teclado.ts';

// Teléfono de referencia: ventana de 800 de alto; teclado de 300 que empieza en y = 500
const base: EntradaEspacio = {
  tecladoVisible: true,
  tecladoAlto: 300,
  tecladoArriba: 500,
  alturaVentana: 800,
  contenedor: { arriba: 0, abajo: 800 },
};

// ---- espacioInferior ----
test('teclado cerrado o de alto 0: sin espacio', () => {
  assert.equal(espacioInferior({ ...base, tecladoVisible: false }), 0);
  assert.equal(espacioInferior({ ...base, tecladoAlto: 0 }), 0);
  assert.equal(espacioInferior({ ...base, tecladoAlto: -10 }), 0);
  assert.equal(espacioInferior({ ...base, tecladoAlto: Number.NaN }), 0);
});

test('contenedor hasta el borde inferior: el espacio es lo que tapa el teclado', () => {
  assert.equal(espacioInferior(base), 300);
});

test('barra ya reservada: el contenedor termina más arriba y el espacio se reduce en lo que ya no tapa', () => {
  // Contenedor que termina sobre una barra de 64: el teclado lo tapa 236
  assert.equal(espacioInferior({ ...base, contenedor: { arriba: 0, abajo: 736 } }), 236);
});

test('contenedor que termina por encima del teclado: sin espacio', () => {
  assert.equal(espacioInferior({ ...base, contenedor: { arriba: 100, abajo: 480 } }), 0);
  assert.equal(espacioInferior({ ...base, contenedor: { arriba: 100, abajo: 500 } }), 0);
});

test('modal o contenedor parcial: solo cuenta la parte tapada', () => {
  assert.equal(espacioInferior({ ...base, contenedor: { arriba: 200, abajo: 650 } }), 150);
});

test('teclado más alto que la ventana: siempre queda MINIMO_VISIBLE de contenido', () => {
  const r = espacioInferior({ ...base, tecladoAlto: 900, tecladoArriba: -100 });
  assert.equal(r, 800 - MINIMO_VISIBLE);
  const enModal = espacioInferior({ ...base, tecladoAlto: 900, tecladoArriba: 10, contenedor: { arriba: 300, abajo: 700 } });
  assert.equal(enModal, 400 - MINIMO_VISIBLE);
});

test('sin borde superior del teclado en el evento: se deduce de la ventana', () => {
  assert.equal(espacioInferior({ ...base, tecladoArriba: null }), 300);
  assert.equal(espacioInferior({ ...base, tecladoArriba: 0 }), 300);
});

test('medición fallida: cae a la altura del teclado (menos lo reservado), con tope', () => {
  assert.equal(espacioInferior({ ...base, contenedor: null }), 300);
  assert.equal(espacioInferior({ ...base, contenedor: null, reservaInferior: 64 }), 236);
  assert.equal(espacioInferior({ ...base, contenedor: { arriba: 10, abajo: 10 } }), 300); // franja vacía = fallida
  assert.equal(espacioInferior({ ...base, contenedor: { arriba: Number.NaN, abajo: 700 } }), 300);
  assert.equal(espacioInferior({ ...base, contenedor: null, tecladoAlto: 2000 }), 800 - MINIMO_VISIBLE);
  // Sin ventana conocida: nunca menos que el teclado (salvo el tope de seguridad)
  assert.equal(espacioInferior({ ...base, contenedor: null, alturaVentana: 0 }), 300);
});

test('el respaldo nunca deja menos espacio que la medición correcta (no tapa el campo)', () => {
  for (const abajo of [500, 600, 700, 800]) {
    const medido = espacioInferior({ ...base, contenedor: { arriba: 0, abajo } });
    const respaldo = espacioInferior({ ...base, contenedor: null });
    assert.ok(respaldo >= medido);
  }
});

test('el resultado es un entero', () => {
  assert.equal(Number.isInteger(espacioInferior({ ...base, tecladoArriba: 500.6 })), true);
});

// ---- desplazamientoAlCampo ----
const visible = { arriba: 100, abajo: 500 }; // área desplazable ya por encima del teclado

test('campo ya visible: no se mueve', () => {
  assert.equal(desplazamientoAlCampo({ campo: { arriba: 200, abajo: 250 }, visible, scrollActual: 0 }), null);
});

test('campo bajo el teclado: sube lo justo para dejarlo con margen', () => {
  // campo en 600-650: tiene que quedar con su borde inferior en 500 - 16
  assert.equal(desplazamientoAlCampo({ campo: { arriba: 600, abajo: 650 }, visible, scrollActual: 40 }), 40 + 166);
});

test('campo por encima de lo visible: baja el desplazamiento', () => {
  assert.equal(desplazamientoAlCampo({ campo: { arriba: 50, abajo: 90 }, visible, scrollActual: 300 }), 300 - 66);
  assert.equal(desplazamientoAlCampo({ campo: { arriba: 50, abajo: 90 }, visible, scrollActual: 10 }), 0); // nunca negativo
});

test('campo y botón que caben juntos: deja ver los dos', () => {
  const r = desplazamientoAlCampo({ campo: { arriba: 300, abajo: 350 }, boton: { arriba: 560, abajo: 610 }, visible, scrollActual: 0 });
  assert.equal(r, 610 - (500 - 16));
});

test('campo y botón que no caben: prioriza el campo', () => {
  const r = desplazamientoAlCampo({ campo: { arriba: 300, abajo: 350 }, boton: { arriba: 1000, abajo: 1050 }, visible, scrollActual: 0 });
  assert.equal(r, null); // el campo ya se ve; el botón se alcanza desplazando
});

test('campo más alto que lo visible: prioriza su borde superior', () => {
  const r = desplazamientoAlCampo({ campo: { arriba: 600, abajo: 1200 }, visible, scrollActual: 0 });
  assert.equal(r, 600 - (100 + 16));
});

test('datos inválidos: no se mueve', () => {
  assert.equal(desplazamientoAlCampo({ campo: { arriba: 10, abajo: 10 }, visible, scrollActual: 0 }), null);
  assert.equal(desplazamientoAlCampo({ campo: { arriba: 600, abajo: 650 }, visible: { arriba: 0, abajo: 0 }, scrollActual: 0 }), null);
  assert.equal(desplazamientoAlCampo({ campo: { arriba: 600, abajo: 650 }, visible, scrollActual: Number.NaN }), null);
});

test('margen configurable, y 0 válido', () => {
  assert.equal(desplazamientoAlCampo({ campo: { arriba: 600, abajo: 650 }, visible, scrollActual: 0, margen: 0 }), 150);
});

// ---- mostrarBarraInferior ----
test('la barra inferior se oculta con el teclado solo en Android y solo donde se muestra', () => {
  assert.equal(mostrarBarraInferior({ android: true, tecladoVisible: true, pantallaConBarra: true }), false);
  assert.equal(mostrarBarraInferior({ android: true, tecladoVisible: false, pantallaConBarra: true }), true);
  assert.equal(mostrarBarraInferior({ android: false, tecladoVisible: true, pantallaConBarra: true }), true); // iOS sin cambios
  assert.equal(mostrarBarraInferior({ android: true, tecladoVisible: false, pantallaConBarra: false }), false); // subpantallas
});
