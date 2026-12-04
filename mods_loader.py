import importlib.util
from pathlib import Path
import db

from rutas import APP_DIR
MODS_DIR = APP_DIR / "mods"


class ModContext:
    """API pública expuesta a los archivos dentro de mods/ para extender recetas, reglas, precios o pestañas."""

    def __init__(self, db_path: Path = db.DB_PATH):
        self.db_path = db_path
        self.reglas_ia: list[str] = []
        self.pestanas_extra: list[tuple[str, callable, str]] = []
        self.proveedores_precios: list[callable] = []
        self.mods_cargados: list[dict] = []
        self.refrescos: list[callable] = []   # funciones fn(app) que se ejecutan al final de app.refrescar_todo()

    def agregar_receta(
        self,
        nombre: str,
        tipo_comida: str,
        energia: str,
        kcal: int,
        proteina_g: int,
        carbo_g: int,
        grasa_g: int,
        ingredientes: list[dict],
        pasos: str,
    ) -> None:
        db.agregar_receta(
            nombre,
            tipo_comida,
            energia,
            kcal,
            proteina_g,
            carbo_g,
            grasa_g,
            ingredientes,
            pasos,
            respetar_bloqueada=True,
            sobrescribir=False,
            db_path=self.db_path,
        )

    def agregar_regla_ia(self, texto_regla: str) -> None:
        if texto_regla.strip():
            self.reglas_ia.append(texto_regla.strip())

    def registrar_pestana(self, titulo: str, builder_fn, seccion: str = "principal") -> None:
        """Registra una pestaña en el nivel principal o como subsección ("planificacion", "economia", "despensa")."""
        self.pestanas_extra.append((titulo, builder_fn, seccion))

    def registrar_refresco(self, fn) -> None:
        """Registra fn(app) para que la app la llame cada vez que se refresca la interfaz (nuevo plan, gasto, etc.)."""
        self.refrescos.append(fn)

    def registrar_proveedor_precios(self, fn) -> None:
        """
        Registra una función fn(ingrediente, pais, ciudad, epoca) -> dict | None
        con {'precio_total': int, 'cantidad_envase': float, 'unidad': str, 'fuente': str}.
        """
        self.proveedores_precios.append(fn)


def cargar_mods(db_path: Path = db.DB_PATH) -> ModContext:
    MODS_DIR.mkdir(exist_ok=True)
    ctx = ModContext(db_path=db_path)

    for archivo in sorted(MODS_DIR.glob("*.py")):
        if archivo.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"mods.{archivo.stem}", archivo)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if hasattr(mod, "register"):
                mod.register(ctx)
            ctx.mods_cargados.append(
                {
                    "archivo": archivo.name,
                    "nombre": getattr(mod, "MOD_NAME", archivo.stem),
                    "descripcion": getattr(mod, "MOD_DESC", "Sin descripción"),
                    "estado": "Activo",
                }
            )
        except Exception as e:
            ctx.mods_cargados.append(
                {
                    "archivo": archivo.name,
                    "nombre": archivo.stem,
                    "descripcion": str(e),
                    "estado": "Error",
                }
            )
    return ctx
