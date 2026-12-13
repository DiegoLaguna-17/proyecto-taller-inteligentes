// Estado del teclado en pantalla (REQ-010, ADR-0016, TASK-075). Android: keyboardDidShow/keyboardDidHide (no hay
// eventos «Will»); iOS: keyboardWillShow/keyboardWillHide. Los listeners se quitan al desmontar.
import { useEffect, useState } from 'react';
import { Keyboard, KeyboardEvent, Platform } from 'react-native';

export interface EstadoTeclado {
  visible: boolean;
  /** Alto que informa el evento (0 con el teclado cerrado). */
  alto: number;
  /** Borde superior del teclado (endCoordinates.screenY), o null si no se conoce. */
  arriba: number | null;
}

const CERRADO: EstadoTeclado = { visible: false, alto: 0, arriba: null };

function desdeMetricas(m: { height?: number; screenY?: number } | undefined | null): EstadoTeclado {
  const alto = typeof m?.height === 'number' ? m.height : 0;
  return alto > 0 ? { visible: true, alto, arriba: typeof m?.screenY === 'number' ? m.screenY : null } : CERRADO;
}

function estadoInicial(): EstadoTeclado {
  try {
    return Keyboard.isVisible() ? desdeMetricas(Keyboard.metrics()) : CERRADO;
  } catch {
    return CERRADO;
  }
}

export function useAlturaTeclado(): EstadoTeclado {
  const [estado, setEstado] = useState<EstadoTeclado>(estadoInicial);

  useEffect(() => {
    const ios = Platform.OS === 'ios';
    const alMostrar = Keyboard.addListener(ios ? 'keyboardWillShow' : 'keyboardDidShow', (e: KeyboardEvent) =>
      setEstado(desdeMetricas(e?.endCoordinates)),
    );
    const alOcultar = Keyboard.addListener(ios ? 'keyboardWillHide' : 'keyboardDidHide', () => setEstado(CERRADO));
    return () => {
      alMostrar.remove();
      alOcultar.remove();
    };
  }, []);

  return estado;
}
