# ADB Toolkit · Conexión

Acompañante para Android 11 o posterior. Guía el emparejamiento por código con
ADB Toolkit PRO desde los ajustes de Android. La computadora debe estar en la
misma red Wi-Fi. El APK no solicita permisos de cámara, micrófono ni control.

## Compilar

Se requiere JDK, `zip`, Android SDK Platform 35 y Android SDK Build-Tools con
`aapt2`, `d8`, `zipalign` y `apksigner`. Configura las siguientes variables antes de
ejecutar `./android-companion/build.sh /ruta/ADB-Toolkit-Conexion.apk` desde la raíz.

| Variable | Valor |
| --- | --- |
| `ANDROID_JAR` | Ruta al archivo `platforms/android-35/android.jar` del SDK |
| `ANDROID_BUILD_TOOLS` | Ruta al directorio de Build-Tools |
| `APK_KEYSTORE` | Ruta al almacén de claves de firma |
| `APK_KEY_ALIAS` | Alias de la clave |
| `APK_STORE_PASSWORD` | Contraseña del almacén de claves, en el entorno |

El script empaqueta, alinea, firma y verifica el APK. Usa el mismo certificado
de firma al preparar una actualización de un APK instalado.
