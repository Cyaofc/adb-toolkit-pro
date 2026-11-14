# ADB Toolkit PRO

Aplicación de escritorio en Python y Tkinter para administrar dispositivos Android con ADB, Fastboot y scrcpy. Interfaz en español con identidad visual morada y logo integrado.

![Interfaz](docs/interfaz.png)

## Ejecutar

Requiere Python 3.10 o posterior con Tkinter y las [Android SDK Platform Tools](https://developer.android.com/tools/releases/platform-tools). [scrcpy](https://github.com/Genymobile/scrcpy) es opcional para las funciones de pantalla. ClamAV es opcional para los análisis antivirus.

Coloca `adb` y `fastboot` en el PATH o en una carpeta `platform-tools` junto a la aplicación. En Windows pueden usarse los ejecutables `.exe`.

```bash
python -m pip install -r requirements.txt
python adb_toolkit.py
```

En Linux puede ser necesario instalar Tkinter mediante el gestor de paquetes de la distribución (por ejemplo, `python3-tk` en Debian/Ubuntu) y ejecutar con `python3`.

Conecta el teléfono, activa la depuración USB y acepta su autorización. Para Wi-Fi, activa la depuración inalámbrica y empareja el dispositivo si se solicita.

## Funciones

- Detección automática de dispositivos y panel de información.
- Gestión visual de aplicaciones y extracción de APKs sin borrar los originales.
- Explorador de archivos con transferencias de selección múltiple.
- Instalación de APK y archivos APKS/XAPK/APKM mediante `install-multiple`.
- Logcat con prioridades de color y búsqueda en vivo.
- Controles de pantalla, simulación de batería, sideload y bugreport.
- Descubrimiento Wi-Fi por mDNS e historial de conexiones.
- Herramientas Fastboot con confirmaciones para operaciones delicadas.
- Temas oscuro morado y claro, cambio en vivo y licencia local Demo/PRO.

## Archivos

- `adb_toolkit.py`: aplicación completa, incluidos los logos usados por la interfaz.
- `adb_toolkit_utils.py`: utilidades originales compatibles.
- `assets/logo.png`: logo original para futuras modificaciones.
- `docs/interfaz.png`: captura de referencia.

La configuración y la clave de activación se guardan localmente en `~/.adb_toolkit_pro.json`; este archivo no forma parte del repositorio. El mecanismo de licencia es local y no ofrece protección criptográfica frente a quien tenga acceso al código fuente.

## Validación y límites

Se verificaron sintaxis, arranque de Tkinter, filtros, colores, cambio de tema y comandos mediante simulaciones. Las operaciones físicas requieren validación con dispositivos reales. Fastboot y los modos de servicio dependen del fabricante y pueden borrar datos o impedir el arranque; revisa siempre las confirmaciones.

Los paquetes divididos deben contener un conjunto de APK compatibles con el dispositivo y entre sí. No se seleccionan automáticamente variantes alternativas de un mismo bundle ni se transfieren archivos OBB adicionales.


## Novedades 3.1: Automator, Magisk, Galería y Recuperación

La automatización está integrada de forma nativa en Tkinter, adaptando el motor del archivo `adb_automator.py` proporcionado por el usuario. No se necesita PySide6. Se conservan los tipos de pasos y el formato JSON (versión 1), las repeticiones, el bucle infinito y las esperas. La ejecución se detiene ante errores. La vista del teléfono permite grabar taps, pulsaciones largas y deslizamientos; los gestos se ejecutan al grabarlos solo si se activa esa opción. Las secuencias importadas se revisan en la tabla y se confirman antes de ejecutarlas.

- **Magisk:** detección con autorización root, instalación de módulos ZIP, activación, desactivación, eliminación al reiniciar y edición de `system.prop`. El editor exige guardar una copia local antes de escribir. No instala root ni modifica automáticamente boot/init_boot. Las acciones usan los mecanismos documentados en las [herramientas](https://github.com/topjohnwu/Magisk/blob/master/docs/tools.md) y la [guía de módulos de Magisk](https://github.com/topjohnwu/Magisk/blob/master/docs/guides.md).
- **Galería:** lista y filtra imágenes de DCIM, Pictures y Download, muestra vistas previas con Pillow y descarga selecciones sin sobrescribir copias locales. HEIC requiere un códec externo; siempre se puede descargar el original. Vista previa limitada a archivos de hasta 50 MB.
- **Recuperación:** copia a la laptop archivos aún existentes en papeleras accesibles (`.trashed-*` y directorios comunes de papelera). No cambia el estado de la papelera ni borra el original. No puede recuperar datos eliminados definitivamente, papeleras privadas, copias de nube o contenido bloqueado por Android. La [cifra por archivo de Android](https://source.android.com/docs/security/features/encryption/file-based) impide prometer una recuperación genérica de la memoria interna mediante ADB.

Conserva juntos `adb_toolkit.py`, `adb_toolkit_utils.py`, `adb_toolkit_extensions.py` y `adb_automation_core.py`. No es necesario instalar Pillow para usar las demás funciones, pero sí para las vistas previas y la pantalla del Automator.

Pruebas sin teléfono (comandos simulados):

```bash
python -m unittest discover -s tests -v
```

Las operaciones con Magisk, fabricantes y papeleras reales requieren validación con un teléfono. Ninguna prueba automática modifica un dispositivo.
