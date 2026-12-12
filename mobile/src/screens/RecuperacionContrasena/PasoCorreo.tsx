import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import { InputField } from '../../shared/InputField';
import { CustomButton } from '../../shared/CustomButton';
import { COLORS } from '../../utils/colors';
import { FONTS } from '../../utils/typography';

interface PasoCorreoProps {
  correo: string;
  setCorreo: (valor: string) => void;
  error?: string;
  cargando: boolean;
  onEnviar: () => void;
}

// Paso 1 de la recuperación: el correo de la cuenta. La respuesta es siempre la misma, exista o no la cuenta.
export const PasoCorreo: React.FC<PasoCorreoProps> = ({ correo, setCorreo, error, cargando, onEnviar }) => (
  <View style={styles.card}>
    <Text style={styles.intro}>
      Escribe el correo de tu cuenta. Si está registrado, te enviaremos un código de 6 dígitos.
    </Text>
    <InputField
      label="Correo electrónico"
      placeholder="tucorreo@ejemplo.com"
      value={correo}
      onChangeText={setCorreo}
      leftIcon="mail"
      keyboardType="email-address"
      textContentType="emailAddress"
      autoComplete="email"
      maxLength={254}
      error={error}
      testID="recuperacion-correo"
    />
    <CustomButton
      title="Enviar código"
      onPress={onEnviar}
      loading={cargando}
      iconRight="arrowRight"
      testID="recuperacion-enviar"
    />
  </View>
);

export const estilosPaso = StyleSheet.create({
  card: {
    backgroundColor: COLORS.backgroundWhite,
    borderRadius: 24,
    padding: 24,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.05,
    shadowRadius: 12,
    elevation: 3,
    borderWidth: 1,
    borderColor: COLORS.borderCard,
  },
  intro: {
    fontFamily: FONTS.regular,
    fontSize: 14,
    lineHeight: 20,
    color: COLORS.textSecondary,
    marginBottom: 16,
  },
});

const styles = estilosPaso;
