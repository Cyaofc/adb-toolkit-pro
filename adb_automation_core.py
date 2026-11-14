"""Motor adaptado del ADB Automator suministrado por el usuario (sin dependencia Qt)."""
import os, time, re, shlex
from dataclasses import dataclass, field, asdict
from datetime import datetime

KEY_PRESETS = [
    "KEYCODE_HOME", "KEYCODE_BACK", "KEYCODE_APP_SWITCH", "KEYCODE_POWER", "KEYCODE_WAKEUP",
    "KEYCODE_SLEEP", "KEYCODE_ENTER", "KEYCODE_DEL", "KEYCODE_TAB", "KEYCODE_MENU",
    "KEYCODE_VOLUME_UP", "KEYCODE_VOLUME_DOWN", "KEYCODE_VOLUME_MUTE", "KEYCODE_DPAD_UP",
    "KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_LEFT", "KEYCODE_DPAD_RIGHT", "KEYCODE_DPAD_CENTER",
    "KEYCODE_MEDIA_PLAY_PAUSE", "KEYCODE_CAMERA", "KEYCODE_NOTIFICATION",
]

SCHEMA = {
    "tap": ("Tocar (tap)", [
        ("x", "X", "int", 540), ("y", "Y", "int", 1200)]),
    "long_press": ("Pulsación larga", [
        ("x", "X", "int", 540), ("y", "Y", "int", 1200), ("ms", "Duración (ms)", "int", 1000)]),
    "swipe": ("Deslizar (swipe)", [
        ("x1", "X inicio", "int", 540), ("y1", "Y inicio", "int", 1600),
        ("x2", "X fin", "int", 540), ("y2", "Y fin", "int", 600),
        ("ms", "Duración (ms)", "int", 300)]),
    "text": ("Escribir texto", [
        ("text", "Texto (solo ASCII)", "str", "")]),
    "key": ("Tecla", [
        ("key", "Keycode", "key", "KEYCODE_HOME")]),
    "app_start": ("Abrir app", [
        ("package", "Paquete (com.x.y)", "str", "")]),
    "app_stop": ("Cerrar app", [
        ("package", "Paquete (com.x.y)", "str", "")]),
    "open_url": ("Abrir URL", [
        ("url", "URL", "str", "https://")]),
    "shell": ("Comando shell", [
        ("command", "Comando", "str", "")]),
    "wait": ("Esperar", [
        ("seconds", "Segundos", "float", 1.0)]),
    "screenshot": ("Captura de pantalla", [
        ("folder", "Carpeta destino", "str", "~/adb_automator_shots")]),
    "tap_text": ("Tocar texto en pantalla", [
        ("query", "Texto / desc / id", "str", ""),
        ("match", "Coincidencia", "choice", "contiene", ["contiene", "exacto"]),
        ("timeout", "Tiempo máx. (s)", "float", 10.0)]),
    "wait_text": ("Esperar texto en pantalla", [
        ("query", "Texto / desc / id", "str", ""),
        ("match", "Coincidencia", "choice", "contiene", ["contiene", "exacto"]),
        ("timeout", "Tiempo máx. (s)", "float", 15.0)]),
}

@dataclass
class Step:
    type: str
    args: dict = field(default_factory=dict)
    delay: float = 1.0       # espera tras ejecutar el paso
    note: str = ""
    enabled: bool = True

    @staticmethod
    def from_dict(d):
        if d.get("type") not in SCHEMA:
            raise ValueError(f"Tipo de paso desconocido: {d.get('type')}")
        return Step(
            type=d["type"], args=dict(d.get("args", {})),
            delay=float(d.get("delay", 1.0)), note=str(d.get("note", "")),
            enabled=bool(d.get("enabled", True)),
        )

    def summary(self):
        return ", ".join(f"{k}={v}" for k, v in self.args.items())

def interruptible_sleep(seconds, stopped):
    end = time.monotonic() + max(0.0, seconds)
    while not stopped():
        left = end - time.monotonic()
        if left <= 0:
            break
        time.sleep(min(0.05, left))

def execute_step(step, serial, log, stopped, backend):
    t, a = step.type, step.args
    if t == "tap":
        backend.shell(serial, f"input tap {int(a['x'])} {int(a['y'])}")
    elif t == "long_press":
        x, y = int(a["x"]), int(a["y"])
        backend.shell(serial, f"input swipe {x} {y} {x} {y} {int(a['ms'])}")
    elif t == "swipe":
        backend.shell(serial, "input swipe {} {} {} {} {}".format(
            int(a["x1"]), int(a["y1"]), int(a["x2"]), int(a["y2"]), int(a["ms"])))
    elif t == "text":
        txt = a["text"]
        if not txt.isascii():
            log("⚠ 'input text' no soporta caracteres no ASCII; puede fallar.")
        backend.shell(serial, "input text " + shlex.quote(txt.replace(" ", "%s")))
    elif t == "key":
        backend.shell(serial, f"input keyevent {shlex.quote(str(a['key']))}")
    elif t == "app_start":
        out = backend.shell(serial, "monkey -p {} -c android.intent.category.LAUNCHER 1".format(
            shlex.quote(a["package"])))
        if "No activities found" in out or "monkey aborted" in out:
            raise RuntimeError(f"No se pudo abrir {a['package']} (¿paquete correcto?)")
    elif t == "app_stop":
        backend.shell(serial, f"am force-stop {shlex.quote(a['package'])}")
    elif t == "open_url":
        backend.shell(serial, "am start -a android.intent.action.VIEW -d " + shlex.quote(a["url"]))
    elif t == "shell":
        out = backend.shell(serial, a["command"], timeout=120).strip()
        if out:
            log("   ↳ " + out.replace("\n", "\n     "))
    elif t == "wait":
        interruptible_sleep(float(a["seconds"]), stopped)
    elif t == "screenshot":
        folder = os.path.expanduser(a.get("folder") or "~/adb_automator_shots")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, datetime.now().strftime("shot_%Y%m%d_%H%M%S_%f.png"))
        with open(path, "wb") as f:
            f.write(backend.screenshot(serial))
        log(f"   ↳ guardada: {path}")
    elif t in ("tap_text", "wait_text"):
        exact = a.get("match") == "exacto"
        deadline = time.monotonic() + float(a.get("timeout", 10))
        while True:
            if stopped():
                return
            pos = backend.find(serial, a["query"], exact)
            if pos:
                if t == "tap_text":
                    backend.shell(serial, f"input tap {pos[0]} {pos[1]}")
                    log(f"   ↳ tocado '{a['query']}' en {pos}")
                else:
                    log(f"   ↳ encontrado '{a['query']}'")
                return
            if time.monotonic() >= deadline:
                raise RuntimeError(f"No apareció '{a['query']}' en {a.get('timeout')} s")
            interruptible_sleep(1.0, stopped)
    else:
        raise RuntimeError(f"Tipo de paso no soportado: {t}")
