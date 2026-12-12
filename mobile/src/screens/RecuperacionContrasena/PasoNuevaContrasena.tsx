import React, { useState } from 'react';
import { View, Text, StyleSheet, TouchableOpacity } from 'react-native';
import { InputField } from '../../shared/InputField';
import { CustomButton } from '../../shared/CustomButton';
import { Icon } from '../../shared/Icon';
import { COLORS } from '../../utils/colors';
import { FONTS } from '../../utils/typography';
import { estilosPaso } from './PasoCorreo';
import { REGLAS_VISIBLES } from '../../services/recuperacion';

interface PasoNuevaContrasenaProps {
  error?: string;
  cargando: boolean;
  /** La comparación de las dos contraseñas es solo del cliente; el servidor recibe una. */
  onGuardar: (contrasena: string, repetida: string) => void;
}

// Paso 3: contraseña nueva y repetirla, con mostrar/ocultar y las reglas visibles.
// Las contraseñas viven solo en el estado de este componente y desaparecen al salir.
export const PasoNuevaContrasena: React.FC<PasoNuevaContrasenaProps> = ({ error, cargando, onGuardar }) => {
  const [contrasena, setContrasena] = useState('');
  const [repetida, setRepetida] = useState('');
  const [visible, setVisible] = useState(false);

  return (
    <View style={estilosPaso.card}>
      <Text style={estilosPaso.intro}>Crea tu contraseña nueva.</Text>

      <InputField
        label="Contraseña nueva"
        placeholder="Al menos 12 caracteres"
        value={contrasena}
        onChangeText={setContrasena}
        leftIcon="lock"
        secureTextEntry={!visible}
        textContentType="newPassword"
        autoComplete="new-password"
        error={error}
        testID="recuperacion-contrasena"
      />
      <InputField
        label="Repite la contraseña"
        placeholder="Repite la contraseña nueva"
        value={repetida}
        onChangeText={setRepetida}
        leftIcon="lock"
        secureTextEntry={!visible}
        textContentType="newPassword"
        autoComplete="new-password"
        testID="recuperacion-repetir"
      />

      <TouchableOpacity
        style={styles.mostrar}
        onPress={() => setVisible((v) => !v)}
        activeOpacity={0.7}
        accessibilityRole="button"
        accessibilityLabel={visible ? 'Ocultar contraseñas' : 'Mostrar contraseñas'}
        testID="recuperacion-mostrar"
      >
        <Icon name={visible ? 'eyeOff' : 'eye'} size={18} color={COLORS.primary} />
        <Text style={styles.mostrarTexto}>{visible ? 'Ocultar contraseñas' : 'Mostrar contraseñas'}</Text>
      </TouchableOpacity>

      <View style={styles.reglas} accessibilityRole="summary">
        {REGLAS_VISIBLES.map((regla) => {
          const cumple = regla.cumple(contrasena);
          return (
            <View
              key={regla.id}
              style={styles.regla}
              accessible
              accessibilityLabel={`${cumple ? 'Cumple' : 'Falta'}: ${regla.texto}`}
            >
              <Icon name="check" size={16} color={cumple ? COLORS.normal : COLORS.textMuted} />
              <Text style={[styles.reglaTexto, cumple && styles.reglaCumplida]}>{regla.texto}</Text>
            </View>
          );
        })}
      </View>

      <CustomButton
        title="Guardar contraseña"
        onPress={() => onGuardar(contrasena, repetida)}
        loading={cargando}
        testID="recuperacion-guardar"
      />
    </View>
  );
};

const styles = StyleSheet.create({
  mostrar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    alignSelf: 'flex-start',
    paddingVertical: 6,
    marginBottom: 12,
  },
  mostrarTexto: {
    fontFamily: FONTS.semiBold,
    fontSize: 14,
    color: COLORS.primary,
  },
  reglas: {
    gap: 6,
    marginBottom: 16,
  },
  regla: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  reglaTexto: {
    fontFamily: FONTS.regular,
    fontSize: 13,
    color: COLORS.textSecondary,
  },
  reglaCumplida: {
    color: COLORS.normalText,
    fontFamily: FONTS.medium,
  },
});
