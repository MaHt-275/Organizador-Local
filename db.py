import sqlite3
import calendar
import json
import math
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

from rutas import DATA_DIR
DB_PATH = DATA_DIR / "sistema.db"

UNIDADES_VALIDAS = ("kg", "g", "L", "ml", "unidad", "paquete", "bandeja", "malla", "lata")
COMIDAS_POSIBLES = ("desayuno", "almuerzo", "merienda", "cena")
OBJETIVOS_VALIDOS = ("deficit", "mantencion", "volumen")
ACTIVIDADES_VALIDAS = ("sedentario", "ligero", "moderado", "intenso")
SEXOS_VALIDOS = ("masculino", "femenino")
EPOCAS_VALIDAS = ("auto", "verano", "otoño", "invierno", "primavera")

FACTORES_ACTIVIDAD = {
    "sedentario": 1.2,
    "ligero": 1.375,
    "moderado": 1.55,
    "intenso": 1.725,
}

AJUSTE_KCAL_OBJETIVO = {
    "deficit": -400,
    "mantencion": 0,
    "volumen": 300,
}

PROTEINA_POR_KG = {
    "deficit": 1.8,
    "mantencion": 1.4,
    "volumen": 1.7,
}

GRASA_POR_KG = {
    "deficit": 0.75,
    "mantencion": 0.85,
    "volumen": 0.95,
}

PAISES_HEMISFERIO_SUR = {
    "chile", "argentina", "peru", "perú", "uruguay", "paraguay",
    "bolivia", "brasil", "brazil", "australia", "nueva zelanda", "new zealand", "sudafrica", "sudáfrica",
}


CONDICIONES_JSON_PATH = DATA_DIR / "condiciones_cuentas.json"

CONDICIONES_DEFAULT: dict = {
    "version": 1,
    "condiciones": {
        "libre": {
            "etiqueta": "Libre (sin restricciones)",
            "descripcion": "Puede cubrir cualquier categoría, canal y compromiso mensual.",
            "categorias_permitidas": [],
            "canales_permitidos": ["todos"],
            "max_sellos": None,
            "es_desembolso_alimentario": False,
        },
        "solo_comida": {
            "etiqueta": "Solo comida (cualquier canal)",
            "descripcion": "Solo puede pagar gastos de categoría 'comida', en feria, supermercado o carnicería.",
            "categorias_permitidas": ["comida"],
            "canales_permitidos": ["todos"],
            "max_sellos": None,
            "es_desembolso_alimentario": True,
        },
        "baes_super": {
            "etiqueta": "BAES / Supermercado (máx. 2 sellos)",
            "descripcion": "Restringida a 'comida' en puntos de supermercado; registra política de máximo 2 sellos negros.",
            "categorias_permitidas": ["comida"],
            "canales_permitidos": ["supermercado"],
            "max_sellos": 2,
            "es_desembolso_alimentario": True,
        },
        "solo_feria": {
            "etiqueta": "Solo feria / mercado / carnicería",
            "descripcion": "Restringida a 'comida' fuera de supermercado (ferias libres, carnicerías, panaderías).",
            "categorias_permitidas": ["comida"],
            "canales_permitidos": ["feria", "carniceria", "panaderia", "granel"],
            "max_sellos": None,
            "es_desembolso_alimentario": True,
        },
    },
    "cuentas_reglas": {},
}


def clasificar_canal_fuente(fuente: str, ingrediente: str = "", unidad_precio: str = "", cant_envase: float = 1.0) -> str:
    """Clasifica una fuente de precio o compra en un canal normalizado: 'supermercado', 'feria', 'carniceria', 'panaderia', 'granel' o 'otro'."""
    # OJO: no usar normalizar_ingrediente(): borra lo que va entre paréntesis y
    # "ODEPA S2 (Supermercado)" quedaba como "odepa s2" (el canal se perdía).
    s_f = unicodedata.normalize("NFKD", str(fuente or ""))
    s_f = "".join(ch for ch in s_f if not unicodedata.combining(ch))  # quita tildes
    f_n = re.sub(r"\s+", " ", s_f.lower()).strip()                      # minúsculas, espacios simples
    if "super" in f_n:
        return "supermercado"
    if "feria" in f_n or "mercado" in f_n:
        return "feria"
    if "carnicer" in f_n:
        return "carniceria"
    if "panader" in f_n:
        return "panaderia"
    if "granel" in f_n:
        return "granel"
    if ingrediente:
        if es_compra_envasada(ingrediente, unidad_precio, cant_envase):
            return "supermercado"
        return "granel"
    return "otro"


def cargar_catalogo_condiciones(json_path: Path = CONDICIONES_JSON_PATH) -> dict:
    """Carga el archivo JSON editable de condiciones de cuentas (creando el base si no existe)."""
    base = json.loads(json.dumps(CONDICIONES_DEFAULT))
    if not json_path.exists():
        try:
            json_path.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        return base
    try:
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("condiciones"), dict):
            # Combinar defaults con definiciones personalizadas del usuario
            merged_conds = dict(base["condiciones"])
            for k, v in raw["condiciones"].items():
                if isinstance(v, dict):
                    merged_conds[str(k).strip().lower()] = {
                        "etiqueta": str(v.get("etiqueta") or k),
                        "descripcion": str(v.get("descripcion") or ""),
                        "categorias_permitidas": [normalizar_ingrediente(c) for c in (v.get("categorias_permitidas") or []) if normalizar_ingrediente(c)],
                        "canales_permitidos": [normalizar_ingrediente(c) for c in (v.get("canales_permitidos") or ["todos"]) if normalizar_ingrediente(c)] or ["todos"],
                        "max_sellos": v.get("max_sellos"),
                        "es_desembolso_alimentario": bool(v.get("es_desembolso_alimentario", "comida" in [normalizar_ingrediente(c) for c in (v.get("categorias_permitidas") or [])])),
                    }
            base["condiciones"] = merged_conds
            if isinstance(raw.get("cuentas_reglas"), dict):
                base["cuentas_reglas"] = raw["cuentas_reglas"]
    except Exception:
        pass
    return base


def guardar_catalogo_condiciones(data: dict, json_path: Path = CONDICIONES_JSON_PATH) -> None:
    json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def obtener_condicion_cuenta(nombre_cuenta: str, tipo_fallback: str = "libre", json_path: Path = CONDICIONES_JSON_PATH) -> dict:
    """Resuelve la regla efectiva de una cuenta desde condiciones_cuentas.json (con fallback al tipo legacy)."""
    cat = cargar_catalogo_condiciones(json_path)
    conds = cat["condiciones"]
    overrides = cat.get("cuentas_reglas") or {}
    nom_k = str(nombre_cuenta or "").strip().lower()

    if nom_k in overrides and isinstance(overrides[nom_k], dict):
        ov = overrides[nom_k]
        if "condicion" in ov and str(ov["condicion"]).lower() in conds:
            base_c = dict(conds[str(ov["condicion"]).lower()])
            for k, v in ov.items():
                if k != "condicion":
                    base_c[k] = v
            return base_c
        return {
            "etiqueta": str(ov.get("etiqueta") or "Personalizada"),
            "descripcion": str(ov.get("descripcion") or ""),
            "categorias_permitidas": [normalizar_ingrediente(c) for c in (ov.get("categorias_permitidas") or []) if normalizar_ingrediente(c)],
            "canales_permitidos": [normalizar_ingrediente(c) for c in (ov.get("canales_permitidos") or ["todos"]) if normalizar_ingrediente(c)] or ["todos"],
            "max_sellos": ov.get("max_sellos"),
            "es_desembolso_alimentario": bool(ov.get("es_desembolso_alimentario", True)),
        }

    t_fb = str(tipo_fallback or "libre").strip().lower()
    if t_fb in conds:
        return dict(conds[t_fb])
    if "comida" in t_fb:
        return dict(conds.get("solo_comida") or conds["libre"])
    return dict(conds["libre"])


def asignar_condicion_cuenta(nombre_cuenta: str, clave_condicion: str, json_path: Path = CONDICIONES_JSON_PATH) -> None:
    cat = cargar_catalogo_condiciones(json_path)
    c_key = str(clave_condicion or "libre").strip().lower()
    if c_key not in cat["condiciones"]:
        raise ValueError(f"Condición '{c_key}' no existe en {json_path.name}.")
    cat.setdefault("cuentas_reglas", {})[str(nombre_cuenta).strip().lower()] = {"condicion": c_key}
    guardar_catalogo_condiciones(cat, json_path)


def permite_gasto_en_cuenta(
    nombre_cuenta: str,
    tipo_fallback: str,
    categoria: str,
    canal: str = "todos",
    sellos_negras: int | None = None,
    json_path: Path = CONDICIONES_JSON_PATH,
) -> tuple[bool, str]:
    """Evalúa si una cuenta permite un gasto según categoría, canal de compra y límite de sellos."""
    regla = obtener_condicion_cuenta(nombre_cuenta, tipo_fallback, json_path=json_path)
    cat_n = normalizar_ingrediente(categoria)
    canal_n = normalizar_ingrediente(canal) or "todos"

    cats_perm = regla.get("categorias_permitidas") or []
    if cats_perm and cat_n not in cats_perm:
        return False, f"La cuenta '{nombre_cuenta}' ({regla['etiqueta']}) solo permite: {', '.join(cats_perm)}."

    canales_perm = regla.get("canales_permitidos") or ["todos"]
    if "todos" not in canales_perm:
        if canal_n in ("", "todos", "sin especificar"):
            return False, (
                f"La cuenta '{nombre_cuenta}' ({regla['etiqueta']}) exige indicar un canal permitido "
                f"({', '.join(canales_perm)})."
            )
        if canal_n not in canales_perm:
            return False, f"La cuenta '{nombre_cuenta}' ({regla['etiqueta']}) no permite canal '{canal_n}' (solo: {', '.join(canales_perm)})."

    max_s = regla.get("max_sellos")
    if max_s is not None and sellos_negras is not None:
        try:
            if int(sellos_negras) > int(max_s):
                return False, f"La cuenta '{nombre_cuenta}' admite máximo {int(max_s)} sello(s) negro(s) (producto tiene {int(sellos_negras)})."
        except (ValueError, TypeError):
            pass

    return True, "OK"

# Productos que en feria/carnicería/panadería se compran por peso exacto o fracción real (a granel)
INGREDIENTES_A_GRANEL = {
    "tomate", "papa", "cebolla", "zanahoria", "zapallo", "zapallo italiano",
    "repollo", "acelga", "espinaca", "lechuga", "pepino", "pimenton", "brocoli",
    "coliflor", "alcachofa", "apio", "ajo", "betarraga", "porotos verdes",
    "choclo", "arvejas", "habas", "limon", "palta",
    "platano", "manzana", "naranja", "mandarina", "kiwi", "pera", "uva",
    "durazno", "nectarin", "ciruela", "sandia", "melon", "frutilla",
    "pechuga de pollo", "trutro de pollo", "pollo", "pechuga de pavo",
    "pulpa de cerdo", "carne molida", "posta", "pan", "queso",
}

# Productos que normalmente se compran en envase cerrado mínimo (botella, bolsa, caja, bandeja)
INGREDIENTES_ENVASADOS = {
    "aceite", "arroz", "arroz integral", "quinoa", "mote",
    "lentejas", "porotos", "garbanzos", "tallarines", "fideos",
    "salsa de tomate", "leche", "yogurt", "avena", "avena tradicional",
    "huevo", "quesillo",
}

# Puente aproximado unidad <-> g/ml para evitar descalces entre recetas, despensa y precios ODEPA
PESO_POR_UNIDAD: dict[str, tuple[float, str]] = {
    "pan": (100.0, "g"),
    "yogurt": (125.0, "g"),
    "huevo": (60.0, "g"),
    "cebolla": (150.0, "g"),
    "platano": (120.0, "g"),
    "tomate": (150.0, "g"),
    "papa": (180.0, "g"),
    "zanahoria": (100.0, "g"),
    "zapallo italiano": (250.0, "g"),
    "repollo": (1200.0, "g"),
    "brocoli": (350.0, "g"),
    "coliflor": (600.0, "g"),
    "lechuga": (350.0, "g"),
    "pepino": (250.0, "g"),
    "pimenton": (160.0, "g"),
    "choclo": (200.0, "g"),
    "alcachofa": (250.0, "g"),
    "apio": (450.0, "g"),
    "ajo": (40.0, "g"),
    "palta": (180.0, "g"),
    "limon": (90.0, "g"),
    "manzana": (170.0, "g"),
    "naranja": (180.0, "g"),
    "pera": (170.0, "g"),
    "durazno": (150.0, "g"),
    "nectarin": (150.0, "g"),
    "ciruela": (70.0, "g"),
    "kiwi": (80.0, "g"),
    "mandarina": (90.0, "g"),
    "sandia": (4500.0, "g"),
    "melon": (1400.0, "g"),
}

# Líquidos/lácteos donde 1 ml ≈ 1 g cuando ODEPA o la receta difieren entre masa y volumen
EQUIV_G_ML = {"leche", "yogurt"}




ESTACIONES_VALIDAS = ("verano", "otoño", "invierno", "primavera", "todo")


def inferir_temporada_receta(nombre: str, ingredientes: list[dict] | None = None) -> str:
    """Infiere temporada ('verano', 'otoño', 'invierno', 'primavera') si está explícita; si no, 'todo'."""
    txt = normalizar_ingrediente(nombre)
    if re.search(r"\bverano\b|\bveranieg[oa]s?\b", txt):
        return "verano"
    if re.search(r"\botono\b|\botonal(es)?\b", txt):
        return "otoño"
    if re.search(r"\binvierno\b|\binvernal(es)?\b", txt):
        return "invierno"
    if re.search(r"\bprimavera\b|\bprimaveral(es)?\b", txt):
        return "primavera"
    return "todo"

def normalizar_ingrediente(nombre: str) -> str:
    """Quita tildes, pasa a minúsculas, elimina unidades entre paréntesis/corchetes y colapsa espacios."""
    s = unicodedata.normalize("NFKD", str(nombre or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", s)
    s = re.sub(r"\s+", " ", s.lower()).strip()
    return s


def normalizar_unidad(cantidad: float, unidad: str) -> tuple[float, str]:
    """Convierte kg->g y L->ml internamente para poder restar y calcular costos exactos."""
    u = unidad.strip()
    if u == "kg":
        return float(cantidad) * 1000.0, "g"
    if u == "L":
        return float(cantidad) * 1000.0, "ml"
    return float(cantidad), u


def convertir_cantidad_puente(
    ingrediente: str, cantidad: float, unidad_origen: str, unidad_destino: str
) -> tuple[float | None, bool]:
    """
    Convierte una cantidad desde unidad_origen a unidad_destino (normalizadas a g/ml/unidad).
    Devuelve (cantidad_convertida | None, uso_equivalencia_aprox).
    """
    c_orig, u_orig = normalizar_unidad(cantidad, unidad_origen)
    _, u_dest = normalizar_unidad(1.0, unidad_destino)

    if u_orig == u_dest:
        return c_orig, False

    ing_n = normalizar_ingrediente(ingrediente)

    # Puente directo g <-> ml para lácteos/líquidos de densidad ~1
    if ing_n in EQUIV_G_ML and {u_orig, u_dest} == {"g", "ml"}:
        return c_orig, True

    # Puente unidad <-> g/ml usando PESO_POR_UNIDAD
    eq = PESO_POR_UNIDAD.get(ing_n)
    if eq:
        peso_u, u_peso = eq
        if u_orig == "unidad":
            if u_dest == u_peso:
                return c_orig * peso_u, True
            if ing_n in EQUIV_G_ML and {u_dest, u_peso} == {"g", "ml"}:
                return c_orig * peso_u, True
        elif u_dest == "unidad":
            if u_orig == u_peso and peso_u > 0:
                return c_orig / peso_u, True
            if ing_n in EQUIV_G_ML and {u_orig, u_peso} == {"g", "ml"} and peso_u > 0:
                return c_orig / peso_u, True

    return None, False


def es_compra_envasada(ingrediente: str, unidad_precio: str, cant_envase_precio: float) -> bool:
    """Determina si un ingrediente se paga por envase cerrado entero en caja o por peso/unidad a granel."""
    nom = normalizar_ingrediente(ingrediente)
    u = unidad_precio.strip()
    if u in ("paquete", "bandeja", "malla", "lata", "L", "ml"):
        return True
    if nom in INGREDIENTES_ENVASADOS:
        return True
    if nom in INGREDIENTES_A_GRANEL:
        return False
    # Si el precio está registrado por un paquete de varias unidades (ej. docena de huevos), es envase cerrado
    if u == "unidad" and float(cant_envase_precio) > 1.0:
        return True
    return False


def resolver_epoca(pais: str, epoca_cfg: str, hoy: date | None = None) -> str:
    """Devuelve la estación configurada o la calcula según hemisferio y mes actual."""
    ep = (epoca_cfg or "auto").strip().lower()
    if ep in ("verano", "otoño", "invierno", "primavera"):
        return ep
    hoy = hoy or date.today()
    mes = hoy.month
    es_sur = (pais or "").strip().lower() in PAISES_HEMISFERIO_SUR
    if es_sur:
        if mes in (12, 1, 2):
            return "verano"
        if mes in (3, 4, 5):
            return "otoño"
        if mes in (6, 7, 8):
            return "invierno"
        return "primavera"
    else:
        if mes in (12, 1, 2):
            return "invierno"
        if mes in (3, 4, 5):
            return "primavera"
        if mes in (6, 7, 8):
            return "verano"
        return "otoño"


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


RECETAS_INICIALES = [
    # --- ALMUERZOS ---
    {
        "nombre": "Lentejas guisadas con arroz y sofrito",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 620,
        "proteina_g": 28,
        "carbo_g": 98,
        "grasa_g": 10,
        "ingredientes": [
            {"ingrediente": "lentejas", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "arroz", "cantidad": 60, "unidad": "g"},
            {"ingrediente": "zanahoria", "cantidad": 80, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Sofríe cebolla y zanahoria picada en aceite. Agrega lentejas remojadas, arroz y agua hirviendo; cocina 25 min hasta que estén blandas.",
    },
    {
        "nombre": "Lentejas guisadas con huevo duro y ensalada chilena (Alta proteína)",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 630,
        "proteina_g": 42,
        "carbo_g": 78,
        "grasa_g": 16,
        "ingredientes": [
            {"ingrediente": "lentejas", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
            {"ingrediente": "tomate", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "zanahoria", "cantidad": 80, "unidad": "g"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Cuece lentejas con zanahoria y sofrito ligero. Sirve con 2 huevos duros y ensalada de tomate con cebolla.",
    },
    {
        "nombre": "Pechuga de pollo a la plancha con arroz y ensalada de tomate",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 650,
        "proteina_g": 46,
        "carbo_g": 78,
        "grasa_g": 14,
        "ingredientes": [
            {"ingrediente": "pechuga de pollo", "cantidad": 180, "unidad": "g"},
            {"ingrediente": "arroz", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "tomate", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.25, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Dora la pechuga de pollo aliñada en sartén y desglasa con un chorrito de agua. Acompaña con arroz graneado y ensalada de tomate con cebolla.",
    },
    {
        "nombre": "Pechuga de pollo magra con papas cocidas y ensalada verde (Déficit / Alta proteína)",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 540,
        "proteina_g": 56,
        "carbo_g": 56,
        "grasa_g": 9,
        "ingredientes": [
            {"ingrediente": "pechuga de pollo", "cantidad": 240, "unidad": "g"},
            {"ingrediente": "papa", "cantidad": 240, "unidad": "g"},
            {"ingrediente": "repollo", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "tomate", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Sella la pechuga en sartén con agua para desglasar y casi nada de aceite. Sirve con papas cocidas y ensalada abundante de repollo y tomate.",
    },
    {
        "nombre": "Porotos con riendas tradicionales",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 640,
        "proteina_g": 26,
        "carbo_g": 104,
        "grasa_g": 11,
        "ingredientes": [
            {"ingrediente": "porotos", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "tallarines", "cantidad": 70, "unidad": "g"},
            {"ingrediente": "zapallo", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Cuece los porotos remojados con zapallo en cubos y sofrito de cebolla. Cuando estén blandos, agrega los tallarines partidos y cocina 10 min más.",
    },
    {
        "nombre": "Porotos granados o guisados con pechuga de pollo picada (Alta proteína)",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 610,
        "proteina_g": 49,
        "carbo_g": 74,
        "grasa_g": 10,
        "ingredientes": [
            {"ingrediente": "porotos", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "pechuga de pollo", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "zapallo", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Cuece los porotos con zapallo y sofrito de cebolla. Agrega cubos de pechuga dorada al final para multiplicar la proteína del plato.",
    },
    {
        "nombre": "Charquicán tradicional con huevo frito",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 610,
        "proteina_g": 24,
        "carbo_g": 82,
        "grasa_g": 19,
        "ingredientes": [
            {"ingrediente": "papa", "cantidad": 250, "unidad": "g"},
            {"ingrediente": "zapallo", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "carne molida", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Sofríe cebolla y carne molida. Agrega papas y zapallo en cubos con poca agua, cuece y muele rústicamente. Sirve con un huevo arriba.",
    },
    {
        "nombre": "Fideos con salsa boloñesa casera",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 680,
        "proteina_g": 34,
        "carbo_g": 92,
        "grasa_g": 17,
        "ingredientes": [
            {"ingrediente": "tallarines", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "carne molida", "cantidad": 130, "unidad": "g"},
            {"ingrediente": "salsa de tomate", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "zanahoria", "cantidad": 50, "unidad": "g"},
        ],
        "pasos": "Sofríe cebolla, zanahoria rallada y carne molida; añade salsa de tomate y cocina 10 min. Mezcla con los tallarines cocidos al dente.",
    },
    {
        "nombre": "Posta o carne magra a la cacerola con arroz y ensalada de repollo (Alta proteína)",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 610,
        "proteina_g": 48,
        "carbo_g": 72,
        "grasa_g": 12,
        "ingredientes": [
            {"ingrediente": "posta", "cantidad": 190, "unidad": "g"},
            {"ingrediente": "arroz", "cantidad": 85, "unidad": "g"},
            {"ingrediente": "repollo", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "zanahoria", "cantidad": 70, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Sella la posta en cubos con cebolla y zanahoria, agrega agua y cocina tapado 30 min. Acompaña con arroz y ensalada de repollo.",
    },
    {
        "nombre": "Garbanzos guisados con espinaca o acelga",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 590,
        "proteina_g": 25,
        "carbo_g": 88,
        "grasa_g": 12,
        "ingredientes": [
            {"ingrediente": "garbanzos", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "arroz", "cantidad": 50, "unidad": "g"},
            {"ingrediente": "acelga", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Cuece los garbanzos remojados con sofrito de cebolla y arroz. Al final incorpora acelga picada por 5 minutos.",
    },
    {
        "nombre": "Pollo al jugo con papas cocidas y ensalada de repollo",
        "tipo_comida": "almuerzo",
        "energia": "normal",
        "kcal": 630,
        "proteina_g": 42,
        "carbo_g": 74,
        "grasa_g": 16,
        "ingredientes": [
            {"ingrediente": "trutro de pollo", "cantidad": 200, "unidad": "g"},
            {"ingrediente": "papa", "cantidad": 250, "unidad": "g"},
            {"ingrediente": "repollo", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Dora el pollo con cebolla y condimentos, agrega media taza de agua y cocina tapado 25 min. Sirve con papas cocidas y ensalada de repollo.",
    },
    {
        "nombre": "Arroz con huevo revuelto, tomate y palta (Baja energía)",
        "tipo_comida": "almuerzo",
        "energia": "baja",
        "kcal": 670,
        "proteina_g": 23,
        "carbo_g": 81,
        "grasa_g": 29,
        "ingredientes": [
            {"ingrediente": "arroz", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
            {"ingrediente": "tomate", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "palta", "cantidad": 60, "unidad": "g"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Usa arroz cocido (o hazlo rápido), revuelve 2 huevos con tomate picado en sartén y sirve con láminas de palta en 10 minutos.",
    },
    {
        "nombre": "Salteado rápido de pechuga con zapallo italiano y arroz (Baja energía / Alta proteína)",
        "tipo_comida": "almuerzo",
        "energia": "baja",
        "kcal": 590,
        "proteina_g": 50,
        "carbo_g": 68,
        "grasa_g": 10,
        "ingredientes": [
            {"ingrediente": "pechuga de pollo", "cantidad": 200, "unidad": "g"},
            {"ingrediente": "zapallo italiano", "cantidad": 180, "unidad": "g"},
            {"ingrediente": "arroz", "cantidad": 80, "unidad": "g"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Saltea tiras de pechuga con zapallo italiano a fuego alto por 8 min y sirve con arroz cocido.",
    },
    # --- CENAS ---
    {
        "nombre": "Revuelto de zapallo italiano con tomate y 3 huevos",
        "tipo_comida": "cena",
        "energia": "baja",
        "kcal": 410,
        "proteina_g": 24,
        "carbo_g": 18,
        "grasa_g": 26,
        "ingredientes": [
            {"ingrediente": "zapallo italiano", "cantidad": 200, "unidad": "g"},
            {"ingrediente": "tomate", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 3, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Saltea zapallo italiano en cubos hasta que dore, agrega tomate picado y los 3 huevos batidos; revuelve hasta cuajar.",
    },
    {
        "nombre": "Pechuga de pollo salteada con verduras y ensalada de pepino (Déficit / Alta proteína)",
        "tipo_comida": "cena",
        "energia": "baja",
        "kcal": 430,
        "proteina_g": 54,
        "carbo_g": 24,
        "grasa_g": 11,
        "ingredientes": [
            {"ingrediente": "pechuga de pollo", "cantidad": 220, "unidad": "g"},
            {"ingrediente": "zapallo italiano", "cantidad": 180, "unidad": "g"},
            {"ingrediente": "pepino", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "tomate", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Cocina la pechuga en cubos en sartén desglasando con agua, añade zapallo italiano y acompaña con ensalada fresca de pepino y tomate.",
    },
    {
        "nombre": "Revuelto proteico de 3 huevos con quesillo, tomate y pan",
        "tipo_comida": "cena",
        "energia": "baja",
        "kcal": 510,
        "proteina_g": 38,
        "carbo_g": 42,
        "grasa_g": 20,
        "ingredientes": [
            {"ingrediente": "huevo", "cantidad": 3, "unidad": "unidad"},
            {"ingrediente": "quesillo", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "tomate", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "pan", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Revuelve 3 huevos con tomate picado y cubos de quesillo al final para mantenerlo cremoso. Acompaña con 1 pan.",
    },
    {
        "nombre": "Tortilla de papas y cebolla al sartén",
        "tipo_comida": "cena",
        "energia": "normal",
        "kcal": 490,
        "proteina_g": 21,
        "carbo_g": 48,
        "grasa_g": 22,
        "ingredientes": [
            {"ingrediente": "papa", "cantidad": 220, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 3, "unidad": "unidad"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 15, "unidad": "ml"},
        ],
        "pasos": "Cuece o dora papas en láminas finas con cebolla, mezcla con huevos batidos y cuaja en sartén por ambos lados.",
    },
    {
        "nombre": "Salteado rápido de pollo con verduras y fideos",
        "tipo_comida": "cena",
        "energia": "normal",
        "kcal": 540,
        "proteina_g": 38,
        "carbo_g": 62,
        "grasa_g": 13,
        "ingredientes": [
            {"ingrediente": "pechuga de pollo", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "zapallo italiano", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "zanahoria", "cantidad": 80, "unidad": "g"},
            {"ingrediente": "tallarines", "cantidad": 70, "unidad": "g"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Saltea tiras de pollo con zanahoria y zapallo italiano a fuego alto. Mezcla con tallarines cocidos.",
    },
    {
        "nombre": "Omelette de queso y tomate con pan tostado",
        "tipo_comida": "cena",
        "energia": "baja",
        "kcal": 460,
        "proteina_g": 25,
        "carbo_g": 38,
        "grasa_g": 22,
        "ingredientes": [
            {"ingrediente": "huevo", "cantidad": 3, "unidad": "unidad"},
            {"ingrediente": "queso", "cantidad": 40, "unidad": "g"},
            {"ingrediente": "tomate", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "pan", "cantidad": 1, "unidad": "unidad"},
        ],
        "pasos": "Bate 3 huevos, cuaja en sartén rellenando con queso y rodajas de tomate. Acompaña con 1 pan tostado.",
    },
    {
        "nombre": "Crema de zapallo con pollo desmenuzado",
        "tipo_comida": "cena",
        "energia": "normal",
        "kcal": 440,
        "proteina_g": 34,
        "carbo_g": 45,
        "grasa_g": 12,
        "ingredientes": [
            {"ingrediente": "zapallo", "cantidad": 250, "unidad": "g"},
            {"ingrediente": "papa", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "pechuga de pollo", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.25, "unidad": "unidad"},
        ],
        "pasos": "Cuece zapallo, papa y cebolla; licúa o muele con el caldo y agrega pechuga de pollo cocida desmenuzada.",
    },
    {
        "nombre": "Ensalada completa de lentejas, tomate, cebolla y huevo duro",
        "tipo_comida": "cena",
        "energia": "baja",
        "kcal": 470,
        "proteina_g": 26,
        "carbo_g": 54,
        "grasa_g": 15,
        "ingredientes": [
            {"ingrediente": "lentejas", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
            {"ingrediente": "tomate", "cantidad": 120, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.25, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 10, "unidad": "ml"},
        ],
        "pasos": "Mezcla lentejas cocidas frías o tibias con tomate en cubos, cebolla amortiguada, 2 huevos duros y aliño.",
    },
    {
        "nombre": "Carne molida salteada con acelga, cebolla y papa cocida (Alta proteína)",
        "tipo_comida": "cena",
        "energia": "normal",
        "kcal": 520,
        "proteina_g": 39,
        "carbo_g": 44,
        "grasa_g": 18,
        "ingredientes": [
            {"ingrediente": "carne molida", "cantidad": 160, "unidad": "g"},
            {"ingrediente": "acelga", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "papa", "cantidad": 180, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.5, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Dora la carne molida con cebolla y agrega acelga picada 4 min. Acompaña con papas cocidas.",
    },
    # --- MERIENDA / DESAYUNO ---
    {
        "nombre": "Avena con leche y plátano picado",
        "tipo_comida": "merienda",
        "energia": "baja",
        "kcal": 380,
        "proteina_g": 14,
        "carbo_g": 64,
        "grasa_g": 7,
        "ingredientes": [
            {"ingrediente": "avena tradicional", "cantidad": 60, "unidad": "g"},
            {"ingrediente": "leche", "cantidad": 200, "unidad": "ml"},
            {"ingrediente": "platano", "cantidad": 1, "unidad": "unidad"},
        ],
        "pasos": "Hidrata la avena en leche fría o tibia por 3 minutos y agrega el plátano en rodajas.",
    },
    {
        "nombre": "Pan con huevos revueltos y té o café",
        "tipo_comida": "merienda",
        "energia": "baja",
        "kcal": 390,
        "proteina_g": 18,
        "carbo_g": 44,
        "grasa_g": 15,
        "ingredientes": [
            {"ingrediente": "pan", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
            {"ingrediente": "aceite", "cantidad": 5, "unidad": "ml"},
        ],
        "pasos": "Prepara 2 huevos revueltos cremosos al sartén y sírvelos dentro del pan caliente.",
    },
    {
        "nombre": "Pan con quesillo, tomate y 2 huevos duros (Alta proteína)",
        "tipo_comida": "merienda",
        "energia": "baja",
        "kcal": 430,
        "proteina_g": 32,
        "carbo_g": 40,
        "grasa_g": 15,
        "ingredientes": [
            {"ingrediente": "pan", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "quesillo", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
            {"ingrediente": "tomate", "cantidad": 80, "unidad": "g"},
        ],
        "pasos": "Sirve el pan con láminas de quesillo y tomate, acompañado de 2 huevos duros o revueltos.",
    },
    {
        "nombre": "Yogurt natural con avena, leche y 2 huevos cocidos (Alta proteína)",
        "tipo_comida": "merienda",
        "energia": "baja",
        "kcal": 460,
        "proteina_g": 28,
        "carbo_g": 54,
        "grasa_g": 14,
        "ingredientes": [
            {"ingrediente": "yogurt", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "avena tradicional", "cantidad": 45, "unidad": "g"},
            {"ingrediente": "leche", "cantidad": 150, "unidad": "ml"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
        ],
        "pasos": "Mezcla yogurt con avena y un chorro de leche; acompaña aparte con 2 huevos duros.",
    },
    {
        "nombre": "Yogurt natural con avena y fruta de estación",
        "tipo_comida": "merienda",
        "energia": "baja",
        "kcal": 340,
        "proteina_g": 13,
        "carbo_g": 56,
        "grasa_g": 6,
        "ingredientes": [
            {"ingrediente": "yogurt", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "avena tradicional", "cantidad": 45, "unidad": "g"},
            {"ingrediente": "platano", "cantidad": 1, "unidad": "unidad"},
        ],
        "pasos": "Mezcla el yogurt con la avena y trozos de fruta fresca. Listo en 2 minutos.",
    },
    {
        "nombre": "Pan con queso derretido y tomate",
        "tipo_comida": "merienda",
        "energia": "baja",
        "kcal": 370,
        "proteina_g": 16,
        "carbo_g": 45,
        "grasa_g": 14,
        "ingredientes": [
            {"ingrediente": "pan", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "queso", "cantidad": 40, "unidad": "g"},
            {"ingrediente": "tomate", "cantidad": 80, "unidad": "g"},
        ],
        "pasos": "Tuesta el pan con queso hasta derretir y agrega láminas de tomate fresco.",
    },
    {
        "nombre": "Avena cocida con leche y huevo revuelto aparte",
        "tipo_comida": "desayuno",
        "energia": "baja",
        "kcal": 430,
        "proteina_g": 22,
        "carbo_g": 52,
        "grasa_g": 14,
        "ingredientes": [
            {"ingrediente": "avena tradicional", "cantidad": 50, "unidad": "g"},
            {"ingrediente": "leche", "cantidad": 200, "unidad": "ml"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
        ],
        "pasos": "Cocina la avena con leche 3 min y acompaña con 2 huevos revueltos.",
    },
    {
        "nombre": "Pan con quesillo y 3 huevos revueltos (Desayuno alta proteína)",
        "tipo_comida": "desayuno",
        "energia": "baja",
        "kcal": 490,
        "proteina_g": 36,
        "carbo_g": 39,
        "grasa_g": 20,
        "ingredientes": [
            {"ingrediente": "pan", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "quesillo", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 3, "unidad": "unidad"},
        ],
        "pasos": "Prepara 3 huevos revueltos y sirve con pan tostado y quesillo.",
    },
    {
        "nombre": "Pan con queso y 2 huevos",
        "tipo_comida": "desayuno",
        "energia": "baja",
        "kcal": 420,
        "proteina_g": 19,
        "carbo_g": 44,
        "grasa_g": 18,
        "ingredientes": [
            {"ingrediente": "pan", "cantidad": 1, "unidad": "unidad"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
            {"ingrediente": "queso", "cantidad": 30, "unidad": "g"},
        ],
        "pasos": "Tuesta el pan con queso y acompaña con 2 huevos revueltos o duros.",
    },
]


def init_db(db_path: Path = DB_PATH) -> None:
    """Crea tablas flexibles, migra esquemas antiguos y puebla recetario/configuración base sin borrar datos."""
    with get_connection(db_path) as conn:
        old_gastos = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='gastos'"
        ).fetchone()
        if old_gastos and "CHECK(categoria IN" in (old_gastos["sql"] or ""):
            conn.execute("PRAGMA foreign_keys = OFF;")
            conn.executescript(
                """
                ALTER TABLE gastos RENAME TO gastos_old;
                CREATE TABLE gastos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fecha TEXT NOT NULL,
                    cuenta_id INTEGER NOT NULL,
                    categoria TEXT NOT NULL,
                    monto INTEGER NOT NULL CHECK(monto > 0),
                    descripcion TEXT DEFAULT '',
                    FOREIGN KEY (cuenta_id) REFERENCES cuentas(id)
                );
                INSERT INTO gastos SELECT * FROM gastos_old;
                DROP TABLE gastos_old;

                ALTER TABLE reservas_mensuales RENAME TO reservas_old;
                CREATE TABLE reservas_mensuales (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    categoria TEXT NOT NULL UNIQUE,
                    monto_mensual INTEGER NOT NULL CHECK(monto_mensual >= 0)
                );
                INSERT INTO reservas_mensuales SELECT * FROM reservas_old;
                DROP TABLE reservas_old;

                ALTER TABLE despensa RENAME TO despensa_old;
                CREATE TABLE despensa (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ingrediente TEXT NOT NULL UNIQUE,
                    cantidad REAL NOT NULL DEFAULT 0 CHECK(cantidad >= 0),
                    unidad TEXT NOT NULL,
                    ultima_actualizacion TEXT NOT NULL
                );
                INSERT INTO despensa SELECT * FROM despensa_old;
                DROP TABLE despensa_old;

                ALTER TABLE precios RENAME TO precios_old;
                CREATE TABLE precios (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ingrediente TEXT NOT NULL UNIQUE,
                    precio_total INTEGER NOT NULL CHECK(precio_total >= 0),
                    cantidad_envase REAL NOT NULL CHECK(cantidad_envase > 0),
                    unidad TEXT NOT NULL,
                    fecha_actualizacion TEXT NOT NULL,
                    fuente TEXT NOT NULL DEFAULT 'real'
                );
                INSERT INTO precios (id, ingrediente, precio_total, cantidad_envase, unidad, fecha_actualizacion, fuente)
                SELECT id, ingrediente, precio_total, cantidad_envase, unidad, fecha_actualizacion, 'real' FROM precios_old;
                DROP TABLE precios_old;
                """
            )
            conn.execute("PRAGMA foreign_keys = ON;")

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS cuentas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                tipo TEXT NOT NULL CHECK(tipo IN ('libre', 'solo_comida')),
                saldo INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS gastos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                cuenta_id INTEGER NOT NULL,
                categoria TEXT NOT NULL,
                monto INTEGER NOT NULL CHECK(monto > 0),
                descripcion TEXT DEFAULT '',
                FOREIGN KEY (cuenta_id) REFERENCES cuentas(id)
            );

            CREATE TABLE IF NOT EXISTS reservas_mensuales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                categoria TEXT NOT NULL UNIQUE,
                monto_mensual INTEGER NOT NULL CHECK(monto_mensual >= 0)
            );

            CREATE TABLE IF NOT EXISTS despensa (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ingrediente TEXT NOT NULL UNIQUE,
                cantidad REAL NOT NULL DEFAULT 0 CHECK(cantidad >= 0),
                unidad TEXT NOT NULL,
                ultima_actualizacion TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS precios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ingrediente TEXT NOT NULL UNIQUE,
                precio_total INTEGER NOT NULL CHECK(precio_total >= 0),
                cantidad_envase REAL NOT NULL CHECK(cantidad_envase > 0),
                unidad TEXT NOT NULL,
                fecha_actualizacion TEXT NOT NULL,
                fuente TEXT NOT NULL DEFAULT 'real'
            );

            CREATE TABLE IF NOT EXISTS precios_canal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ingrediente TEXT NOT NULL,
                canal TEXT NOT NULL,
                precio_total INTEGER NOT NULL CHECK(precio_total >= 0),
                cantidad_envase REAL NOT NULL CHECK(cantidad_envase > 0),
                unidad TEXT NOT NULL,
                fecha_actualizacion TEXT NOT NULL,
                fuente TEXT NOT NULL DEFAULT 'odepa',
                UNIQUE(ingrediente, canal)
            );

            CREATE TABLE IF NOT EXISTS preferencias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo TEXT NOT NULL CHECK(tipo IN ('exclusion', 'favorito', 'bloqueado')),
                valor TEXT NOT NULL UNIQUE
            );

            CREATE TABLE IF NOT EXISTS plan_semanal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha_creacion TEXT NOT NULL,
                presupuesto_asignado INTEGER NOT NULL,
                plan_json TEXT NOT NULL,
                compras_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS recetas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                tipo_comida TEXT NOT NULL CHECK(tipo_comida IN ('desayuno', 'almuerzo', 'merienda', 'cena')),
                energia TEXT NOT NULL DEFAULT 'normal' CHECK(energia IN ('baja', 'normal')),
                kcal INTEGER NOT NULL DEFAULT 0,
                proteina_g INTEGER NOT NULL DEFAULT 0,
                carbo_g INTEGER NOT NULL DEFAULT 0,
                grasa_g INTEGER NOT NULL DEFAULT 0,
                ingredientes_json TEXT NOT NULL,
                pasos TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS config_dieta (
                clave TEXT PRIMARY KEY,
                valor TEXT NOT NULL
            );
            """
        )

        cols_precios = [r["name"] for r in conn.execute("PRAGMA table_info(precios)").fetchall()]
        if "fuente" not in cols_precios:
            conn.execute("ALTER TABLE precios ADD COLUMN fuente TEXT NOT NULL DEFAULT 'real'")

        cols_recetas = [r["name"] for r in conn.execute("PRAGMA table_info(recetas)").fetchall()]
        if "temporada" not in cols_recetas:
            conn.execute("ALTER TABLE recetas ADD COLUMN temporada TEXT NOT NULL DEFAULT 'todo'")

        defaults_dieta = {
            "comidas_activas": json.dumps(["almuerzo", "merienda", "cena"]),
            "ventana_ayuno": "21:00 a 13:00 (alimentación 13:00 - 21:00)",
            "min_dias_legumbres": "2",
            "min_comidas_baja_energia": "3",
            "peso_kg": "70",
            "estatura_cm": "170",
            "edad": "25",
            "sexo": "masculino",
            "actividad": "sedentario",
            "objetivo": "mantencion",
            "pais": "Chile",
            "ciudad": "",
            "epoca": "auto",
            "moneda": "CLP",
        }
        for k, v in defaults_dieta.items():
            conn.execute("INSERT OR IGNORE INTO config_dieta (clave, valor) VALUES (?, ?)", (k, v))

        # Insertar nuevas recetas base sin pisar ni resucitar las que el usuario eliminó
        bloqueadas = {
            row["valor"]
            for row in conn.execute("SELECT valor FROM preferencias WHERE tipo = 'bloqueado'").fetchall()
        }
        existentes_rec = {
            row["nombre"].strip().lower()
            for row in conn.execute("SELECT nombre FROM recetas").fetchall()
        }
        for r in RECETAS_INICIALES:
            clave_bloq = f"receta:{r['nombre'].strip().lower()}"
            if clave_bloq in bloqueadas or r["nombre"].strip().lower() in existentes_rec:
                continue
            conn.execute(
                """
                INSERT INTO recetas
                (nombre, tipo_comida, energia, kcal, proteina_g, carbo_g, grasa_g, ingredientes_json, pasos)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["nombre"],
                    r["tipo_comida"],
                    r["energia"],
                    r["kcal"],
                    r["proteina_g"],
                    r["carbo_g"],
                    r["grasa_g"],
                    json.dumps(r["ingredientes"], ensure_ascii=False),
                    r["pasos"],
                ),
            )

        _sanear_datos_existentes(conn)


def _sanear_datos_existentes(conn: sqlite3.Connection) -> None:
    """
    Limpia silenciosamente datos sucios heredados en sistema.db:
    - Quita '(kg)', '(l)', '(unidad)' y tildes en precios y despensa resolviendo colisiones.
    - Repara las recetas antiguas que prometían palta sin incluirla en ingredientes.
    """
    # 1. Sanear tabla precios
    filas_p = conn.execute("SELECT * FROM precios ORDER BY id").fetchall()
    for row in filas_p:
        nom_orig = row["ingrediente"]
        nom_limpio = normalizar_ingrediente(nom_orig)
        if not nom_limpio:
            conn.execute("DELETE FROM precios WHERE id = ?", (row["id"],))
            continue
        if nom_limpio == nom_orig:
            continue

        existente = conn.execute("SELECT * FROM precios WHERE ingrediente = ?", (nom_limpio,)).fetchone()
        if not existente:
            conn.execute("UPDATE precios SET ingrediente = ? WHERE id = ?", (nom_limpio, row["id"]))
        else:
            # Si la fila sucia era 'real' y la limpia no, promover la real; si no, descartar la sucia
            if row["fuente"] == "real" and existente["fuente"] != "real":
                conn.execute(
                    """
                    UPDATE precios
                    SET precio_total = ?, cantidad_envase = ?, unidad = ?, fecha_actualizacion = ?, fuente = ?
                    WHERE id = ?
                    """,
                    (
                        row["precio_total"],
                        row["cantidad_envase"],
                        row["unidad"],
                        row["fecha_actualizacion"],
                        row["fuente"],
                        existente["id"],
                    ),
                )
            conn.execute("DELETE FROM precios WHERE id = ?", (row["id"],))

    # 2. Sanear tabla despensa
    filas_d = conn.execute("SELECT * FROM despensa ORDER BY id").fetchall()
    for row in filas_d:
        nom_orig = row["ingrediente"]
        nom_limpio = normalizar_ingrediente(nom_orig)
        if not nom_limpio:
            conn.execute("DELETE FROM despensa WHERE id = ?", (row["id"],))
            continue
        if nom_limpio == nom_orig:
            continue

        existente = conn.execute("SELECT * FROM despensa WHERE ingrediente = ?", (nom_limpio,)).fetchone()
        if not existente:
            conn.execute("UPDATE despensa SET ingrediente = ? WHERE id = ?", (nom_limpio, row["id"]))
        else:
            # Conservar el registro con fecha más reciente
            if (row["ultima_actualizacion"] or "") > (existente["ultima_actualizacion"] or ""):
                conn.execute(
                    "UPDATE despensa SET cantidad = ?, unidad = ?, ultima_actualizacion = ? WHERE id = ?",
                    (row["cantidad"], row["unidad"], row["ultima_actualizacion"], existente["id"]),
                )
            conn.execute("DELETE FROM despensa WHERE id = ?", (row["id"],))

    # 3. Reparar recetas antiguas inconsistentes con palta
    rec_arroz = conn.execute(
        "SELECT id, ingredientes_json FROM recetas WHERE nombre = ?",
        ("Arroz con huevo revuelto, tomate y palta (Baja energía)",),
    ).fetchone()
    if rec_arroz:
        ings = json.loads(rec_arroz["ingredientes_json"])
        if not any(normalizar_ingrediente(i["ingrediente"]) == "palta" for i in ings):
            ings.append({"ingrediente": "palta", "cantidad": 60, "unidad": "g"})
            conn.execute(
                """
                UPDATE recetas
                SET kcal = 670, proteina_g = 23, carbo_g = 81, grasa_g = 29,
                    ingredientes_json = ?,
                    pasos = 'Usa arroz cocido (o hazlo rápido), revuelve 2 huevos con tomate picado en sartén y sirve con láminas de palta en 10 minutos.'
                WHERE id = ?
                """,
                (json.dumps(ings, ensure_ascii=False), rec_arroz["id"]),
            )

    rec_pan_old = conn.execute(
        "SELECT id FROM recetas WHERE nombre = ?", ("Pan con palta o queso y 2 huevos",)
    ).fetchone()
    if rec_pan_old:
        rec_pan_new = conn.execute(
            "SELECT id FROM recetas WHERE nombre = ?", ("Pan con queso y 2 huevos",)
        ).fetchone()
        if rec_pan_new:
            conn.execute("DELETE FROM recetas WHERE id = ?", (rec_pan_old["id"],))
        else:
            conn.execute(
                "UPDATE recetas SET nombre = ? WHERE id = ?",
                ("Pan con queso y 2 huevos", rec_pan_old["id"]),
            )


def obtener_config_dieta(db_path: Path = DB_PATH) -> dict:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT clave, valor FROM config_dieta").fetchall()
        cfg = {r["clave"]: r["valor"] for r in rows}
    cfg["comidas_activas"] = json.loads(cfg.get("comidas_activas", '["almuerzo", "merienda", "cena"]'))
    return cfg


def guardar_config_dieta(comidas_activas: list[str], ventana_ayuno: str, db_path: Path = DB_PATH) -> None:
    validas = [c for c in comidas_activas if c in COMIDAS_POSIBLES]
    if not validas:
        raise ValueError("Debes dejar al menos 1 comida activa al día.")
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO config_dieta (clave, valor) VALUES ('comidas_activas', ?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
            (json.dumps(validas),),
        )
        conn.execute(
            "INSERT INTO config_dieta (clave, valor) VALUES ('ventana_ayuno', ?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
            (ventana_ayuno.strip(),),
        )


def guardar_perfil_fisico(
    peso_kg: float,
    estatura_cm: float,
    edad: int,
    sexo: str,
    actividad: str,
    objetivo: str,
    db_path: Path = DB_PATH,
) -> dict:
    peso = float(peso_kg)
    est = float(estatura_cm)
    ed = int(edad)
    if peso <= 20 or peso > 300:
        raise ValueError("Ingresa un peso válido en kg (ej: 75).")
    if est <= 100 or est > 250:
        raise ValueError("Ingresa una estatura válida en cm (ej: 175).")
    if ed < 14 or ed > 110:
        raise ValueError("Ingresa una edad válida.")
    if sexo not in SEXOS_VALIDOS:
        raise ValueError(f"Sexo inválido. Usa: {SEXOS_VALIDOS}")
    if actividad not in ACTIVIDADES_VALIDAS:
        raise ValueError(f"Actividad inválida. Usa: {ACTIVIDADES_VALIDAS}")
    if objetivo not in OBJETIVOS_VALIDOS:
        raise ValueError(f"Objetivo inválido. Usa: {OBJETIVOS_VALIDOS}")

    pares = {
        "peso_kg": str(round(peso, 1)),
        "estatura_cm": str(round(est, 1)),
        "edad": str(ed),
        "sexo": sexo,
        "actividad": actividad,
        "objetivo": objetivo,
    }
    with get_connection(db_path) as conn:
        for k, v in pares.items():
            conn.execute(
                "INSERT INTO config_dieta (clave, valor) VALUES (?, ?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
                (k, v),
            )
    return calcular_requerimientos_nutricionales(db_path)


def calcular_requerimientos_nutricionales(db_path: Path = DB_PATH) -> dict:
    """Calcula TMB (Mifflin-St Jeor), mantención y metas completas de calorías, proteína, grasa y carbohidratos."""
    cfg = obtener_config_dieta(db_path)
    peso = float(cfg.get("peso_kg", 70))
    estatura = float(cfg.get("estatura_cm", 170))
    edad = int(float(cfg.get("edad", 25)))
    sexo = cfg.get("sexo", "masculino")
    actividad = cfg.get("actividad", "sedentario")
    objetivo = cfg.get("objetivo", "mantencion")

    if sexo == "femenino":
        tmb = 10.0 * peso + 6.25 * estatura - 5.0 * edad - 161.0
    else:
        tmb = 10.0 * peso + 6.25 * estatura - 5.0 * edad + 5.0

    factor = FACTORES_ACTIVIDAD.get(actividad, 1.2)
    get_mantencion = int(round(tmb * factor))
    ajuste = AJUSTE_KCAL_OBJETIVO.get(objetivo, 0)
    kcal_objetivo = max(1200, get_mantencion + ajuste)
    proteina_obj = int(round(peso * PROTEINA_POR_KG.get(objetivo, 1.4)))
    grasa_obj = int(round(peso * GRASA_POR_KG.get(objetivo, 0.85)))
    # Acotar grasa entre 20% y 32% de calorías
    grasa_obj = max(int((kcal_objetivo * 0.20) // 9), min(grasa_obj, int((kcal_objetivo * 0.32) // 9)))
    kcal_restantes = max(120, kcal_objetivo - (proteina_obj * 4) - (grasa_obj * 9))
    carbo_obj = int(round(kcal_restantes / 4.0))

    return {
        "peso_kg": peso,
        "estatura_cm": estatura,
        "edad": edad,
        "sexo": sexo,
        "actividad": actividad,
        "objetivo": objetivo,
        "tmb": int(round(tmb)),
        "get_mantencion": get_mantencion,
        "kcal_objetivo": kcal_objetivo,
        "proteina_objetivo_g": proteina_obj,
        "carbo_objetivo_g": carbo_obj,
        "grasa_objetivo_g": grasa_obj,
    }


def guardar_zona_precios(pais: str, ciudad: str, epoca: str, moneda: str = "CLP", db_path: Path = DB_PATH) -> dict:
    pais_s = pais.strip() or "Chile"
    ciudad_s = ciudad.strip()
    epoca_s = epoca.strip().lower()
    if epoca_s not in EPOCAS_VALIDAS:
        raise ValueError(f"Época inválida. Usa: {EPOCAS_VALIDAS}")
    moneda_s = (moneda.strip().upper() or "CLP")[:6]

    pares = {
        "pais": pais_s,
        "ciudad": ciudad_s,
        "epoca": epoca_s,
        "moneda": moneda_s,
    }
    with get_connection(db_path) as conn:
        for k, v in pares.items():
            conn.execute(
                "INSERT INTO config_dieta (clave, valor) VALUES (?, ?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
                (k, v),
            )
    return obtener_zona_precios(db_path=db_path)


def obtener_zona_precios(hoy: date | None = None, db_path: Path = DB_PATH) -> dict:
    cfg = obtener_config_dieta(db_path)
    pais = cfg.get("pais", "Chile")
    ciudad = cfg.get("ciudad", "")
    epoca_cfg = cfg.get("epoca", "auto")
    moneda = cfg.get("moneda", "CLP")
    epoca_resuelta = resolver_epoca(pais, epoca_cfg, hoy)
    return {
        "pais": pais,
        "ciudad": ciudad,
        "epoca_cfg": epoca_cfg,
        "epoca_resuelta": epoca_resuelta,
        "moneda": moneda,
    }


def _normalizar_lista_ingredientes(ingredientes: list[dict]) -> list[dict]:
    limpios = []
    for item in ingredientes:
        nom = normalizar_ingrediente(item.get("ingrediente", ""))
        if not nom:
            continue
        cant = float(item.get("cantidad", 0))
        if cant <= 0:
            raise ValueError(f"La cantidad de '{nom}' debe ser mayor a 0.")
        u = str(item.get("unidad", "g")).strip()
        if u not in UNIDADES_VALIDAS:
            raise ValueError(f"Unidad inválida '{u}' en '{nom}'. Usa: {UNIDADES_VALIDAS}")
        limpios.append({"ingrediente": nom, "cantidad": round(cant, 2), "unidad": u})
    if not limpios:
        raise ValueError("La receta debe tener al menos 1 ingrediente válido.")
    return limpios


def agregar_receta(
    nombre: str,
    tipo_comida: str,
    energia: str,
    kcal: int,
    proteina_g: int,
    carbo_g: int,
    grasa_g: int,
    ingredientes: list[dict],
    pasos: str,
    respetar_bloqueada: bool = False,
    sobrescribir: bool = True,
    db_path: Path = DB_PATH,
    temporada: str | None = None,
) -> int:
    nom = nombre.strip()
    if not nom:
        raise ValueError("El nombre de la receta no puede estar vacío.")
    tipo = tipo_comida.strip().lower()
    if tipo not in COMIDAS_POSIBLES:
        raise ValueError(f"Tipo de comida inválido '{tipo}'. Usa: {COMIDAS_POSIBLES}")
    en = energia.strip().lower()
    if en not in ("baja", "normal"):
        en = "normal"
    ings_limpios = _normalizar_lista_ingredientes(ingredientes)
    pasos_s = pasos.strip() or "Preparar combinando los ingredientes."
    clave_bloq = f"receta:{nom.lower()}"

    with get_connection(db_path) as conn:
        if respetar_bloqueada:
            bloq = conn.execute(
                "SELECT 1 FROM preferencias WHERE tipo = 'bloqueado' AND valor = ?", (clave_bloq,)
            ).fetchone()
            if bloq:
                return 0
        else:
            conn.execute(
                "DELETE FROM preferencias WHERE tipo = 'bloqueado' AND valor = ?", (clave_bloq,)
            )

        existente = conn.execute("SELECT id FROM recetas WHERE nombre = ?", (nom,)).fetchone()
        if existente:
            if not sobrescribir:
                return int(existente["id"])
            conn.execute(
                """
                UPDATE recetas
                SET tipo_comida = ?, energia = ?, kcal = ?, proteina_g = ?, carbo_g = ?, grasa_g = ?,
                    ingredientes_json = ?, pasos = ?
                WHERE id = ?
                """,
                (
                    tipo, en, int(kcal), int(proteina_g), int(carbo_g), int(grasa_g),
                    json.dumps(ings_limpios, ensure_ascii=False), pasos_s, existente["id"],
                ),
            )
            return int(existente["id"])

        temp_val = (temporada or "").strip().lower()
        if temp_val not in ESTACIONES_VALIDAS:
            temp_val = inferir_temporada_receta(nom, ings_limpios)
        cur = conn.execute(
            """
            INSERT INTO recetas (nombre, tipo_comida, energia, kcal, proteina_g, carbo_g, grasa_g, ingredientes_json, pasos, temporada)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                nom, tipo, en, int(kcal), int(proteina_g), int(carbo_g), int(grasa_g),
                json.dumps(ings_limpios, ensure_ascii=False), pasos_s, temp_val,
            ),
        )
        return cur.lastrowid


def actualizar_receta(
    receta_id: int,
    nombre: str,
    tipo_comida: str,
    energia: str,
    kcal: int,
    proteina_g: int,
    carbo_g: int,
    grasa_g: int,
    ingredientes: list[dict],
    pasos: str,
    db_path: Path = DB_PATH,
) -> None:
    nom = nombre.strip()
    if not nom:
        raise ValueError("El nombre de la receta no puede estar vacío.")
    tipo = tipo_comida.strip().lower()
    if tipo not in COMIDAS_POSIBLES:
        raise ValueError(f"Tipo de comida inválido '{tipo}'. Usa: {COMIDAS_POSIBLES}")
    en = energia.strip().lower()
    if en not in ("baja", "normal"):
        en = "normal"
    ings_limpios = _normalizar_lista_ingredientes(ingredientes)
    pasos_s = pasos.strip() or "Preparar combinando los ingredientes."

    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE recetas
            SET nombre = ?, tipo_comida = ?, energia = ?, kcal = ?, proteina_g = ?, carbo_g = ?, grasa_g = ?,
                ingredientes_json = ?, pasos = ?
            WHERE id = ?
            """,
            (
                nom, tipo, en, int(kcal), int(proteina_g), int(carbo_g), int(grasa_g),
                json.dumps(ings_limpios, ensure_ascii=False), pasos_s, int(receta_id),
            ),
        )


def eliminar_recetas(receta_ids: list[int], db_path: Path = DB_PATH) -> int:
    """Elimina múltiples recetas en una sola transacción y las bloquea para que no resuciten al reiniciar."""
    ids = [int(i) for i in receta_ids]
    if not ids:
        return 0
    placeholders = ",".join("?" for _ in ids)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT id, nombre FROM recetas WHERE id IN ({placeholders})", ids
        ).fetchall()
        if not rows:
            return 0
        conn.execute(f"DELETE FROM recetas WHERE id IN ({placeholders})", ids)
        conn.executemany(
            "INSERT OR IGNORE INTO preferencias (tipo, valor) VALUES ('bloqueado', ?)",
            [(f"receta:{r['nombre'].strip().lower()}",) for r in rows],
        )
        return len(rows)


def eliminar_receta(receta_id: int, db_path: Path = DB_PATH) -> bool:
    """Elimina una receta y la registra como bloqueada para que los defaults/mods no la resuciten al reiniciar."""
    return eliminar_recetas([receta_id], db_path=db_path) > 0


def obtener_ingredientes_conocidos(db_path: Path = DB_PATH) -> list[str]:
    """Devuelve lista ordenada de ingredientes normalizados desde recetas, despensa, precios y puente de pesos."""
    conocidos: set[str] = set(PESO_POR_UNIDAD.keys()) | set(INGREDIENTES_A_GRANEL) | set(INGREDIENTES_ENVASADOS)
    with get_connection(db_path) as conn:
        for r in conn.execute("SELECT ingrediente FROM despensa").fetchall():
            n = normalizar_ingrediente(r["ingrediente"])
            if n:
                conocidos.add(n)
        for r in conn.execute("SELECT ingrediente FROM precios").fetchall():
            n = normalizar_ingrediente(r["ingrediente"])
            if n:
                conocidos.add(n)
        for r in conn.execute("SELECT ingredientes_json FROM recetas").fetchall():
            for it in json.loads(r["ingredientes_json"]):
                n = normalizar_ingrediente(it.get("ingrediente", ""))
                if n:
                    conocidos.add(n)
    return sorted(conocidos)


def exportar_recetas_lista(db_path: Path = DB_PATH) -> list[dict]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM recetas ORDER BY tipo_comida, nombre").fetchall()
    return [
        {
            "nombre": r["nombre"],
            "tipo_comida": r["tipo_comida"],
            "energia": r["energia"],
            "kcal": r["kcal"],
            "proteina_g": r["proteina_g"],
            "carbo_g": r["carbo_g"],
            "grasa_g": r["grasa_g"],
            "ingredientes": json.loads(r["ingredientes_json"]),
            "pasos": r["pasos"],
        }
        for r in rows
    ]


def crear_cuenta(
    nombre: str,
    tipo: str,
    saldo_inicial: int,
    db_path: Path = DB_PATH,
    condicion: str | None = None,
    json_path: Path = CONDICIONES_JSON_PATH,
) -> int:
    cat_cond = cargar_catalogo_condiciones(json_path)
    cond_key = (condicion or tipo or "libre").strip().lower()
    if cond_key not in cat_cond["condiciones"]:
        cond_key = "solo_comida" if tipo == "solo_comida" else "libre"
    tipo_db = "solo_comida" if (tipo == "solo_comida" or cat_cond["condiciones"][cond_key].get("es_desembolso_alimentario")) else "libre"
    if tipo in ("libre", "solo_comida"):
        tipo_db = tipo
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO cuentas (nombre, tipo, saldo) VALUES (?, ?, ?)",
            (nombre.strip(), tipo_db, int(saldo_inicial)),
        )
        if condicion:
            try:
                asignar_condicion_cuenta(nombre.strip(), cond_key, json_path=json_path)
            except Exception:
                pass
        return cur.lastrowid


def eliminar_cuentas(nombres: list[str], db_path: Path = DB_PATH, json_path: Path = CONDICIONES_JSON_PATH) -> int:
    """
    Elimina una o más cuentas por nombre.
    Si la cuenta tiene gastos, ingresos o abonos asociados, rechaza la operación para evitar
    dejar movimientos huérfanos o alterar saldos en silencio.
    """
    limpios = [str(n).strip() for n in nombres if str(n).strip()]
    if not limpios:
        return 0
    borradas = 0
    with get_connection(db_path) as conn:
        tablas_mov = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for nom in limpios:
            cta = conn.execute("SELECT id, nombre FROM cuentas WHERE LOWER(nombre) = LOWER(?)", (nom,)).fetchone()
            if not cta:
                continue
            cid = int(cta["id"])
            tiene_gastos = conn.execute("SELECT 1 FROM gastos WHERE cuenta_id = ? LIMIT 1", (cid,)).fetchone()
            if tiene_gastos:
                raise ValueError(
                    f"No se puede eliminar '{cta['nombre']}' porque tiene gastos registrados. "
                    "Elimina o mueve primero sus movimientos."
                )
            if "ingresos" in tablas_mov:
                if conn.execute("SELECT 1 FROM ingresos WHERE cuenta_id = ? LIMIT 1", (cid,)).fetchone():
                    raise ValueError(
                        f"No se puede eliminar '{cta['nombre']}' porque tiene ingresos registrados."
                    )
            if "abonos_recurrentes" in tablas_mov:
                if conn.execute("SELECT 1 FROM abonos_recurrentes WHERE cuenta_id = ? LIMIT 1", (cid,)).fetchone():
                    raise ValueError(
                        f"No se puede eliminar '{cta['nombre']}' porque tiene abonos recurrentes asociados."
                    )
            if "transferencias" in tablas_mov:
                if conn.execute(
                    "SELECT 1 FROM transferencias WHERE cuenta_origen_id = ? OR cuenta_destino_id = ? LIMIT 1",
                    (cid, cid),
                ).fetchone():
                    raise ValueError(
                        f"No se puede eliminar '{cta['nombre']}' porque tiene transferencias registradas."
                    )
            conn.execute("DELETE FROM cuentas WHERE id = ?", (cid,))
            borradas += 1

    # Limpiar regla override en JSON si existía
    if borradas > 0 and json_path.exists():
        try:
            cat = cargar_catalogo_condiciones(json_path)
            reglas = cat.get("cuentas_reglas") or {}
            for nom in limpios:
                reglas.pop(nom.lower(), None)
            guardar_catalogo_condiciones(cat, json_path)
        except Exception:
            pass
    return borradas


def eliminar_cuenta(nombre: str, db_path: Path = DB_PATH, json_path: Path = CONDICIONES_JSON_PATH) -> int:
    return eliminar_cuentas([nombre], db_path=db_path, json_path=json_path)


def registrar_gasto(
    cuenta_id: int,
    categoria: str,
    monto: int,
    descripcion: str = "",
    fecha: str | None = None,
    db_path: Path = DB_PATH,
    canal: str = "todos",
    sellos_negras: int | None = None,
) -> int:
    fecha_str = fecha or date.today().isoformat()
    monto = int(monto)
    cat = categoria.strip().lower()
    if not cat:
        raise ValueError("La categoría no puede estar vacía.")
    with get_connection(db_path) as conn:
        cuenta = conn.execute("SELECT tipo, saldo FROM cuentas WHERE id = ?", (cuenta_id,)).fetchone()
        if not cuenta:
            raise ValueError(f"No existe la cuenta con id={cuenta_id}")
        cta_row = conn.execute("SELECT nombre, tipo FROM cuentas WHERE id = ?", (cuenta_id,)).fetchone()
        ok_cond, mot_cond = permite_gasto_en_cuenta(
            cta_row["nombre"] if cta_row else "",
            cuenta["tipo"],
            cat,
            canal=canal,                   # ahora se valida el canal real del gasto
            sellos_negras=sellos_negras,   # y el límite de sellos, si se informa
        )
        if not ok_cond:
            raise ValueError(mot_cond)

        cur = conn.execute(
            "INSERT INTO gastos (fecha, cuenta_id, categoria, monto, descripcion) VALUES (?, ?, ?, ?, ?)",
            (fecha_str, cuenta_id, cat, monto, descripcion.strip()),
        )
        conn.execute("UPDATE cuentas SET saldo = saldo - ? WHERE id = ?", (monto, cuenta_id))
        return cur.lastrowid


def eliminar_gastos(gasto_ids: list[int], db_path: Path = DB_PATH) -> int:
    """Elimina múltiples gastos en una sola transacción y devuelve el saldo acumulado a cada cuenta."""
    ids = [int(i) for i in gasto_ids]
    if not ids:
        return 0
    placeholders = ",".join("?" for _ in ids)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT id, cuenta_id, monto FROM gastos WHERE id IN ({placeholders})", ids
        ).fetchall()
        if not rows:
            return 0
        devoluciones: dict[int, int] = {}
        for r in rows:
            cid = int(r["cuenta_id"])
            devoluciones[cid] = devoluciones.get(cid, 0) + int(r["monto"])
        for cid, total in devoluciones.items():
            conn.execute("UPDATE cuentas SET saldo = saldo + ? WHERE id = ?", (total, cid))
        conn.execute(f"DELETE FROM gastos WHERE id IN ({placeholders})", ids)
        return len(rows)


def eliminar_gasto(gasto_id: int, db_path: Path = DB_PATH) -> None:
    eliminar_gastos([gasto_id], db_path=db_path)


def definir_reserva(categoria: str, monto_mensual: int, db_path: Path = DB_PATH) -> None:
    cat = categoria.strip().lower()
    if not cat or cat == "comida":
        raise ValueError("Ingresa una categoría válida (distinta de 'comida').")
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO reservas_mensuales (categoria, monto_mensual)
            VALUES (?, ?)
            ON CONFLICT(categoria) DO UPDATE SET monto_mensual = excluded.monto_mensual
            """,
            (cat, int(monto_mensual)),
        )


def eliminar_reservas(categorias: list[str], db_path: Path = DB_PATH) -> int:
    cats = [c.strip().lower() for c in categorias if str(c).strip()]
    if not cats:
        return 0
    placeholders = ",".join("?" for _ in cats)
    with get_connection(db_path) as conn:
        cur = conn.execute(f"DELETE FROM reservas_mensuales WHERE categoria IN ({placeholders})", cats)
        return cur.rowcount


def eliminar_reserva(categoria: str, db_path: Path = DB_PATH) -> None:
    eliminar_reservas([categoria], db_path=db_path)


def obtener_estado_compromisos(hoy: date | None = None, db_path: Path = DB_PATH) -> list[dict]:
    hoy = hoy or date.today()
    inicio_mes = hoy.replace(day=1).isoformat()
    with get_connection(db_path) as conn:
        reservas = conn.execute("SELECT categoria, monto_mensual FROM reservas_mensuales ORDER BY categoria").fetchall()
        resultado = []
        for r in reservas:
            cat = r["categoria"]
            comprometido = r["monto_mensual"]
            pagado_gastos = conn.execute(
                "SELECT COALESCE(SUM(monto), 0) AS total FROM gastos WHERE categoria = ? AND fecha >= ?",
                (cat, inicio_mes),
            ).fetchone()["total"]
            clave_ext = f"pago_externo:{hoy.strftime('%Y-%m')}:{cat}"
            row_ext = conn.execute(
                "SELECT valor FROM config_dieta WHERE clave = ?", (clave_ext,)
            ).fetchone()
            pagado_ext = int(float(row_ext["valor"])) if (row_ext and row_ext["valor"]) else 0
            pagado = int(pagado_gastos) + pagado_ext
            pendiente = max(0, comprometido - pagado)
            estado = "PAGADO" if pendiente == 0 else ("PARCIAL" if pagado > 0 else "PENDIENTE")
            resultado.append(
                {
                    "categoria": cat,
                    "monto_mensual": comprometido,
                    "pagado_mes": pagado,
                    "pendiente_mes": pendiente,
                    "estado": estado,
                }
            )
    return resultado


def pagar_compromiso_mensual(
    categoria: str,
    cuenta_id: int | None = None,
    hoy: date | None = None,
    db_path: Path = DB_PATH,
    descontar_saldo: bool = True,
) -> int:
    hoy = hoy or date.today()
    estados = obtener_estado_compromisos(hoy, db_path)
    objetivo = next((e for e in estados if e["categoria"] == categoria.strip().lower()), None)
    if not objetivo:
        raise ValueError(f"No existe el compromiso '{categoria}'.")
    if objetivo["pendiente_mes"] <= 0:
        raise ValueError(f"'{categoria}' ya está 100% pagado este mes.")
    if not descontar_saldo or cuenta_id is None:
        # Registrar un gasto informativo de $1? No: usar una tabla ligera o registro marcado
        # para que obtener_estado_compromisos() lo cuente como cubierto sin tocar cuentas.saldo.
        # Para no alterar la suma de gastos reales ni tocar cuentas, insertamos en gastos
        # con cuenta_id=None? La FK exige cuenta_id NOT NULL. Usamos una marca en config_dieta
        # por período 'AAAA-MM' para pagos externos sin descontar saldo.
        clave_ext = f"pago_externo:{hoy.strftime('%Y-%m')}:{objetivo['categoria']}"
        with get_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO config_dieta (clave, valor) VALUES (?, ?) "
                "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
                (clave_ext, str(int(objetivo["pendiente_mes"]))),
            )
        return 0
    return registrar_gasto(
        cuenta_id=cuenta_id,
        categoria=objetivo["categoria"],
        monto=objetivo["pendiente_mes"],
        descripcion=f"Pago mensual: {objetivo['categoria']}",
        fecha=hoy.isoformat(),
        db_path=db_path,
    )


def obtener_comparativa_mensual(hoy: date | None = None, db_path: Path = DB_PATH) -> dict:
    hoy = hoy or date.today()
    inicio_actual = hoy.replace(day=1)
    fin_anterior = inicio_actual.fromordinal(inicio_actual.toordinal() - 1)
    inicio_anterior = fin_anterior.replace(day=1)

    with get_connection(db_path) as conn:
        rows_act = conn.execute(
            "SELECT categoria, COALESCE(SUM(monto), 0) AS total FROM gastos WHERE fecha >= ? GROUP BY categoria",
            (inicio_actual.isoformat(),),
        ).fetchall()
        rows_ant = conn.execute(
            "SELECT categoria, COALESCE(SUM(monto), 0) AS total FROM gastos WHERE fecha >= ? AND fecha <= ? GROUP BY categoria",
            (inicio_anterior.isoformat(), fin_anterior.isoformat()),
        ).fetchall()

    map_act = {r["categoria"]: r["total"] for r in rows_act}
    map_ant = {r["categoria"]: r["total"] for r in rows_ant}
    categorias = sorted(set(map_act.keys()) | set(map_ant.keys()))

    return {
        "mes_actual_label": inicio_actual.strftime("%Y-%m"),
        "mes_anterior_label": inicio_anterior.strftime("%Y-%m"),
        "categorias": categorias,
        "actual": [map_act.get(c, 0) for c in categorias],
        "anterior": [map_ant.get(c, 0) for c in categorias],
        "total_actual": sum(map_act.values()),
        "total_anterior": sum(map_ant.values()),
    }


def fijar_stock(ingrediente: str, cantidad: float, unidad: str, db_path: Path = DB_PATH) -> None:
    nom = normalizar_ingrediente(ingrediente)
    if not nom:
        raise ValueError("Ingresa un nombre de ingrediente válido.")
    ahora = datetime.now().isoformat(timespec="seconds")
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO despensa (ingrediente, cantidad, unidad, ultima_actualizacion)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(ingrediente) DO UPDATE SET
                cantidad = excluded.cantidad,
                unidad = excluded.unidad,
                ultima_actualizacion = excluded.ultima_actualizacion
            """,
            (nom, float(cantidad), unidad.strip(), ahora),
        )


def eliminar_stocks(ingredientes: list[str], db_path: Path = DB_PATH) -> int:
    claves = set()
    for ing in ingredientes:
        s = str(ing).strip().lower()
        if s:
            claves.add(s)
        n = normalizar_ingrediente(ing)
        if n:
            claves.add(n)
    if not claves:
        return 0
    lista = list(claves)
    placeholders = ",".join("?" for _ in lista)
    with get_connection(db_path) as conn:
        cur = conn.execute(f"DELETE FROM despensa WHERE ingrediente IN ({placeholders})", lista)
        return cur.rowcount


def eliminar_stock(ingrediente: str, db_path: Path = DB_PATH) -> None:
    eliminar_stocks([ingrediente], db_path=db_path)


def registrar_precio(
    ingrediente: str,
    precio_total: int,
    cantidad_envase: float,
    unidad: str,
    fuente: str = "real",
    respetar_real: bool = False,
    db_path: Path = DB_PATH,
) -> bool:
    ahora = date.today().isoformat()
    nom = normalizar_ingrediente(ingrediente)
    if not nom:
        raise ValueError("Ingresa un nombre de ingrediente válido.")
    with get_connection(db_path) as conn:
        if respetar_real:
            existente = conn.execute("SELECT fuente FROM precios WHERE ingrediente = ?", (nom,)).fetchone()
            if existente and existente["fuente"] == "real":
                return False
        fuente_s = fuente.strip()
        u_s = unidad.strip()
        conn.execute(
            """
            INSERT INTO precios (ingrediente, precio_total, cantidad_envase, unidad, fecha_actualizacion, fuente)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(ingrediente) DO UPDATE SET
                precio_total = excluded.precio_total,
                cantidad_envase = excluded.cantidad_envase,
                unidad = excluded.unidad,
                fecha_actualizacion = excluded.fecha_actualizacion,
                fuente = excluded.fuente
            """,
            (nom, int(precio_total), float(cantidad_envase), u_s, ahora, fuente_s),
        )
        canal_det = clasificar_canal_fuente(fuente_s, nom, u_s, float(cantidad_envase))
        if canal_det in ("supermercado", "feria", "carniceria", "panaderia", "granel"):
            conn.execute(
                """
                INSERT INTO precios_canal (ingrediente, canal, precio_total, cantidad_envase, unidad, fecha_actualizacion, fuente)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ingrediente, canal) DO UPDATE SET
                    precio_total = excluded.precio_total,
                    cantidad_envase = excluded.cantidad_envase,
                    unidad = excluded.unidad,
                    fecha_actualizacion = excluded.fecha_actualizacion,
                    fuente = excluded.fuente
                """,
                (nom, canal_det, int(precio_total), float(cantidad_envase), u_s, ahora, fuente_s),
            )
        return True


def obtener_ingredientes_sin_precio(db_path: Path = DB_PATH) -> list[tuple[str, str]]:
    with get_connection(db_path) as conn:
        recetas = conn.execute("SELECT ingredientes_json FROM recetas").fetchall()
        con_precio = {normalizar_ingrediente(r["ingrediente"]) for r in conn.execute("SELECT ingrediente FROM precios").fetchall()}

    faltantes = {}
    for row in recetas:
        for item in json.loads(row["ingredientes_json"]):
            nom = normalizar_ingrediente(item["ingrediente"])
            if nom in con_precio or nom in faltantes:
                continue
            u = item["unidad"]
            if u == "g":
                u_sug = "kg"
            elif u == "ml":
                u_sug = "L"
            else:
                u_sug = u
            faltantes[nom] = u_sug
    return sorted(faltantes.items())


def cargar_contexto_costos(
    db_path: Path = DB_PATH,
) -> tuple[dict[str, dict], dict[str, dict], dict[str, dict[str, dict]]]:
    """
    Carga despensa activa (>0), precios base y precios por canal ('precios_canal') en memoria.
    """
    stock_map: dict[str, dict] = {}
    precios_map: dict[str, dict] = {}
    canales_map: dict[str, dict[str, dict]] = {}

    with get_connection(db_path) as conn:
        for r in conn.execute("SELECT ingrediente, cantidad, unidad FROM despensa WHERE cantidad > 0").fetchall():
            nom = normalizar_ingrediente(r["ingrediente"])
            if nom:
                stock_map[nom] = {
                    "cantidad": float(r["cantidad"]),
                    "unidad": str(r["unidad"]).strip(),
                }
        for r in conn.execute("SELECT ingrediente, precio_total, cantidad_envase, unidad, fuente FROM precios").fetchall():
            nom = normalizar_ingrediente(r["ingrediente"])
            if nom:
                fuente_s = str(r["fuente"]).strip()
                u_s = str(r["unidad"]).strip()
                cant_e = float(r["cantidad_envase"])
                pr_obj = {
                    "precio_total": int(r["precio_total"]),
                    "cantidad_envase": cant_e,
                    "unidad": u_s,
                    "fuente": fuente_s,
                    "canal": clasificar_canal_fuente(fuente_s, nom, u_s, cant_e),
                }
                precios_map[nom] = pr_obj
                can = pr_obj["canal"]
                if can in ("supermercado", "feria", "carniceria", "panaderia", "granel"):
                    canales_map.setdefault(nom, {})[can] = dict(pr_obj)

        for r in conn.execute(
            "SELECT ingrediente, canal, precio_total, cantidad_envase, unidad, fuente FROM precios_canal"
        ).fetchall():
            nom = normalizar_ingrediente(r["ingrediente"])
            can = normalizar_ingrediente(r["canal"])
            if nom and can:
                canales_map.setdefault(nom, {})[can] = {
                    "precio_total": int(r["precio_total"]),
                    "cantidad_envase": float(r["cantidad_envase"]),
                    "unidad": str(r["unidad"]).strip(),
                    "fuente": str(r["fuente"]).strip(),
                    "canal": can,
                }

    return stock_map, precios_map, canales_map


def _elegir_precio_para_canal(
    nombre: str,
    req_u: str,
    precio_base: dict | None,
    canales_ing: dict[str, dict],
    preferir_canal: str | None = None,
) -> tuple[dict | None, float | None, bool, str]:
    """
    Selecciona precio según canal preferido ('supermercado' vs más barato):
    - Si `preferir_canal == 'supermercado'` y existe precio de supermercado convertible, lo usa.
    - Si no existe precio de supermercado para ese ingrediente, cae al precio base disponible
      y marca `requiere_no_super = True` si ese precio es de feria/carnicería/panadería/granel.
    """
    candidatos_orden: list[dict] = []
    if preferir_canal == "supermercado" and "supermercado" in canales_ing:
        candidatos_orden.append(canales_ing["supermercado"])
    if precio_base:
        candidatos_orden.append(precio_base)
    for c_alt in canales_ing.values():
        if c_alt not in candidatos_orden:
            candidatos_orden.append(c_alt)

    for pr in candidatos_orden:
        p_cant_en_req, uso_eq = convertir_cantidad_puente(
            nombre, float(pr["cantidad_envase"]), pr["unidad"], req_u
        )
        if p_cant_en_req is not None and p_cant_en_req > 0:
            canal_pr = pr.get("canal") or clasificar_canal_fuente(
                pr.get("fuente", ""), nombre, pr.get("unidad", ""), float(pr.get("cantidad_envase", 1.0))
            )
            no_super = (preferir_canal == "supermercado" and canal_pr != "supermercado")
            return pr, p_cant_en_req, uso_eq, ("no_super" if no_super else canal_pr)

    return None, None, False, "sin_precio"


def calcular_faltante_y_costo(
    requeridos: list[dict],
    db_path: Path = DB_PATH,
    stock_map: dict[str, dict] | None = None,
    precios_map: dict[str, dict] | None = None,
    canales_map: dict[str, dict[str, dict]] | None = None,
    preferir_canal: str | None = None,
) -> dict:
    """
    Cruza ingredientes requeridos contra despensa y precios reales/ODEPA (soporta canal en Enfoque 2).
    """
    if stock_map is None or precios_map is None or canales_map is None:
        st_db, pr_db, ch_db = cargar_contexto_costos(db_path=db_path)
        if stock_map is None:
            stock_map = st_db
        if precios_map is None:
            precios_map = pr_db
        if canales_map is None:
            canales_map = ch_db

    consolidados: dict[str, tuple[float, str]] = {}
    for item in requeridos:
        nombre = normalizar_ingrediente(item["ingrediente"])
        if not nombre:
            continue
        cant_n, u_n = normalizar_unidad(float(item["cantidad"]), item["unidad"])
        if nombre not in consolidados:
            consolidados[nombre] = (cant_n, u_n)
        else:
            prev_c, prev_u = consolidados[nombre]
            conv, _ = convertir_cantidad_puente(nombre, cant_n, u_n, prev_u)
            if conv is not None:
                consolidados[nombre] = (prev_c + conv, prev_u)
            else:
                clave_alt = f"{nombre}__{u_n}"
                prev_alt = consolidados.get(clave_alt, (0.0, u_n))[0]
                consolidados[clave_alt] = (prev_alt + cant_n, u_n)

    lista_compras = []
    costo_proporcional_total = 0
    costo_caja_total = 0
    costo_super_caja = 0
    costo_no_super_caja = 0
    ahorro_despensa_total = 0
    items_sin_precio = 0
    items_sin_super = 0

    for clave, (req_cant, req_u) in consolidados.items():
        nombre = clave.split("__")[0]

        stock_row = stock_map.get(nombre)
        en_stock = 0.0
        uso_eq_stock = False
        if stock_row:
            st_conv, uso_eq_stock = convertir_cantidad_puente(
                nombre, float(stock_row["cantidad"]), stock_row["unidad"], req_u
            )
            if st_conv is not None:
                en_stock = st_conv

        consumido_de_stock = min(req_cant, en_stock)
        faltante = max(0.0, round(req_cant - en_stock, 2))

        precio_base = precios_map.get(nombre)
        can_ing = canales_map.get(nombre, {})
        precio_row, p_cant_en_req, uso_eq_precio, estado_can = _elegir_precio_para_canal(
            nombre, req_u, precio_base, can_ing, preferir_canal=preferir_canal
        )

        if consumido_de_stock > 0 and precio_row and p_cant_en_req is not None and p_cant_en_req > 0:
            ahorro_despensa_total += int(round(consumido_de_stock * (precio_row["precio_total"] / p_cant_en_req)))

        if faltante <= 0:
            continue

        # Modo "más barato": elegir el candidato (precio base o cualquier canal) con MENOR
        # desembolso real en caja para esta cantidad, no el de menor precio por unidad.
        # (ej.: cajón de 180 huevos a $15.500 es más barato por unidad, pero cuesta más en caja
        # que 2 bandejas de 12 en supermercado).
        if preferir_canal is None:
            mejor_cand = None
            candidatos = ([precio_base] if precio_base else []) + list(can_ing.values())
            for cand in candidatos:
                c_cant, c_eq = convertir_cantidad_puente(
                    nombre, float(cand["cantidad_envase"]), cand["unidad"], req_u
                )
                if c_cant is None or c_cant <= 0:
                    continue
                if es_compra_envasada(nombre, cand["unidad"], cand["cantidad_envase"]):
                    costo_c = int(max(1, math.ceil(faltante / c_cant)) * cand["precio_total"])  # envases enteros
                else:
                    costo_c = int(round(faltante * (cand["precio_total"] / c_cant)))            # a granel
                if mejor_cand is None or costo_c < mejor_cand[0]:
                    mejor_cand = (costo_c, cand, c_cant, c_eq)
            if mejor_cand:
                _, precio_row, p_cant_en_req, uso_eq_precio = mejor_cand
                estado_can = "ok"

        mostrar_cant, mostrar_u = faltante, req_u
        if req_u == "g" and faltante >= 1000:
            mostrar_cant, mostrar_u = round(faltante / 1000.0, 2), "kg"
        elif req_u == "ml" and faltante >= 1000:
            mostrar_cant, mostrar_u = round(faltante / 1000.0, 2), "L"
        else:
            mostrar_cant = round(mostrar_cant, 2)

        costo_prop = None
        costo_caja = None
        fuente_item = "sin_precio"
        canal_item = "sin_precio"
        compra_caja_txt = f"{mostrar_cant} {mostrar_u}"

        if precio_row and p_cant_en_req is not None and p_cant_en_req > 0:
            fuente_item = precio_row["fuente"]
            canal_item = clasificar_canal_fuente(
                fuente_item, nombre, precio_row["unidad"], float(precio_row["cantidad_envase"])
            )
            if estado_can == "no_super":
                items_sin_super += 1
                fuente_item = f"{fuente_item} [solo {canal_item}]"
            if uso_eq_precio or uso_eq_stock:
                fuente_item = f"{fuente_item} [≈eq]"

            costo_prop = int(round(faltante * (precio_row["precio_total"] / p_cant_en_req)))
            costo_proporcional_total += costo_prop

            if es_compra_envasada(nombre, precio_row["unidad"], precio_row["cantidad_envase"]):
                envases = max(1, int(math.ceil(faltante / p_cant_en_req)))
                costo_caja = int(envases * precio_row["precio_total"])
                env_fmt = round(float(precio_row["cantidad_envase"]), 2)
                if env_fmt.is_integer():
                    env_fmt = int(env_fmt)
                compra_caja_txt = f"{envases} env. ({env_fmt} {precio_row['unidad']})"
            else:
                costo_caja = costo_prop
                if uso_eq_precio and req_u == "unidad" and nombre in PESO_POR_UNIDAD:
                    peso_aprox = int(round(faltante * PESO_POR_UNIDAD[nombre][0]))
                    peso_txt = f"{round(peso_aprox / 1000.0, 2)} kg" if peso_aprox >= 1000 else f"{peso_aprox} g"
                    compra_caja_txt = f"{mostrar_cant} u (≈{peso_txt} granel)"
                else:
                    compra_caja_txt = f"{mostrar_cant} {mostrar_u} (granel)"

            costo_caja_total += costo_caja
            if canal_item == "supermercado":
                costo_super_caja += costo_caja
            else:
                costo_no_super_caja += costo_caja
        else:
            items_sin_precio += 1
            if precio_base:
                fuente_item = f"unidad_distinta ({precio_base['unidad']})"

        lista_compras.append(
            {
                "ingrediente": nombre,
                "faltante": mostrar_cant,
                "unidad": mostrar_u,
                "compra_caja": compra_caja_txt,
                "costo_proporcional": costo_prop,
                "costo_caja": costo_caja,
                "costo_estimado": costo_caja,
                "canal": canal_item,
                "fuente": fuente_item,
            }
        )

    return {
        "items": lista_compras,
        "costo_caja_total": costo_caja_total,
        "costo_proporcional_total": costo_proporcional_total,
        "costo_total_estimado": costo_caja_total,
        "costo_super_caja": costo_super_caja,
        "costo_no_super_caja": costo_no_super_caja,
        "ahorro_despensa_total": ahorro_despensa_total,
        "items_sin_precio": items_sin_precio,
        "items_sin_super": items_sin_super,
    }


def calcular_compra_dual(
    requeridos: list[dict],
    db_path: Path = DB_PATH,
    stock_map: dict[str, dict] | None = None,
    precios_map: dict[str, dict] | None = None,
    canales_map: dict[str, dict[str, dict]] | None = None,
) -> dict:
    """
    Calcula la compra en dos escenarios (más barato global vs. priorizando supermercado)
    y selecciona el escenario factible según los cupos de cuentas (ej. BAES solo supermercado).
    """
    kw = dict(db_path=db_path, stock_map=stock_map, precios_map=precios_map, canales_map=canales_map)
    barato = calcular_faltante_y_costo(requeridos, preferir_canal=None, **kw)             # escenario 1
    en_super = calcular_faltante_y_costo(requeridos, preferir_canal="supermercado", **kw)  # escenario 2

    asig_bar = asignar_presupuesto_por_condiciones(
        barato.get("costo_super_caja", 0), barato.get("costo_no_super_caja", 0), db_path=db_path
    )
    asig_sup = asignar_presupuesto_por_condiciones(
        en_super.get("costo_super_caja", 0), en_super.get("costo_no_super_caja", 0), db_path=db_path
    )

    # Elegir 'supermercado' si el escenario barato deja déficit en cuentas libres/feria y el de supermercado lo reduce
    usar_super = (
        asig_bar["deficit_total"] > 0
        and asig_sup["deficit_total"] < asig_bar["deficit_total"]
    )
    activo = en_super if usar_super else barato
    asig_act = asig_sup if usar_super else asig_bar

    return {
        "barato": barato,
        "supermercado": en_super,
        "activo": activo,
        "asignacion": asig_act,
        "modo_elegido": "supermercado" if usar_super else "barato",
        "diferencia": en_super["costo_caja_total"] - barato["costo_caja_total"],
    }


def asignar_presupuesto_por_condiciones(
    costo_super_caja: int,
    costo_no_super_caja: int,
    hoy: date | None = None,
    db_path: Path = DB_PATH,
    json_path: Path = CONDICIONES_JSON_PATH,
) -> dict:
    """
    Evalúa cómo se cubre el desembolso semanal en caja respetando las condiciones de cada cuenta:
    - Cuentas restringidas a 'supermercado' solo pueden cubrir gastos de canal 'supermercado'.
    - Cuentas 'solo_comida' con canal 'todos' pueden cubrir supermercado y no-supermercado (siempre comida).
    - Cuentas 'libre' cubren lo que falte en cualquier canal (descontando compromisos mensuales pendientes).
    """
    hoy = hoy or date.today()
    dias_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    dias_restantes = max(1, dias_mes - hoy.day + 1)
    semanas_restantes = max(1.0, dias_restantes / 7.0)

    compromisos = obtener_estado_compromisos(hoy, db_path)
    reserva_pendiente = sum(c["pendiente_mes"] for c in compromisos)

    cupo_super_sem = 0
    cupo_no_super_sem = 0
    cupo_total_sem = 0
    detalle_cuentas = []

    with get_connection(db_path) as conn:
        cuentas = conn.execute("SELECT id, nombre, tipo, saldo FROM cuentas ORDER BY id").fetchall()

    # Saldo total de cuentas libres: la reserva se descuenta UNA vez y se reparte proporcional
    saldo_libre_total = 0
    for _c in cuentas:
        _r = obtener_condicion_cuenta(str(_c["nombre"]), str(_c["tipo"]), json_path=json_path)
        if not (_r.get("categorias_permitidas") or []):
            saldo_libre_total += int(_c["saldo"])
    factor_libre = max(0.0, (saldo_libre_total - reserva_pendiente) / saldo_libre_total) if saldo_libre_total > 0 else 0.0

    for cta in cuentas:
        nombre_c = str(cta["nombre"])
        tipo_c = str(cta["tipo"])
        saldo_c = int(cta["saldo"])
        regla = obtener_condicion_cuenta(nombre_c, tipo_c, json_path=json_path)
        cats_perm = regla.get("categorias_permitidas") or []
        canales_perm = regla.get("canales_permitidos") or ["todos"]

        if cats_perm and "comida" not in cats_perm:
            continue

        saldo_util = saldo_c
        if not cats_perm:  # cuenta libre: descuenta reservas mensuales pendientes
            saldo_util = int(saldo_c * factor_libre)

        cupo_sem = int(saldo_util // semanas_restantes)
        cupo_total_sem += cupo_sem
        if "todos" in canales_perm:
            cupo_no_super_sem += cupo_sem
            cupo_super_sem += cupo_sem
        else:
            if "supermercado" in canales_perm:
                cupo_super_sem += cupo_sem
            if any(k in canales_perm for k in ("feria", "carniceria", "panaderia", "granel")):
                cupo_no_super_sem += cupo_sem

        detalle_cuentas.append(
            {
                "nombre": nombre_c,
                "condicion": regla.get("etiqueta", tipo_c),
                "canales": canales_perm,
                "max_sellos": regla.get("max_sellos"),
                "cupo_semanal": cupo_sem,
            }
        )

    # Simular asignación de gasto: primero supermercado, luego no-supermercado
    rem_super_cap = cupo_super_sem
    rem_no_super_cap = cupo_no_super_sem
    rem_total_cap = cupo_total_sem

    cubierto_super = min(int(costo_super_caja), rem_super_cap)
    deficit_super = max(0, int(costo_super_caja) - cubierto_super)
    rem_total_cap = max(0, rem_total_cap - cubierto_super)
    # Si se usó cupo compartido ('todos') para supermercado, reducir también el remanente no-super
    usado_compartido_super = max(0, cubierto_super - max(0, cupo_super_sem - cupo_no_super_sem))
    rem_no_super_cap = max(0, rem_no_super_cap - usado_compartido_super)

    cubierto_no_super = min(int(costo_no_super_caja), rem_no_super_cap, rem_total_cap)
    deficit_no_super = max(0, int(costo_no_super_caja) - cubierto_no_super)
    deficit_total = deficit_super + deficit_no_super

    return {
        "presupuesto_semanal_comida": cupo_total_sem,
        "cupo_super_semanal": cupo_super_sem,
        "cupo_no_super_semanal": cupo_no_super_sem,
        "costo_super_caja": int(costo_super_caja),
        "costo_no_super_caja": int(costo_no_super_caja),
        "deficit_super": deficit_super,
        "deficit_no_super": deficit_no_super,
        "deficit_total": deficit_total,
        "cumple_condiciones_canal": (deficit_total == 0),
        "cuentas_evaluadas": detalle_cuentas,
    }


def calcular_presupuesto_semanal(hoy: date | None = None, db_path: Path = DB_PATH) -> dict:
    hoy = hoy or date.today()
    dias_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    dias_restantes = max(1, dias_mes - hoy.day + 1)
    semanas_restantes = max(1.0, dias_restantes / 7.0)

    with get_connection(db_path) as conn:
        saldos = conn.execute(
            "SELECT tipo, COALESCE(SUM(saldo), 0) AS total FROM cuentas GROUP BY tipo"
        ).fetchall()
        saldo_libre = 0
        saldo_solo_comida = 0
        for row in saldos:
            if row["tipo"] == "libre":
                saldo_libre = row["total"]
            elif row["tipo"] == "solo_comida":
                saldo_solo_comida = row["total"]

    compromisos = obtener_estado_compromisos(hoy, db_path)
    reserva_pendiente = sum(c["pendiente_mes"] for c in compromisos)
    libre_para_comida = max(0, saldo_libre - reserva_pendiente)
    disponible_total_comida = saldo_solo_comida + libre_para_comida
    presupuesto_semanal = int(disponible_total_comida // semanas_restantes)

    asig_base = asignar_presupuesto_por_condiciones(0, 0, hoy=hoy, db_path=db_path)

    return {
        "fecha": hoy.isoformat(),
        "dias_restantes_mes": dias_restantes,
        "semanas_restantes": round(semanas_restantes, 2),
        "saldo_solo_comida": saldo_solo_comida,
        "saldo_libre": saldo_libre,
        "reserva_no_comida_pendiente": reserva_pendiente,
        "disponible_total_comida_mes": disponible_total_comida,
        "presupuesto_semanal_comida": presupuesto_semanal,
        "cupo_super_semanal": asig_base["cupo_super_semanal"],
        "cupo_no_super_semanal": asig_base["cupo_no_super_semanal"],
        "cuentas_evaluadas": asig_base["cuentas_evaluadas"],
    }


def eliminar_precios_estimados(db_path: Path = DB_PATH) -> int:
    with get_connection(db_path) as conn:
        cur = conn.execute("DELETE FROM precios WHERE fuente != 'real'")
        return cur.rowcount


def eliminar_precios(ingredientes: list[str], db_path: Path = DB_PATH) -> int:
    claves = set()
    for ing in ingredientes:
        s = str(ing).strip().lower()
        if s:
            claves.add(s)
        n = normalizar_ingrediente(ing)
        if n:
            claves.add(n)
    if not claves:
        return 0
    lista = list(claves)
    placeholders = ",".join("?" for _ in lista)
    with get_connection(db_path) as conn:
        cur = conn.execute(f"DELETE FROM precios WHERE ingrediente IN ({placeholders})", lista)
        return cur.rowcount


def eliminar_exclusiones(valores: list[str], db_path: Path = DB_PATH) -> int:
    vals = [str(v).strip() for v in valores if str(v).strip()]
    if not vals:
        return 0
    placeholders = ",".join("?" for _ in vals)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            f"DELETE FROM preferencias WHERE tipo = 'exclusion' AND valor IN ({placeholders})", vals
        )
        return cur.rowcount


def obtener_ingredientes_recetario(db_path: Path = DB_PATH) -> dict[str, dict]:
    """
    Extrae todos los ingredientes únicos usados por las recetas activas en SQLite,
    contando en cuántas recetas aparece cada uno y sugiriendo su unidad estándar de compra.
    """
    conteo_recetas: dict[str, int] = {}
    conteo_unidades: dict[str, dict[str, int]] = {}

    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT ingredientes_json FROM recetas").fetchall()

    for row in rows:
        vistos_en_receta: set[str] = set()
        for item in json.loads(row["ingredientes_json"]):
            nom = normalizar_ingrediente(item.get("ingrediente", ""))
            if not nom:
                continue
            u = str(item.get("unidad", "g")).strip()
            u_compra = "kg" if u == "g" else ("L" if u == "ml" else u)
            if nom not in vistos_en_receta:
                conteo_recetas[nom] = conteo_recetas.get(nom, 0) + 1
                vistos_en_receta.add(nom)
            conteo_unidades.setdefault(nom, {})
            conteo_unidades[nom][u_compra] = conteo_unidades[nom].get(u_compra, 0) + 1

    resultado: dict[str, dict] = {}
    for nom in sorted(conteo_recetas.keys()):
        u_map = conteo_unidades[nom]
        u_sug = max(u_map.items(), key=lambda kv: (kv[1], kv[0] in ("kg", "L")))[0]
        resultado[nom] = {
            "unidad_sugerida": u_sug,
            "recetas_count": conteo_recetas[nom],
        }
    return resultado


def obtener_tabla_precios_recetario(filtro: str = "recetario", db_path: Path = DB_PATH) -> dict:
    """
    Cruza los ingredientes reales del recetario activo con la tabla `precios`.
    Filtros soportados:
      - 'recetario': todos los ingredientes usados por recetas (con o sin precio)
      - 'sin_precio': solo ingredientes del recetario que aún no tienen precio
      - 'con_precio': solo ingredientes del recetario que ya tienen precio
      - 'todos_db': ingredientes del recetario + precios huérfanos en DB
    """
    rec_map = obtener_ingredientes_recetario(db_path=db_path)

    with get_connection(db_path) as conn:
        precios_rows = conn.execute("SELECT * FROM precios ORDER BY ingrediente").fetchall()

    precios_map: dict[str, dict] = {}
    for r in precios_rows:
        nom = normalizar_ingrediente(r["ingrediente"])
        if not nom:
            continue
        precios_map[nom] = {
            "ingrediente": nom,
            "precio_total": int(r["precio_total"]),
            "cantidad_envase": float(r["cantidad_envase"]),
            "unidad": str(r["unidad"]),
            "fuente": str(r["fuente"]),
            "fecha": str(r["fecha_actualizacion"]),
        }

    con_precio = 0
    sin_precio = 0
    filas_recetario = []
    for nom, info in rec_map.items():
        pr = precios_map.get(nom)
        if pr:
            con_precio += 1
            filas_recetario.append(
                {
                    "ingrediente": nom,
                    "recetas_count": info["recetas_count"],
                    "precio_total": pr["precio_total"],
                    "cantidad_envase": pr["cantidad_envase"],
                    "unidad": pr["unidad"],
                    "unidad_sugerida": info["unidad_sugerida"],
                    "fuente": pr["fuente"],
                    "fecha": pr["fecha"],
                    "es_huerfano": False,
                }
            )
        else:
            sin_precio += 1
            filas_recetario.append(
                {
                    "ingrediente": nom,
                    "recetas_count": info["recetas_count"],
                    "precio_total": None,
                    "cantidad_envase": None,
                    "unidad": info["unidad_sugerida"],
                    "unidad_sugerida": info["unidad_sugerida"],
                    "fuente": "Sin precio",
                    "fecha": "-",
                    "es_huerfano": False,
                }
            )

    filas_huerfanas = []
    for nom, pr in sorted(precios_map.items()):
        if nom not in rec_map:
            filas_huerfanas.append(
                {
                    "ingrediente": nom,
                    "recetas_count": 0,
                    "precio_total": pr["precio_total"],
                    "cantidad_envase": pr["cantidad_envase"],
                    "unidad": pr["unidad"],
                    "unidad_sugerida": pr["unidad"],
                    "fuente": pr["fuente"],
                    "fecha": pr["fecha"],
                    "es_huerfano": True,
                }
            )

    if filtro == "sin_precio":
        visibles = [f for f in filas_recetario if f["precio_total"] is None]
    elif filtro == "con_precio":
        visibles = [f for f in filas_recetario if f["precio_total"] is not None]
    elif filtro == "todos_db":
        visibles = sorted(filas_recetario + filas_huerfanas, key=lambda x: (x["es_huerfano"], x["ingrediente"]))
    else:
        # 'recetario': mostrar primero los que faltan de precio? No, alfabético o sin precio arriba es útil;
        # mostrar sin precio primero hace inmediato detectar faltantes.
        visibles = sorted(filas_recetario, key=lambda x: (x["precio_total"] is not None, x["ingrediente"]))

    return {
        "filas": visibles,
        "total_recetario": len(rec_map),
        "con_precio": con_precio,
        "sin_precio": sin_precio,
        "huerfanos": len(filas_huerfanas),
        "nombres_huerfanos": [f["ingrediente"] for f in filas_huerfanas],
    }


def limpiar_precios_huerfanos(respetar_real: bool = False, db_path: Path = DB_PATH) -> int:
    """Elimina de la tabla `precios` los ingredientes que no utiliza ninguna receta activa."""
    rec_map = obtener_ingredientes_recetario(db_path=db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT id, ingrediente, fuente FROM precios").fetchall()
        ids_borrar = []
        for r in rows:
            nom = normalizar_ingrediente(r["ingrediente"])
            if nom not in rec_map:
                if respetar_real and r["fuente"] == "real":
                    continue
                ids_borrar.append(r["id"])
        if not ids_borrar:
            return 0
        placeholders = ",".join("?" for _ in ids_borrar)
        cur = conn.execute(f"DELETE FROM precios WHERE id IN ({placeholders})", ids_borrar)
        return cur.rowcount
