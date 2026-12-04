"""
verificar_instalacion.py — Comprueba que Economía v2 y el mod Calendario cargan bien.
NO modifica tu base: trabaja sobre una copia temporal de sistema.db.
Uso (desde la carpeta del proyecto):  python3 verificar_instalacion.py
"""
import importlib.util
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

errores = []


def paso(nombre, fn):
    """Ejecuta una comprobación e imprime OK/FALLO sin detener las demás."""
    try:
        detalle = fn()
        print(f"[OK]    {nombre}" + (f"  ->  {detalle}" if isinstance(detalle, str) and detalle else ""))
    except Exception as e:  # noqa: BLE001 — queremos ver cualquier fallo
        errores.append(nombre)
        print(f"[FALLO] {nombre}  ->  {type(e).__name__}: {e}")


carpeta = Path(__file__).resolve().parent
sys.path.insert(0, str(carpeta))

import db  # noqa: E402

orig = carpeta / "sistema.db"
if not orig.exists():
    sys.exit("No encuentro sistema.db junto a este script. Ejecútalo desde la carpeta del proyecto.")

tmp = Path(tempfile.mkdtemp()) / "copia.db"
shutil.copy(orig, tmp)                      # todo lo que sigue se hace sobre la COPIA
print(f"Probando sobre una copia temporal de tu base ({tmp}).\n")

import economia as eco  # noqa: E402

paso("db.py trae las correcciones (calcular_compra_dual, canal en registrar_gasto)",
     lambda: all(hasattr(db, n) for n in ("calcular_compra_dual", "clasificar_canal_fuente")) or (_ for _ in ()).throw(RuntimeError("db.py antiguo")))
paso("clasificador de canal lee el paréntesis",
     lambda: db.clasificar_canal_fuente("ODEPA S2 (Supermercado)", "tomate", "kg", 1.0) == "supermercado" or (_ for _ in ()).throw(RuntimeError("db.py sin el parche del clasificador")))
paso("migración de Economía v2 (dos veces, idempotente)", lambda: (eco.asegurar_esquema(tmp), eco.asegurar_esquema(tmp)) and None)
paso("abonos pendientes", lambda: f"{len(eco.aplicar_abonos_pendientes(db_path=tmp))} aplicados")
paso("auditoría numérica", lambda: f"{len(eco.resumen_para_llm(eco.auditar(db_path=tmp)).splitlines())} líneas de resumen")
paso("cierres mensuales", lambda: f"{len(eco.cerrar_meses_pendientes(db_path=tmp))} meses cerrados en la copia")

ruta_mod = carpeta / "mods" / "calendario_plan.py"


def _mod():
    spec = importlib.util.spec_from_file_location("mods.calendario_plan", ruta_mod)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.asegurar_tablas(tmp)
    return f"calendario: {m.calendario(db_path=tmp) is None and 'sin plan en curso' or 'plan en curso'}"


paso("mod Calendario (mods/calendario_plan.py)", _mod)
paso("mods_loader con gancho de refresco", lambda: hasattr(__import__("mods_loader").ModContext(), "registrar_refresco") or (_ for _ in ()).throw(RuntimeError("mods_loader antiguo")))

try:
    import dieta_logica
    paso("timeout/streaming de Ollama", lambda: f"OLLAMA_TIMEOUT={dieta_logica.OLLAMA_TIMEOUT}s, num_ctx={dieta_logica.OLLAMA_NUM_CTX}")
except Exception as e:  # noqa: BLE001
    errores.append("dieta_logica"); print(f"[FALLO] dieta_logica -> {e}")

try:
    import tkinter  # noqa: F401
    print("[OK]    tkinter disponible")
except ImportError:
    errores.append("tkinter"); print("[FALLO] tkinter no está instalado (Ubuntu: sudo apt install python3-tk)")

print("\n" + ("TODO LISTO: ya puedes abrir la app con  python3 escritorio.py" if not errores else f"Hay {len(errores)} problema(s): {', '.join(errores)}"))
sys.exit(1 if errores else 0)
