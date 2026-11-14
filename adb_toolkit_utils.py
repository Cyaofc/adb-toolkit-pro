"""Utilidades puras (sin GUI) para ADB Toolkit PRO."""
import os
import re
import shutil
import sys
from pathlib import Path

DOWNLOADS = {
    "adb": ("ADB (platform-tools)", "https://developer.android.com/tools/releases/platform-tools"),
    "fastboot": ("Fastboot (platform-tools)", "https://developer.android.com/tools/releases/platform-tools"),
    "scrcpy": ("scrcpy", "https://github.com/Genymobile/scrcpy/releases"),
}

_VAR_RE = re.compile(r"^[A-Za-z0-9._:\-]+$")


def find_executable(name, extra_dirs=None):
    """Busca un ejecutable en PATH, en extra_dirs y junto al script/ejecutable.
    Devuelve la ruta absoluta o "" si no existe."""
    found = shutil.which(name)
    if found:
        return found
    base = Path(sys.argv[0]).resolve().parent if sys.argv and sys.argv[0] else Path.cwd()
    dirs = [d for d in (extra_dirs or []) if d and os.path.isabs(d)]
    dirs += [str(base), str(base / "platform-tools"), str(Path.cwd() / "platform-tools")]
    for d in dirs:
        candidate = Path(d) / name
        if candidate.is_file():
            return str(candidate)
    return ""


def missing_dependencies(adb, fastboot, scrcpy):
    """Lista de (nombre, url_de_descarga) de lo que no se encontró.
    scrcpy es opcional pero se avisa igualmente."""
    result = []
    if not adb:
        result.append(DOWNLOADS["adb"])
    if not fastboot:
        result.append(DOWNLOADS["fastboot"])
    if not scrcpy:
        result.append(DOWNLOADS["scrcpy"])
    return result


def normalize_fastboot_variable(variable):
    """Devuelve la variable limpia o "" si contiene caracteres no permitidos."""
    variable = (variable or "").strip()
    if not variable or variable.startswith("-") or not _VAR_RE.match(variable):
        return ""
    return variable


def validate_slot(slot):
    return (slot or "").strip().lower() in ("a", "b")
