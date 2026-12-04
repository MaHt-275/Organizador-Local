"""Resolución de rutas multiplataforma (desarrollo local y ejecutable PyInstaller)."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def obtener_app_dir() -> Path:
    """Carpeta donde viven los recursos de solo lectura (mods/, recetas/, icono.png)."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def obtener_data_dir() -> Path:
    """Carpeta escribible para sistema.db y archivos de configuración del usuario."""
    app_dir = obtener_app_dir()

    # Si estamos ejecutando desde código fuente y ya existe sistema.db aquí,
    # mantenemos la carpeta local intacta (compatibilidad con tu entorno actual).
    if not getattr(sys, "frozen", False) and (app_dir / "sistema.db").exists():
        return app_dir

    # En ejecutable empaquetado o instalación limpia: carpeta estándar del SO.
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
        data_dir = base / "OrganizadorLocal"
    else:
        data_dir = Path.home() / ".local" / "share" / "OrganizadorLocal"

    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


APP_DIR: Path = obtener_app_dir()
DATA_DIR: Path = obtener_data_dir()
