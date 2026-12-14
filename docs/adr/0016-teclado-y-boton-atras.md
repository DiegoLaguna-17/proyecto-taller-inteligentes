# 16. Teclado que no tapa los campos y botón «atrás» de Android

* **Estado:** Aceptado (decisiones del usuario en la Fase 0: iOS exactamente igual, «atrás» ignorado mientras se restaura la sesión, y las pantallas con pasos internos los informan a `App.tsx`)
* **Fecha de decisión:** 2026-12-12
* **Autores:** Equipo GlucoTracker

## Contexto y Problema
Dos problemas de UI/UX de la app móvil (`mobile/`, Expo SDK 58, React Native 0.88), sin cambios de backend, ML, NLP, JWT ni contratos (REQ-010):

1. **El teclado tapa los campos.** En una tablet Samsung, el teclado tapa el campo «Escribe tu consulta aquí…» del chatbot y la barra inferior; en teléfono es peor.
2. **El botón o gesto «atrás» de Android cierra la app** en lugar de retroceder, porque no hay ningún `BackHandler`: `App.tsx` navega con estados y cada subpantalla recibe un `onBack` que apaga el suyo.

**Verificado en el código (Fase 0, 2026-12-12):**
* Flujo administrado de Expo (no hay carpetas `android/` ni `ios/`); `app.json` no define `softwareKeyboardLayoutMode` (el valor por defecto de Expo es `resize`, es decir `adjustResize`), y en SDK 58 el modo *edge-to-edge* de Android va siempre activo, de modo que la ventana **no** se encoge con el teclado: cada pantalla debe dejar sitio por sí misma. Esto se verificó en la configuración; el comportamiento en un dispositivo real no se puede verificar aquí.
* `predictiveBackGestureEnabled: false` en `app.json` (se mantiene).
* Seis pantallas usan `KeyboardAvoidingView`: cinco con `behavior` `undefined` en Android (no hace nada) y el chatbot con `'height'`, cuyo cálculo no descuenta la `BottomNavBar` ni la zona segura que quedan debajo. No hay ninguna solución compartida.
* No hay ningún `BackHandler`. Un `<Modal>` visible recibe él el «atrás» de Android (llama a su `onRequestClose`) y el `BackHandler` de la app no se entera; **solo 3 de los 7 `<Modal>` definen `onRequestClose`**, así que en los otros 4 el «atrás» no hace nada mientras están abiertos (resuelto en TASK-076: los 7 lo tienen).
* Hay pasos internos que `App.tsx` no ve: el paso del código en `InicioSesion` (credenciales → OTP) y los tres pasos de `RecuperacionContrasena`.
* Ninguna flecha atrás pide confirmación hoy (tampoco en los formularios de edición ni de registro de toma).

### Inventario de campos de texto y del teclado

| Pantalla o modal | Campos | Qué usa hoy | Posición del campo | ¿Lo tapa el teclado? Por qué |
|---|---|---|---|---|
| `InicioSesion` (login y paso del código) | correo, contraseña / código de 6 dígitos (`LoginForm`, `OtpForm`) | `KeyboardAvoidingView` (Android: `undefined`) + `ScrollView` centrado, `keyboardShouldPersistTaps="handled"` | dentro de un scroll centrado | **Sí, probable:** en Android el `KeyboardAvoidingView` no actúa y la ventana no se encoge; el botón «Iniciar sesión» (y en teléfono la contraseña) queda bajo el teclado |
| `SolicitudRegistro` (paciente: 12 campos; médico: 7 + matrícula) | formulario largo | ídem | formulario largo dentro de scroll | **Sí:** los últimos campos y «Enviar solicitud» quedan bajo el teclado y el scroll no tiene espacio inferior para subirlos |
| `RecuperacionContrasena` pasos 1, 2 y 3 | correo / código / contraseña nueva y repetirla | ídem | dentro de un scroll centrado | **Sí, probable:** como el login; en el paso 3 el botón «Guardar contraseña» queda tapado |
| `ChatBot` (pestaña) | consulta (`ChatInputBar`, fija abajo) | `KeyboardAvoidingView` `behavior='height'` en Android + `ScrollView` de mensajes; `TopHeader` dentro y `BottomNavBar` fuera (en `App.tsx`) | **abajo fijo**, sobre la barra inferior | **Sí (captura del usuario):** el cálculo de `'height'` no descuenta la barra inferior ni la zona segura que hay bajo el `KeyboardAvoidingView`, y con *edge-to-edge* puede sumar la barra de navegación del sistema |
| `EditarPaciente` (subpantalla) | 10 campos | `KeyboardAvoidingView` (Android: `undefined`) + `ScrollView` | formulario en scroll + «Guardar» al final | **Sí:** los campos inferiores y «Guardar» |
| `EditarMedico` (subpantalla) | 4 campos (+ foto) | ídem | ídem | **Sí:** el último campo y «Guardar» en teléfono |
| `RegistroToma` (subpantalla) | valor de glucosa (`ValorGlucosaCard`, numérico) | `ScrollView` sin `KeyboardAvoidingView` | campo en el centro, «Guardar toma» abajo | **Parcial:** el campo suele verse; el botón queda tapado en teléfono |
| `RegistroTomaMedico` (subpantalla) | valor de glucosa + observaciones | `ScrollView` (`handled`), sin `KeyboardAvoidingView` | observaciones y «Guardar» abajo | **Sí:** observaciones y el botón |
| `ResponderAlertaModal` (modal) | respuesta (multilínea) | `<Modal>` + `KeyboardAvoidingView` (Android: `undefined`) + `ScrollView` (`handled`) | cuadro centrado dentro del modal | **Sí, en teléfono:** el cuadro no sube; «Enviar respuesta» queda tapado |
| `PacientesMedico` (buscador, pestaña) | búsqueda (`PacientesFiltros`) | un `ScrollView` con el buscador arriba y la lista (`map`) debajo | buscador arriba, resultados en el mismo scroll | **El campo no; los resultados sí:** los de abajo quedan bajo el teclado y el scroll no llega a ellos; la barra inferior queda debajo del teclado |
| `UsuariosAdmin` (buscador, pestaña) | búsqueda (`FiltroUsuarios`) | ídem | ídem | **Ídem** |
| Sin campos de texto | — | `SolicitudesAdmin`, `AuditoriaAdmin`, `ReportesMedico` (y `ModalSeleccionPaciente`, sin búsqueda), `DetallePaciente`, `HistorialPaciente`, `InicioPaciente`, `PerfilUsuario`, `DetalleSolicitudAdmin` | — | Fuera del alcance del teclado |

### Inventario de `<Modal>`

| Modal | Dónde | `onRequestClose` hoy | Qué hará el «atrás» (Fase 2) |
|---|---|---|---|
| `ResponderAlertaModal` | `AlertasMedico` | **Sí** | Fuera de la confirmación, «Cerrar» (como antes); en su paso de confirmación, como «Revisar» (nada mientras envía) |
| `ModalSeleccionPaciente` | `ReportesMedico` | **Sí** | Sin cambios |
| `ModalEditarUsuario` | `UsuariosAdmin` | **Sí** | Fuera de la confirmación, «Cerrar» (como antes); en su paso de confirmación, como «Cancelar» (nada mientras activa) |
| `ModalMensaje` (compartido: confirmar y resultado en `EditarPaciente`, `EditarMedico`, `RegistroTomaMedico`, `DetalleSolicitudAdmin`) | `shared/` | **No** | `onCancel` si existe (diálogos de confirmación); si no, `onConfirm` (diálogos de resultado con un solo «Aceptar», que ya es cerrar); nada mientras `loading` |
| `ConfirmarTomaModal` | `RegistroToma` | **No** | `onCancel`; nada mientras `loading` (guardando) |
| `ResultadoClasificacionModal` | `RegistroToma` | **No** | `onGoHome` (su único botón) |
| `SuccessModal` | `SolicitudRegistro` | **No** | `onClose` (su único botón) |

## Alternativas Consideradas
**Teclado**
1. **`softwareKeyboardLayoutMode: "pan"` en `app.json`:** sin código, pero desplaza toda la ventana (también el encabezado) y no garantiza que se vea el botón principal; además es un cambio nativo (nuevo APK).
2. **Ajustar el `KeyboardAvoidingView` de cada pantalla** (`behavior` y `keyboardVerticalOffset` a mano): sigue habiendo una solución por pantalla y el desfase depende de la barra inferior y de la zona segura de cada dispositivo.
3. **`react-native-keyboard-controller`:** la solución más completa (insets del teclado animados, desplazamiento al campo), pero es una dependencia **nativa**: exige un APK nuevo por EAS y aprobación. Descartada por ahora (se puede reconsiderar si la opción 4 no basta en los dispositivos reales).
4. **Hook y envoltorio compartidos en JS (elegida):** `useAlturaTeclado` escucha los eventos de `Keyboard` de React Native y `PantallaConTeclado` mide **cuánto tapa el teclado a su propio contenedor** (borde inferior del contenedor en la ventana menos el borde superior del teclado) y deja exactamente ese espacio abajo. No depende de `adjustResize` ni de adivinar la altura de la barra inferior o de la zona segura: si el contenedor ya termina por encima de ellas, el solape es menor y el espacio también.

**Botón atrás**
1. **Un `BackHandler` en cada pantalla:** reparte la lógica y es fácil que dos pantallas compitan por el mismo evento.
2. **Migrar a React Navigation:** resuelve la pila de navegación, pero es un cambio grande de arquitectura fuera del alcance de una mejora de UI.
3. **Un único listener en `App.tsx` que delega en una función pura (elegida):** `decidirAtras(estado, ahora)` recibe el estado de navegación y devuelve la acción; `App.tsx` solo la ejecuta. Los pasos internos (código del login y pasos de la recuperación) los informa cada pantalla hacia arriba.

## Decisión Tomada

### Teclado (TASK-075)
* **Archivos nuevos:** `src/utils/teclado.ts` (cálculos puros, sin React Native, probados con `node --test`), `src/shared/useAlturaTeclado.ts` (hook) y `src/shared/PantallaConTeclado.tsx` (envoltorio).
* **`useAlturaTeclado()`** devuelve `{ visible, alto, arriba }` (alto del teclado y su borde superior en coordenadas de la pantalla). En Android escucha `keyboardDidShow`/`keyboardDidHide` (no hay eventos `Will`); en iOS, `keyboardWillShow`/`keyboardWillHide`. Quita los listeners al desmontar.
* **`PantallaConTeclado`** (solo cambia el comportamiento en **Android**; en **iOS** sigue renderizando el `KeyboardAvoidingView` con `behavior="padding"` que tiene hoy cada pantalla, para no cambiar iOS):
  * Mide su borde inferior con `measureInWindow` y calcula el solape con `solapeTeclado(...)` (puro). El espacio inferior es ese solape, nunca negativo, y con un tope para que, si el teclado fuera más alto que la pantalla, quede siempre un mínimo de contenido visible.
  * **Modo `scroll`** (formularios y buscadores): un `ScrollView` con `keyboardShouldPersistTaps="handled"`, el espacio inferior en el contenido y, al abrirse el teclado o enfocarse otro campo, **desplazamiento automático al campo enfocado** (`TextInput.State.currentlyFocusedInput()`); si cabe, también deja a la vista el botón principal (`refBotonPrincipal`). El desplazamiento lo calcula `desplazamientoAlCampo(...)` (puro). Buscadores: `keyboardDismissMode="on-drag"` (cerrar el teclado al desplazar la lista es natural ahí); formularios: `"none"` (se cierra al tocar fuera, sin perder el toque sobre botones por `handled`).
  * **Modo `fijo`** (chatbot y modales): un `View` cuyo espacio inferior es el solape; el contenido de arriba se encoge (la lista de mensajes tiene `flex: 1`) y lo de abajo (la barra de mensaje o el cuadro del modal) sube sobre el teclado. Avisa con `onTecladoCambia(visible)` para que el chatbot vuelva al último mensaje.
  * Respeta `ANCHO_MAXIMO_CONTENIDO` (lo sigue aplicando `App.tsx`) y no anima el cambio de altura: sin saltos raros, solo el ajuste al abrir y cerrar.
* **Barra inferior:** en Android, `App.tsx` oculta la `BottomNavBar` mientras el teclado está abierto (decisión del usuario: puede taparla, mejor ocultarla) y la vuelve a mostrar al cerrarlo; `PantallaConTeclado` recalcula el solape al cambiar su tamaño. En iOS no cambia.
* **Regla (decisión del usuario):** el teclado puede tapar la barra inferior, pero **nunca** el campo enfocado ni el botón principal; si el contenido es largo, se desplaza hasta el campo enfocado.
* **Migración:** primero `ChatBot` (modo `fijo`), luego login, registro, recuperación, editar paciente y médico, registrar toma (paciente y médico), los dos buscadores (modo `scroll`) y `ResponderAlertaModal` (modo `fijo` dentro del modal). Se conservan todos los `testID`, la accesibilidad y el modo simulado.
* **Sin dependencias nuevas** ni cambios nativos: es JS, se prueba con Expo Go o con un APK nuevo solo por el `versionCode`.

### Botón atrás de Android (TASK-076)
* **Archivos nuevos:** `src/utils/navegacionAtras.ts` (función pura `decidirAtras(estado, ahora)`, probada) y, en `App.tsx`, **un único** listener de `BackHandler` (`hardwareBackPress`) que ejecuta la acción, devuelve siempre `true` (la acción «salir» la ejecuta la propia app con `BackHandler.exitApp()`), y se quita al desmontar. Solo Android (en iOS no se registra).
* **Estado que recibe** (sin datos personales): `restaurando`, `rol` (o `null` sin sesión), `pantallaAuth` (`login` | `registro` | `recuperar`), `pasoInterno` (lo informan `InicioSesion`: `credenciales` | `otp`; y `RecuperacionContrasena`: `correo` | `codigo` | `nueva`), la subpantalla visible (`editarPerfil`, `registrarToma`, `editarMedico`, `registrandoPaciente`, `detallePaciente`, `detalleSolicitud`), `pestanaActiva`, `pestanaInicio` del rol y el instante del último «atrás» en la raíz.
* **Prioridad** (de más específico a menos):
  1. **Modal abierto:** lo cierra el propio `<Modal>` con su `onRequestClose` (React Native se lo entrega antes que al `BackHandler`). Se añade `onRequestClose` a los 4 que no lo tienen, con la acción de la tabla de arriba.
  2. **Subpantalla abierta:** ejecuta su `onBack`, igual que la flecha. Si hay dos (médico: registrando toma sobre el detalle del paciente), cierra la de encima: primero `registrandoPaciente`, que vuelve al detalle.
  3. **Autenticación:** paso del código del login → vuelve a las credenciales (como su botón «Volver»); `SolicitudRegistro` → login; recuperación en el paso 2 o 3 → **paso 1** (nunca a un paso cuyo código ya se consumió), borrando el código y el token del estado (ADR-0015); recuperación en el paso 1 → login.
  4. **Pestaña distinta de la de inicio del rol** → pestaña de inicio (`Inicio`, `Pacientes` o `Solicitudes`).
  5. **Raíz** (login sin sesión en el paso de credenciales, o pestaña de inicio con sesión): la primera pulsación muestra «Presiona otra vez para salir» (`ToastAndroid`, del propio React Native, sin dependencias) y la segunda dentro de **2 s** sale con `BackHandler.exitApp()`. **No** cierra la sesión.
* **Casos especiales:** mientras se restaura la sesión, el «atrás» se ignora (devuelve `true`: no sale por accidente). Un 401 que cierra la sesión pasa por `handleLogout`, que reinicia todos los estados, así que el siguiente «atrás» parte de un estado limpio (login). Cerrar sesión también reinicia el contador del doble toque.
* **Formularios con datos sin guardar:** el «atrás» hace **lo mismo que la flecha** (preferencia del usuario), y hoy ninguna flecha pide confirmación, así que no se añade ninguna. Si un formulario está guardando, su botón ya está deshabilitado y su modal de confirmación ignora el «atrás».
* La flecha atrás de la app no cambia.

## Estado de la implementación
Teclado implementado en TASK-075, botón atrás en TASK-076 y cierre en TASK-077 (`versionCode` 4). La lógica pura está probada con `node --test`; la verificación en tablet y teléfono la hace el usuario con la lista de `mobile/README.md` § Verificación manual (RT-07), y TASK-077 sigue en [~] hasta entonces.

## Consecuencias
* **Positivas:** una sola solución de teclado para todas las pantallas, sin dependencias nativas ni APK obligatorio; el cálculo depende del solape real y no de alturas supuestas; el «atrás» es predecible, igual a la flecha, y su lógica se prueba sin dispositivo.
* **Negativas / riesgos asumidos:**
  * **No se puede probar un teclado real en este entorno** (RT-07): las alturas e inserciones que reportan Samsung Keyboard y otros teclados, la barra de sugerencias y el modo flotante o dividido de las tablets solo se verifican en dispositivo; lo verifica el usuario con la lista de la Fase 3.
  * Los eventos `keyboardDidShow` de Android llegan **después** de que el teclado aparece: puede verse un instante el campo tapado antes del ajuste (sin animación sincronizada; la evitaría `react-native-keyboard-controller`, nativa).
  * Ocultar la barra inferior con el teclado abierto cambia el alto del contenedor y obliga a recalcular el solape (un ajuste extra al abrir y al cerrar).
  * Si en algún dispositivo las coordenadas de `measureInWindow` y las del teclado no compartieran origen (ventana sin *edge-to-edge*), el solape se desfasaría en el alto de la barra de estado: se compensa comparando `Dimensions` de pantalla y de ventana, y se verifica en dispositivo.
  * Las pantallas con pasos internos tienen que informar su paso a `App.tsx` (una prop más en `InicioSesion` y `RecuperacionContrasena`).
