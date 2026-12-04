import json
import re
import unicodedata
from pathlib import Path

import db
import dieta_logica

MOD_NAME = "Cargador de Carpeta recetas/"
MOD_DESC = "Carga automáticamente archivos .json desde la carpeta recetas/ hacia el recetario."

RECETAS_DIR = Path("recetas")

_TIPOS_MAP = {
    "desayuno": "desayuno",
    "desayunos": "desayuno",
    "almuerzo": "almuerzo",
    "almuerzos": "almuerzo",
    "merienda": "merienda",
    "meriendas": "merienda",
    "once": "merienda",
    "colacion": "merienda",
    "colaciones": "merienda",
    "cena": "cena",
    "cenas": "cena",
}

_TEMPORADAS_MAP = {
    "verano": "verano",
    "otono": "otoño",
    "invierno": "invierno",
    "primavera": "primavera",
    "todo el ano": "todo el año",
    "anual": "todo el año",
}

_PLANTILLA_EJEMPLO = {
    "temporada": "verano",
    "tipo_comida": "almuerzo",
    "recetas": [
        {
            "nombre": "Ejemplo (archivo ignorado por empezar con _)",
            "tipo_comida": "almuerzo",
            "energia": "normal",
            "kcal": 0,
            "proteina_g": 0,
            "carbo_g": 0,
            "grasa_g": 0,
            "ingredientes": [
                {"ingrediente": "pechuga de pollo", "cantidad": 180, "unidad": "g"},
                {"ingrediente": "arroz", "cantidad": 90, "unidad": "g"},
                {"ingrediente": "tomate", "cantidad": 150, "unidad": "g"},
            ],
            "pasos": "Si dejas kcal en 0, el cargador calcula los macros automáticamente desde los ingredientes.",
        }
    ],
}


def _norm(texto: str) -> str:
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


def _inferir_desde_ruta(ruta: Path) -> tuple[str | None, str | None]:
    """Infiere tipo_comida y temporada desde el nombre del archivo o sus subcarpetas."""
    texto = _norm(str(ruta.with_suffix("")))
    tokens = texto.split()

    tipo_inf = None
    for tok in tokens:
        if tok in _TIPOS_MAP:
            tipo_inf = _TIPOS_MAP[tok]
            break

    temp_inf = None
    for clave, val in _TEMPORADAS_MAP.items():
        if clave in texto:
            temp_inf = val
            break

    return tipo_inf, temp_inf


def _esta_desactivado(ruta: Path, base_dir: Path) -> bool:
    """Ignora cualquier archivo o subcarpeta cuyo nombre empiece con '_' o '.'."""
    try:
        rel = ruta.relative_to(base_dir)
    except ValueError:
        rel = ruta
    return any(part.startswith(("_", ".")) for part in rel.parts)


def _asegurar_carpeta_recetas(recetas_dir: Path = RECETAS_DIR) -> None:
    recetas_dir.mkdir(parents=True, exist_ok=True)
    ejemplo = recetas_dir / "_ejemplo_formato.json"
    if not ejemplo.exists():
        try:
            ejemplo.write_text(
                json.dumps(_PLANTILLA_EJEMPLO, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass


def cargar_carpeta_recetas(
    ctx=None,
    recetas_dir: Path = RECETAS_DIR,
    db_path: Path | None = None,
) -> dict:
    """
    Escanea recetas/ (incluyendo subcarpetas) buscando archivos .json activos
    y los integra en la tabla `recetas` respetando borrados y ediciones del usuario.
    """
    _asegurar_carpeta_recetas(recetas_dir)
    ruta_db = db_path or (ctx.db_path if ctx is not None else db.DB_PATH)

    archivos = sorted(
        p for p in recetas_dir.rglob("*.json")
        if p.is_file() and not _esta_desactivado(p, recetas_dir)
    )

    with db.get_connection(ruta_db) as conn:
        existentes = {
            r["nombre"].strip().lower()
            for r in conn.execute("SELECT nombre FROM recetas").fetchall()
        }
        bloqueadas = {
            r["valor"]
            for r in conn.execute("SELECT valor FROM preferencias WHERE tipo = 'bloqueado'").fetchall()
        }

    resumen = {
        "archivos": len(archivos),
        "nuevas": 0,
        "ya_existentes": 0,
        "bloqueadas": 0,
        "errores": [],
    }

    for archivo in archivos:
        try:
            raw = json.loads(archivo.read_text(encoding="utf-8-sig"))
        except Exception as e:
            resumen["errores"].append(f"{archivo.name}: JSON inválido ({e})")
            continue

        tipo_ruta, _temp_ruta = _inferir_desde_ruta(archivo)

        if isinstance(raw, dict):
            lista = raw.get("recetas")
            tipo_archivo = _TIPOS_MAP.get(_norm(raw.get("tipo_comida", "")), tipo_ruta)
        elif isinstance(raw, list):
            lista = raw
            tipo_archivo = tipo_ruta
        else:
            resumen["errores"].append(f"{archivo.name}: formato raíz debe ser lista o diccionario con 'recetas'.")
            continue

        if not isinstance(lista, list):
            resumen["errores"].append(f"{archivo.name}: clave 'recetas' faltante o inválida.")
            continue

        for idx, item in enumerate(lista, start=1):
            if not isinstance(item, dict):
                resumen["errores"].append(f"{archivo.name} #{idx}: entrada no es un objeto JSON.")
                continue

            nombre = str(item.get("nombre", "")).strip()
            if not nombre:
                resumen["errores"].append(f"{archivo.name} #{idx}: receta sin nombre.")
                continue

            clave_nom = nombre.lower()
            if f"receta:{clave_nom}" in bloqueadas:
                resumen["bloqueadas"] += 1
                continue
            if clave_nom in existentes:
                resumen["ya_existentes"] += 1
                continue

            tipo_raw = _norm(item.get("tipo_comida", ""))
            tipo_final = _TIPOS_MAP.get(tipo_raw) or tipo_archivo or "almuerzo"
            energia = str(item.get("energia", "normal")).strip().lower()
            if energia not in ("baja", "normal"):
                energia = "normal"

            ings = item.get("ingredientes") or []
            pasos = str(item.get("pasos", "")).strip()

            try:
                kcal = int(round(float(item.get("kcal", 0) or 0)))
                prot = int(round(float(item.get("proteina_g", 0) or 0)))
                carb = int(round(float(item.get("carbo_g", 0) or 0)))
                grasa = int(round(float(item.get("grasa_g", 0) or 0)))

                if kcal <= 0:
                    calc = dieta_logica.calcular_macros_ingredientes(ings)
                    kcal = calc["kcal"]
                    prot = prot or calc["proteina_g"]
                    carb = carb or calc["carbo_g"]
                    grasa = grasa or calc["grasa_g"]

                if ctx is not None:
                    ctx.agregar_receta(
                        nombre=nombre,
                        tipo_comida=tipo_final,
                        energia=energia,
                        kcal=kcal,
                        proteina_g=prot,
                        carbo_g=carb,
                        grasa_g=grasa,
                        ingredientes=ings,
                        pasos=pasos,
                    )
                else:
                    db.agregar_receta(
                        nombre=nombre,
                        tipo_comida=tipo_final,
                        energia=energia,
                        kcal=kcal,
                        proteina_g=prot,
                        carbo_g=carb,
                        grasa_g=grasa,
                        ingredientes=ings,
                        pasos=pasos,
                        respetar_bloqueada=True,
                        sobrescribir=False,
                        db_path=ruta_db,
                    )
                existentes.add(clave_nom)
                resumen["nuevas"] += 1
            except Exception as e:
                resumen["errores"].append(f"{archivo.name} ({nombre}): {e}")

    return resumen


def register(ctx):
    global MOD_DESC
    res = cargar_carpeta_recetas(ctx=ctx, recetas_dir=RECETAS_DIR, db_path=ctx.db_path)

    if res["archivos"] == 0:
        MOD_DESC = (
            "Carpeta recetas/ lista (0 archivos .json activos). "
            "Coloca archivos .json en recetas/ (prefijo '_' para desactivar un archivo o carpeta)."
        )
    else:
        err_n = len(res["errores"])
        err_txt = f" | Errores: {err_n} ({res['errores'][0]})" if err_n else ""
        bloq_txt = f", {res['bloqueadas']} omitida(s) por borrado previo" if res["bloqueadas"] else ""
        MOD_DESC = (
            f"Carpeta recetas/: {res['archivos']} archivo(s) | "
            f"{res['nuevas']} nueva(s), {res['ya_existentes']} ya en DB{bloq_txt}{err_txt}."
        )
