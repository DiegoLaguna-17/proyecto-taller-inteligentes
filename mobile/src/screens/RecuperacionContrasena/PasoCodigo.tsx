import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import { InputField } from '../../shared/InputField';
import { CustomButton } from '../../shared/CustomButton';
import { Icon } from '../../shared/Icon';
import { COLORS } from '../../utils/colors';
import { FONTS } from '../../utils/typography';
import { estilosPaso } from './PasoCorreo';
import { formatoCuenta, cuentaParaLector, MENSAJE_CODIGO_VENCIDO } from '../../services/recuperacion';

interface PasoCodigoProps {
  codigo: string;
  setCodigo: (valor: string) => void;
  /** Segundos que le quedan al código (cuenta regresiva desde 5:00). */
  segundosCodigo: number;
  /** Segundos que faltan para poder reenviar (60 s). */
  segundosReenvio: number;
  error?: string;
  cargando: boolean;
  onVerificar: () => void;
  onReenviar: () => void;
}

// Paso 2: código de 6 dígitos con cuenta regresiva; «Reenviar código» se habilita a los 60 s.
export const PasoCodigo: React.FC<PasoCodigoProps> = ({
  codigo,
  setCodigo,
  segundosCodigo,
  segundosReenvio,
  error,
  cargando,
  onVerificar,
  onReenviar,
}) => {
  const vencido = segundosCodigo <= 0;
  return (
    <View style={estilosPaso.card}>
      <Text style={estilosPaso.intro}>Ingresa el código de 6 dígitos que enviamos a tu correo.</Text>

      <View
        style={styles.cuenta}
        accessible
        accessibilityLabel={vencido ? MENSAJE_CODIGO_VENCIDO : cuentaParaLector(segundosCodigo)}
      >
        <Icon name="clock" size={18} color={vencido ? COLORS.riesgoHipoText : COLORS.textSecondary} />
        <Text style={[styles.cuentaTexto, vencido && styles.cuentaVencida]} testID="recuperacion-cuenta-regresiva">
          {vencido ? MENSAJE_CODIGO_VENCIDO : `El código vence en ${formatoCuenta(segundosCodigo)}`}
        </Text>
      </View>

      <InputField
        label="Código de verificación"
        placeholder="000000"
        value={codigo}
        onChangeText={(texto) => setCodigo(texto.replace(/\D/g, ''))}
        leftIcon="lock"
        keyboardType="number-pad"
        textContentType="oneTimeCode"
        autoComplete="one-time-code"
        maxLength={6}
        error={error}
        testID="recuperacion-codigo"
      />

      <CustomButton
        title="Verificar código"
        onPress={onVerificar}
        loading={cargando}
        disabled={vencido}
        iconRight="arrowRight"
        testID="recuperacion-verificar"
      />
      <CustomButton
        title={segundosReenvio > 0 ? `Reenviar código (${segundosReenvio} s)` : 'Reenviar código'}
        onPress={onReenviar}
        variant="outline"
        disabled={cargando || segundosReenvio > 0}
        testID="recuperacion-reenviar"
        style={styles.boton}
      />
    </View>
  );
};

const styles = StyleSheet.create({
  cuenta: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginBottom: 16,
  },
  cuentaTexto: {
    fontFamily: FONTS.medium,
    fontSize: 14,
    color: COLORS.textSecondary,
    flexShrink: 1,
  },
  cuentaVencida: {
    color: COLORS.riesgoHipoText,
  },
  boton: {
    marginTop: 8,
  },
});
