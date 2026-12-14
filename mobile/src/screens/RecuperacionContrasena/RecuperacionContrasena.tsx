import React, { useEffect, useRef, useState } from 'react';
import { View, Text, StyleSheet, ScrollView } from 'react-native';
import { PantallaConTeclado } from '../../shared/PantallaConTeclado';
import { CustomButton } from '../../shared/CustomButton';
import { Icon } from '../../shared/Icon';
import { COLORS } from '../../utils/colors';
import { FONTS } from '../../utils/typography';
import { FUENTE } from '../../utils/medidas';
import { tomarTurno, liberarTurno } from '../../utils/turno';
import { mensajeDeError } from '../../services/http';
import {
  EstadoRecuperacion,
  estadoInicial,
  conCodigoEnviado,
  conToken,
  tiempoTerminado,
  retrocederRecuperacion,
  tokenVencido,
  segundosRestantes,
  reglaIncumplida,
  esTokenVencido,
  solicitarCodigo,
  verificarCodigo,
  restablecerContrasena,
  MENSAJE_ACTUALIZADA,
  MENSAJE_NO_COINCIDEN,
} from '../../services/recuperacion';
import { PasoCorreo } from './PasoCorreo';
import type { RegistroAtras } from '../../utils/navegacionAtras';
import { PasoCodigo } from './PasoCodigo';
import { PasoNuevaContrasena } from './PasoNuevaContrasena';

interface RecuperacionContrasenaProps {
  /** Vuelve al login; con aviso cuando la contraseña se actualizó. No inicia sesión. */
  onVolverAlLogin: (aviso?: string) => void;
  /** Informa a App.tsx el paso y el «Volver», para el botón atrás de Android (ADR-0016). */
  onRegistrarAtras?: (registro: RegistroAtras | null) => void;
}

const NUMERO_DE_PASO = { correo: 1, codigo: 2, nueva: 3 } as const;

// Recuperación de contraseña (REQ-009, ADR-0015). El correo, el código y el token viven SOLO en este estado:
// nada va a SecureStore, a parámetros de navegación ni a logs, y todo se descarta al salir del flujo.
export const RecuperacionContrasena: React.FC<RecuperacionContrasenaProps> = ({ onVolverAlLogin, onRegistrarAtras }) => {
  const [estado, setEstado] = useState<EstadoRecuperacion>(() => estadoInicial());
  const [error, setError] = useState('');
  const [cargando, setCargando] = useState(false);
  const [ahora, setAhora] = useState(() => Date.now());
  const turno = useRef(false); // guarda síncrona contra el doble toque
  const montado = useRef(true);

  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
    };
  }, []);

  // Reloj de la cuenta regresiva (solo en los pasos 2 y 3)
  useEffect(() => {
    if (estado.paso === 'correo') return;
    const id = setInterval(() => setAhora(Date.now()), 1000);
    return () => clearInterval(id);
  }, [estado.paso]);

  // El token venció en el paso 3: vuelta a la pantalla 1
  useEffect(() => {
    if (tokenVencido(estado, ahora)) {
      setError('');
      setEstado(tiempoTerminado);
    }
  }, [ahora, estado]);

  const salir = (aviso?: string) => {
    setEstado(estadoInicial());
    setError('');
    onVolverAlLogin(aviso);
  };

  const ejecutar = async (accion: () => Promise<void>, alFallar?: (e: unknown) => boolean) => {
    if (!tomarTurno(turno)) return;
    setCargando(true);
    setError('');
    try {
      await accion();
    } catch (e) {
      if (!montado.current) return;
      if (!alFallar?.(e)) setError(mensajeDeError(e));
    } finally {
      if (montado.current) setCargando(false);
      liberarTurno(turno);
    }
  };

  const enviarCorreo = () =>
    ejecutar(async () => {
      await solicitarCodigo(estado.correo);
      const t = Date.now();
      setAhora(t);
      setEstado((e) => conCodigoEnviado(e, e.correo, t));
    });

  const reenviar = () =>
    ejecutar(async () => {
      await solicitarCodigo(estado.correo);
      const t = Date.now();
      setAhora(t);
      setEstado((e) => conCodigoEnviado(e, e.correo, t));
    });

  const verificar = () =>
    ejecutar(async () => {
      const token = await verificarCodigo(estado.correo, estado.codigo);
      setEstado((e) => conToken(e, token, Date.now()));
    });

  const guardar = (contrasena: string, repetida: string) => {
    setError('');
    if (contrasena !== repetida) return setError(MENSAJE_NO_COINCIDEN);
    const regla = reglaIncumplida(contrasena);
    if (regla) return setError(regla);
    if (tokenVencido(estado, Date.now())) return setEstado(tiempoTerminado);
    ejecutar(
      async () => {
        await restablecerContrasena(estado.token, contrasena);
        if (montado.current) salir(MENSAJE_ACTUALIZADA);
      },
      (e) => {
        if (!esTokenVencido(e)) return false;
        setEstado(tiempoTerminado);
        return true;
      },
    );
  };

  const volver = () => {
    setError('');
    if (estado.paso === 'correo') return salir();
    // Desde el código o la contraseña nueva se vuelve a la pantalla 1, sin código ni token
    setEstado(retrocederRecuperacion);
  };

  const paso = estado.paso;

  // Botón atrás de Android (ADR-0016): el mismo «Volver» (pasos 2 y 3 → paso 1 sin código ni token); nada mientras carga
  useEffect(() => {
    onRegistrarAtras?.({ paso, volver: cargando ? () => {} : volver });
  }, [paso, cargando]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => onRegistrarAtras?.(null), []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <PantallaConTeclado
      modo="scroll"
      style={styles.contenedor}
      contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}
    >
        <View style={styles.cabecera}>
          <View style={styles.insignia}>
            <Icon name="lock" size={32} color={COLORS.primary} />
          </View>
          <Text style={styles.titulo} accessibilityRole="header">Recuperar contraseña</Text>
          <Text style={styles.subtitulo}>Paso {NUMERO_DE_PASO[paso]} de 3</Text>
        </View>

        {estado.mensaje ? (
          <View style={styles.mensaje} accessibilityRole="alert" accessibilityLiveRegion="polite">
            <Text style={styles.mensajeTexto} testID="recuperacion-mensaje">{estado.mensaje}</Text>
          </View>
        ) : null}

        {paso === 'correo' && (
          <PasoCorreo
            correo={estado.correo}
            setCorreo={(correo) => setEstado((e) => ({ ...e, correo }))}
            error={error}
            cargando={cargando}
            onEnviar={enviarCorreo}
          />
        )}
        {paso === 'codigo' && (
          <PasoCodigo
            codigo={estado.codigo}
            setCodigo={(codigo) => setEstado((e) => ({ ...e, codigo }))}
            segundosCodigo={segundosRestantes(estado.codigoVenceEn, ahora)}
            segundosReenvio={segundosRestantes(estado.reenvioDisponibleEn, ahora)}
            error={error}
            cargando={cargando}
            onVerificar={verificar}
            onReenviar={reenviar}
          />
        )}
        {paso === 'nueva' && <PasoNuevaContrasena error={error} cargando={cargando} onGuardar={guardar} />}

        <CustomButton
          title={paso === 'correo' ? 'Volver al inicio de sesión' : 'Volver'}
          onPress={volver}
          variant="ghost"
          disabled={cargando}
          iconLeft="arrowLeft"
          testID="recuperacion-volver"
          style={styles.volver}
        />
      </PantallaConTeclado>
  );
};

const styles = StyleSheet.create({
  contenedor: {
    flex: 1,
    backgroundColor: COLORS.background,
  },
  scroll: {
    flexGrow: 1,
    justifyContent: 'center',
    paddingHorizontal: 24,
    paddingVertical: 36,
  },
  cabecera: {
    alignItems: 'center',
    marginBottom: 24,
  },
  insignia: {
    width: 64,
    height: 64,
    borderRadius: 18,
    backgroundColor: COLORS.surfaceLight,
    justifyContent: 'center',
    alignItems: 'center',
    marginBottom: 12,
    borderWidth: 1,
    borderColor: COLORS.primaryBorder,
  },
  titulo: {
    fontFamily: FONTS.bold,
    fontSize: FUENTE.tituloGrande,
    color: COLORS.textPrimary,
    textAlign: 'center',
  },
  subtitulo: {
    fontFamily: FONTS.regular,
    fontSize: 14,
    color: COLORS.textSecondary,
    marginTop: 4,
  },
  mensaje: {
    backgroundColor: COLORS.surfaceLight,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: COLORS.primaryBorder,
    padding: 12,
    marginBottom: 16,
  },
  mensajeTexto: {
    fontFamily: FONTS.medium,
    fontSize: 13,
    lineHeight: 18,
    color: COLORS.textPrimary,
    textAlign: 'center',
  },
  volver: {
    marginTop: 12,
  },
});
