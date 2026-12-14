// Envoltorio compartido para que el teclado no tape los campos (REQ-010, ADR-0016, TASK-075).
// Android: mide cuánto tapa el teclado a este contenedor (measureInWindow) y deja exactamente ese espacio abajo; no
// depende de adjustResize (edge-to-edge) ni de la altura de la barra inferior o de la zona segura. En modo «scroll»
// desplaza además hasta el campo enfocado (y al botón principal si cabe).
// iOS: sin cambios (el KeyboardAvoidingView behavior="padding" que tenía cada pantalla, o nada si no lo tenía).
import React, { createContext, ReactNode, RefObject, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  Dimensions,
  KeyboardAvoidingView,
  NativeScrollEvent,
  NativeSyntheticEvent,
  Platform,
  ScrollView,
  ScrollViewProps,
  StyleProp,
  StyleSheet,
  TextInput,
  View,
  ViewStyle,
} from 'react-native';
import { useAlturaTeclado } from './useAlturaTeclado';
import { desplazamientoAlCampo, espacioInferior, Franja } from '../utils/teclado';

const ANDROID = Platform.OS === 'android';

export type RefScroll = React.ComponentRef<typeof ScrollView>;
export type RefVista = React.ComponentRef<typeof View>;
/** Espera a que el espacio inferior se aplique antes de medir y desplazar. */
const ESPERA_LAYOUT_MS = 60;

/** Lo usa InputField para pedir el desplazamiento al enfocarse (los campos cambian sin que el teclado se cierre). */
export const ContextoTeclado = createContext<{ alEnfocar: () => void } | null>(null);
export const useContextoTeclado = () => useContext(ContextoTeclado);

type Medible = { measureInWindow?: (cb: (x: number, y: number, ancho: number, alto: number) => void) => void } | null | undefined;

function medir(nodo: Medible): Promise<Franja | null> {
  return new Promise((resolver) => {
    if (!nodo || typeof nodo.measureInWindow !== 'function') return resolver(null);
    try {
      nodo.measureInWindow((_x, y, _ancho, alto) =>
        resolver(Number.isFinite(y) && Number.isFinite(alto) && alto > 0 ? { arriba: y, abajo: y + alto } : null),
      );
    } catch {
      resolver(null);
    }
  });
}

interface PantallaConTecladoProps extends Omit<ScrollViewProps, 'style' | 'children'> {
  /** «scroll»: formularios y buscadores (ScrollView). «fijo»: chatbot y modales (lo de abajo sube sobre el teclado). */
  modo: 'scroll' | 'fijo';
  children: ReactNode;
  /** Estilo del contenedor exterior (el del KeyboardAvoidingView de antes, o el del ScrollView si no lo había). */
  style?: StyleProp<ViewStyle>;
  /** Estilo del ScrollView interior (modo «scroll»). */
  estiloScroll?: StyleProp<ViewStyle>;
  /** iOS: envolver en KeyboardAvoidingView «padding», como hacía la pantalla. false si no lo tenía. */
  evitarTecladoIos?: boolean;
  refScroll?: RefObject<RefScroll | null>;
  /** Botón principal: si cabe junto al campo enfocado, también se deja a la vista. */
  refBotonPrincipal?: RefObject<RefVista | null>;
  /** Android: avisa cuando el teclado se abre o se cierra y el espacio ya se aplicó. */
  onTecladoCambia?: (visible: boolean) => void;
  /** Modo «scroll»: lo que va fuera del ScrollView, arriba (p. ej. TopHeader) y abajo (p. ej. modales), como antes. */
  antes?: ReactNode;
  despues?: ReactNode;
}

export const PantallaConTeclado: React.FC<PantallaConTecladoProps> = ({
  modo,
  children,
  style,
  estiloScroll,
  evitarTecladoIos = true,
  refScroll,
  refBotonPrincipal,
  onTecladoCambia,
  antes,
  despues,
  keyboardShouldPersistTaps = 'handled',
  onScroll,
  scrollEventThrottle,
  testID,
  ...propsScroll
}) => {
  // testID: en el ScrollView en modo «scroll» y en el contenedor en modo «fijo» (donde lo tenía cada pantalla)
  const testIDScroll = modo === 'scroll' ? testID : undefined;
  const testIDContenedor = modo === 'fijo' ? testID : undefined;
  const teclado = useAlturaTeclado();
  const contenedor = useRef<RefVista>(null);
  const scrollPropio = useRef<RefScroll>(null);
  const scroll = refScroll ?? scrollPropio;
  const scrollY = useRef(0);
  const refAntes = useRef<RefVista>(null);
  const [franja, setFranja] = useState<Franja | null>(null);

  const remedir = useCallback(() => {
    if (!ANDROID) return;
    medir(contenedor.current as unknown as Medible).then(setFranja);
  }, []);

  // Se vuelve a medir al abrir o cerrar el teclado y al rotar; onLayout cubre la barra inferior que aparece o se oculta
  useEffect(() => {
    remedir();
  }, [teclado.visible, teclado.alto, teclado.arriba, remedir]);
  useEffect(() => {
    if (!ANDROID) return;
    const suscripcion = Dimensions.addEventListener('change', remedir);
    return () => suscripcion.remove();
  }, [remedir]);

  const espacio = ANDROID
    ? espacioInferior({
        tecladoVisible: teclado.visible,
        tecladoAlto: teclado.alto,
        tecladoArriba: teclado.arriba,
        alturaVentana: Dimensions.get('window').height,
        contenedor: franja,
      })
    : 0;

  const desplazar = useCallback(async () => {
    if (!ANDROID || modo !== 'scroll' || !franja) return;
    const enfocado = TextInput.State.currentlyFocusedInput?.() as Medible;
    const [campo, boton] = await Promise.all([medir(enfocado), medir(refBotonPrincipal?.current as unknown as Medible)]);
    if (!campo) return;
    // Lo visible del área desplazable: el contenedor (bajo lo que haya «antes») menos el espacio del teclado
    const cabecera = await medir(refAntes.current as unknown as Medible);
    const visible = { arriba: cabecera ? cabecera.abajo : franja.arriba, abajo: franja.abajo - espacio };
    const y = desplazamientoAlCampo({ campo, boton, visible, scrollActual: scrollY.current });
    if (y !== null) scroll.current?.scrollTo({ y, animated: true });
  }, [modo, franja, espacio, refBotonPrincipal, scroll]);

  // Con el espacio ya aplicado: desplazar al campo enfocado y avisar del cambio
  useEffect(() => {
    if (!ANDROID) return;
    const id = setTimeout(() => {
      if (teclado.visible) desplazar();
      onTecladoCambia?.(teclado.visible);
    }, ESPERA_LAYOUT_MS);
    return () => clearTimeout(id);
    // Dependencias a propósito: solo el teclado y el espacio (onTecladoCambia y desplazar cambian en cada render)
  }, [teclado.visible, espacio]);

  const contexto = useMemo(
    () => (ANDROID && modo === 'scroll' ? { alEnfocar: () => setTimeout(() => teclado.visible && desplazar(), ESPERA_LAYOUT_MS) } : null),
    [modo, teclado.visible, desplazar],
  );

  const alDesplazar = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    scrollY.current = e.nativeEvent.contentOffset.y;
    onScroll?.(e);
  };

  const contenidoScroll = (estilo: StyleProp<ViewStyle>) => (
    <ScrollView
      ref={scroll}
      style={estilo}
      keyboardShouldPersistTaps={keyboardShouldPersistTaps}
      onScroll={alDesplazar}
      scrollEventThrottle={scrollEventThrottle ?? 16}
      testID={testIDScroll}
      {...propsScroll}
    >
      {children}
    </ScrollView>
  );

  // ---- iOS: exactamente como antes ----
  if (!ANDROID) {
    if (modo === 'scroll' && !evitarTecladoIos && !antes && !despues) return contenidoScroll([style, estiloScroll]);
    if (!evitarTecladoIos) {
      return (
        <View style={style} testID={testIDContenedor}>
          {antes}
          {modo === 'scroll' ? contenidoScroll(estiloScroll) : children}
          {despues}
        </View>
      );
    }
    return (
      <KeyboardAvoidingView style={style} behavior="padding" testID={testIDContenedor}>
        {antes}
        {modo === 'scroll' ? contenidoScroll(estiloScroll) : children}
        {despues}
      </KeyboardAvoidingView>
    );
  }

  // ---- Android: el espacio inferior es lo que el teclado tapa de este contenedor ----
  const relleno = (StyleSheet.flatten(style)?.paddingBottom as number | undefined) ?? 0;
  return (
    <ContextoTeclado.Provider value={contexto}>
      <View
        ref={contenedor}
        style={[estilos.lleno, style, { paddingBottom: (typeof relleno === 'number' ? relleno : 0) + espacio }]}
        onLayout={remedir}
        collapsable={false}
        testID={testIDContenedor}
      >
        {antes ? (
          <View ref={refAntes} collapsable={false}>
            {antes}
          </View>
        ) : null}
        {modo === 'scroll' ? contenidoScroll([estilos.lleno, estiloScroll]) : children}
        {despues}
      </View>
    </ContextoTeclado.Provider>
  );
};

const estilos = StyleSheet.create({
  lleno: { flex: 1 },
});
