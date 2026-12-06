import http.client
import json
import os
import re
import socket
from functools import lru_cache
import time
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import db

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
# Segundos máximos SIN recibir ni un byte del modelo (carga + lectura del prompt). Con streaming activo
# cada token recibido reinicia el contador, así que un modelo lento no vence mientras siga escribiendo.
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "3600"))
# Ventana de contexto pedida a Ollama. El prompt del plan pesa ~4.000 tokens y el valor por defecto
# de Ollama puede ser menor (se recorta en silencio). Más contexto = más RAM.
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "8192"))


import unicodedata

# Tabla local offline de referencia nutricional por 100 g (USDA / tablas chilenas estándar)
# Evita depender de Open Food Facts para alimentos frescos y funciona 100% sin internet o ante caídas 503.
NUTRICION_LOCAL_100G = [
    {"nombre": "Tomate fresco crudo", "kcal": 18, "prot": 0.9, "carb": 3.9, "grasa": 0.2},
    {"nombre": "Papa cruda", "kcal": 77, "prot": 2.0, "carb": 17.5, "grasa": 0.1},
    {"nombre": "Cebolla cruda", "kcal": 40, "prot": 1.1, "carb": 9.3, "grasa": 0.1},
    {"nombre": "Zanahoria cruda", "kcal": 41, "prot": 0.9, "carb": 9.6, "grasa": 0.2},
    {"nombre": "Zapallo camote crudo", "kcal": 26, "prot": 1.0, "carb": 6.5, "grasa": 0.1},
    {"nombre": "Zapallo italiano crudo", "kcal": 17, "prot": 1.2, "carb": 3.1, "grasa": 0.3},
    {"nombre": "Repollo crudo", "kcal": 25, "prot": 1.3, "carb": 5.8, "grasa": 0.1},
    {"nombre": "Acelga cruda", "kcal": 19, "prot": 1.8, "carb": 3.7, "grasa": 0.2},
    {"nombre": "Espinaca cruda", "kcal": 23, "prot": 2.9, "carb": 3.6, "grasa": 0.4},
    {"nombre": "Lechuga fresca", "kcal": 15, "prot": 1.4, "carb": 2.9, "grasa": 0.2},
    {"nombre": "Pepino ensalada", "kcal": 15, "prot": 0.7, "carb": 3.6, "grasa": 0.1},
    {"nombre": "Brócoli crudo", "kcal": 34, "prot": 2.8, "carb": 6.6, "grasa": 0.4},
    {"nombre": "Pimentón crudo", "kcal": 26, "prot": 1.0, "carb": 6.0, "grasa": 0.3},
    {"nombre": "Palta Hass", "kcal": 160, "prot": 2.0, "carb": 8.5, "grasa": 14.7},
    {"nombre": "Plátano", "kcal": 89, "prot": 1.1, "carb": 22.8, "grasa": 0.3},
    {"nombre": "Manzana", "kcal": 52, "prot": 0.3, "carb": 13.8, "grasa": 0.2},
    {"nombre": "Naranja", "kcal": 47, "prot": 0.9, "carb": 11.8, "grasa": 0.1},
    {"nombre": "Pechuga de pollo cruda sin piel", "kcal": 120, "prot": 22.5, "carb": 0.0, "grasa": 2.6},
    {"nombre": "Trutro de pollo crudo sin piel", "kcal": 140, "prot": 19.6, "carb": 0.0, "grasa": 6.5},
    {"nombre": "Posta rosada / carne vacuno magra cruda", "kcal": 135, "prot": 21.5, "carb": 0.0, "grasa": 5.0},
    {"nombre": "Carne molida corriente (10% grasa) cruda", "kcal": 176, "prot": 20.0, "carb": 0.0, "grasa": 10.0},
    {"nombre": "Huevo de gallina entero", "kcal": 143, "prot": 12.6, "carb": 0.7, "grasa": 9.5},
    {"nombre": "Arroz blanco crudo", "kcal": 360, "prot": 7.0, "carb": 79.0, "grasa": 0.6},
    {"nombre": "Arroz integral crudo", "kcal": 362, "prot": 7.5, "carb": 76.2, "grasa": 2.7},
    {"nombre": "Tallarines / fideos secos", "kcal": 355, "prot": 12.0, "carb": 72.0, "grasa": 1.5},
    {"nombre": "Lentejas secas crudas", "kcal": 352, "prot": 24.6, "carb": 63.4, "grasa": 1.1},
    {"nombre": "Porotos secos crudos", "kcal": 333, "prot": 22.5, "carb": 61.3, "grasa": 1.2},
    {"nombre": "Garbanzos secos crudos", "kcal": 364, "prot": 19.3, "carb": 60.7, "grasa": 6.0},
    {"nombre": "Avena tradicional seca", "kcal": 379, "prot": 13.2, "carb": 67.7, "grasa": 6.5},
    {"nombre": "Leche líquida entera", "kcal": 61, "prot": 3.2, "carb": 4.8, "grasa": 3.3},
    {"nombre": "Leche líquida semidescremada", "kcal": 46, "prot": 3.3, "carb": 4.9, "grasa": 1.5},
    {"nombre": "Leche líquida descremada", "kcal": 34, "prot": 3.4, "carb": 5.0, "grasa": 0.2},
    {"nombre": "Yogurt natural", "kcal": 61, "prot": 3.5, "carb": 4.7, "grasa": 3.3},
    {"nombre": "Quesillo fresco", "kcal": 98, "prot": 13.0, "carb": 3.5, "grasa": 3.5},
    {"nombre": "Queso gauda", "kcal": 356, "prot": 25.0, "carb": 2.2, "grasa": 27.4},
    {"nombre": "Pan marraqueta", "kcal": 267, "prot": 8.5, "carb": 55.0, "grasa": 1.5},
    {"nombre": "Pan hallulla", "kcal": 310, "prot": 8.0, "carb": 53.0, "grasa": 7.5},
    {"nombre": "Aceite vegetal común", "kcal": 884, "prot": 0.0, "carb": 0.0, "grasa": 100.0},
    {"nombre": "Salsa de tomate tradicional", "kcal": 45, "prot": 1.5, "carb": 8.5, "grasa": 0.5},
    # Alimentos regionales y de temporada (integrados en el núcleo offline)
    {"nombre": "Porotos verdes crudos", "kcal": 31, "prot": 1.8, "carb": 7.0, "grasa": 0.2},
    {"nombre": "Choclo fresco en grano", "kcal": 86, "prot": 3.3, "carb": 19.0, "grasa": 1.4},
    {"nombre": "Betarraga cruda", "kcal": 43, "prot": 1.6, "carb": 9.6, "grasa": 0.2},
    {"nombre": "Coliflor cruda", "kcal": 25, "prot": 1.9, "carb": 5.0, "grasa": 0.3},
    {"nombre": "Alcachofa fresca", "kcal": 47, "prot": 3.3, "carb": 10.5, "grasa": 0.2},
    {"nombre": "Apio fresco", "kcal": 14, "prot": 0.7, "carb": 3.0, "grasa": 0.2},
    {"nombre": "Arvejas verdes frescas", "kcal": 81, "prot": 5.4, "carb": 14.5, "grasa": 0.4},
    {"nombre": "Habas verdes frescas", "kcal": 88, "prot": 7.9, "carb": 17.6, "grasa": 0.7},
    {"nombre": "Limón fresco", "kcal": 29, "prot": 1.1, "carb": 9.3, "grasa": 0.3},
    {"nombre": "Ajo fresco", "kcal": 149, "prot": 6.4, "carb": 33.0, "grasa": 0.5},
    {"nombre": "Durazno fresco", "kcal": 39, "prot": 0.9, "carb": 9.5, "grasa": 0.3},
    {"nombre": "Nectarín fresco", "kcal": 44, "prot": 1.1, "carb": 10.6, "grasa": 0.3},
    {"nombre": "Sandía fresca", "kcal": 30, "prot": 0.6, "carb": 7.6, "grasa": 0.2},
    {"nombre": "Melón fresco", "kcal": 34, "prot": 0.8, "carb": 8.2, "grasa": 0.2},
    {"nombre": "Frutilla fresca", "kcal": 32, "prot": 0.7, "carb": 7.7, "grasa": 0.3},
    {"nombre": "Uva fresca", "kcal": 69, "prot": 0.7, "carb": 18.1, "grasa": 0.2},
    {"nombre": "Pera fresca", "kcal": 57, "prot": 0.4, "carb": 15.2, "grasa": 0.1},
    {"nombre": "Ciruela fresca", "kcal": 46, "prot": 0.7, "carb": 11.4, "grasa": 0.3},
    {"nombre": "Kiwi fresco", "kcal": 61, "prot": 1.1, "carb": 14.7, "grasa": 0.5},
    {"nombre": "Mandarina fresca", "kcal": 53, "prot": 0.8, "carb": 13.3, "grasa": 0.3},
    {"nombre": "Pechuga de pavo cruda sin piel", "kcal": 115, "prot": 24.0, "carb": 0.0, "grasa": 1.8},
    {"nombre": "Pulpa de cerdo magra cruda", "kcal": 143, "prot": 21.0, "carb": 0.0, "grasa": 6.0},
    {"nombre": "Mote de trigo cocido", "kcal": 130, "prot": 3.8, "carb": 28.0, "grasa": 0.6},
    {"nombre": "Quinoa seca cruda", "kcal": 368, "prot": 14.1, "carb": 64.2, "grasa": 6.1},
]


@lru_cache(maxsize=4096)
def _norm_texto(s: str) -> str:
    txt = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in txt if not unicodedata.combining(c)).lower().strip()


def buscar_nutricion_local(termino: str) -> list[dict]:
    """Busca primero en la tabla local offline (por 100g)."""
    q = _norm_texto(termino)
    if not q:
        return []
    palabras = [p for p in q.split() if len(p) >= 2]
    res = []
    for item in NUTRICION_LOCAL_100G:
        nom_n = _norm_texto(item["nombre"])
        if q in nom_n or (palabras and all(p in nom_n for p in palabras)):
            res.append(
                {
                    "nombre": item["nombre"],
                    "marca": "Base local offline",
                    "kcal_100g": float(item["kcal"]),
                    "proteina_100g": float(item["prot"]),
                    "carbo_100g": float(item["carb"]),
                    "grasa_100g": float(item["grasa"]),
                }
            )
    return res


def buscar_nutricion_openfoodfacts(termino: str, limite: int = 5) -> list[dict]:
    """
    Consulta primero la tabla local offline (instantánea para alimentos frescos) y luego
    Open Food Facts usando el motor rápido Search-a-licious con fallback automático al
    endpoint clásico. Si Open Food Facts devuelve 503/timeout, no falla si hubo coincidencias locales.
    """
    locales = buscar_nutricion_local(termino)
    q = urllib.parse.quote(termino.strip())
    headers = {"User-Agent": "OrganizadorLocalUbuntu/1.1 (uso-personal-offline-first)"}

    endpoints = [
        (
            "hits",
            f"https://search.openfoodfacts.org/search?q={q}&page_size={limite}"
            f"&fields=product_name,brands,nutriments",
        ),
        (
            "products",
            f"https://world.openfoodfacts.org/api/v2/search?search_terms={q}&page_size={limite}"
            f"&fields=product_name,brands,nutriments",
        ),
        (
            "products",
            f"https://cl.openfoodfacts.org/cgi/search.pl"
            f"?search_terms={q}&search_simple=1&action=process&json=1&page_size={limite}"
            f"&fields=product_name,brands,nutriments",
        ),
    ]

    web_resultados = []
    ultimo_error = None

    for clave_lista, url in endpoints:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for p in data.get(clave_lista, []):
                nombre = (p.get("product_name") or "").strip()
                if not nombre:
                    continue
                nut = p.get("nutriments", {}) or {}
                marca = p.get("brands", "")
                if isinstance(marca, list):
                    marca = ", ".join(str(m) for m in marca)
                web_resultados.append(
                    {
                        "nombre": nombre,
                        "marca": str(marca or "Open Food Facts"),
                        "kcal_100g": round(float(nut.get("energy-kcal_100g", 0) or 0), 1),
                        "proteina_100g": round(float(nut.get("proteins_100g", 0) or 0), 1),
                        "carbo_100g": round(float(nut.get("carbohydrates_100g", 0) or 0), 1),
                        "grasa_100g": round(float(nut.get("fat_100g", 0) or 0), 1),
                    }
                )
            ultimo_error = None
            break
        except Exception as e:
            ultimo_error = e
            continue

    combinados = locales + web_resultados
    if combinados:
        return combinados

    if ultimo_error is not None:
        if isinstance(ultimo_error, urllib.error.HTTPError) and ultimo_error.code == 503:
            raise RuntimeError(
                "Open Food Facts devolvió 503 (servidor saturado temporalmente) y no hubo coincidencias en la base local offline."
            )
        raise RuntimeError(f"Sin respuesta de Open Food Facts ({ultimo_error}) y sin coincidencia local.")
    return []


# Grupos semánticos de exclusión: evita falsas sensaciones de seguridad con frases como "todo del mar"
GRUPOS_EXCLUSION: dict[str, list[str]] = {
    "todo del mar": [
        "pescado", "atun", "jurel", "merluza", "reineta", "salmon", "sardina",
        "congrio", "corvina", "tilapia", "bacalao", "trucha",
        "marisco", "camaron", "chorito", "almeja", "macha", "pulpo", "calamar",
        "jaiba", "loco", "ostion", "mejillon", "langostino",
        "alga", "cochayuyo", "luche", "nori", "wakame", "spirulina",
    ],
    "productos del mar": [
        "pescado", "atun", "jurel", "merluza", "reineta", "salmon", "sardina",
        "marisco", "camaron", "chorito", "almeja", "macha", "pulpo", "calamar",
        "jaiba", "loco", "ostion", "alga", "cochayuyo", "luche", "nori",
    ],
    "mar": [
        "pescado", "atun", "jurel", "merluza", "reineta", "salmon", "sardina",
        "marisco", "camaron", "chorito", "almeja", "macha", "pulpo", "calamar",
        "jaiba", "loco", "ostion", "alga", "cochayuyo", "luche", "nori",
    ],
    "marino": [
        "pescado", "atun", "jurel", "merluza", "reineta", "salmon", "sardina",
        "marisco", "camaron", "chorito", "almeja", "macha", "pulpo", "calamar",
        "jaiba", "loco", "ostion", "alga", "cochayuyo", "luche", "nori",
    ],
    "marinos": [
        "pescado", "atun", "jurel", "merluza", "reineta", "salmon", "sardina",
        "marisco", "camaron", "chorito", "almeja", "macha", "pulpo", "calamar",
        "jaiba", "loco", "ostion", "alga", "cochayuyo", "luche", "nori",
    ],
    "pescados y mariscos": [
        "pescado", "atun", "jurel", "merluza", "reineta", "salmon", "sardina",
        "marisco", "camaron", "chorito", "almeja", "macha", "pulpo", "calamar",
        "jaiba", "loco", "ostion",
    ],
    "pescado": [
        "pescado", "atun", "jurel", "merluza", "reineta", "salmon", "sardina",
        "congrio", "corvina", "tilapia", "bacalao", "trucha",
    ],
    "pescados": [
        "pescado", "atun", "jurel", "merluza", "reineta", "salmon", "sardina",
        "congrio", "corvina", "tilapia", "bacalao", "trucha",
    ],
    "mariscos": [
        "marisco", "camaron", "chorito", "almeja", "macha", "pulpo", "calamar",
        "jaiba", "loco", "ostion", "mejillon", "langostino",
    ],
    "algas": ["alga", "cochayuyo", "luche", "nori", "wakame", "spirulina"],
    "soya": ["soya", "soja", "tofu", "carne vegetal", "proteina vegetal", "edamame", "tempeh"],
    "soja": ["soya", "soja", "tofu", "carne vegetal", "proteina vegetal", "edamame", "tempeh"],
    "lacteos": ["leche", "queso", "quesillo", "yogurt", "yoghurt", "mantequilla", "crema"],
    "carnes": ["carne", "vacuno", "posta", "pollo", "pavo", "cerdo", "molida", "jamon", "cecina"],
    "gluten": ["pan", "tallarines", "fideos", "harina", "trigo", "mote"],
}

# Ítems discretos en unidad que nunca deben terminar como "2.5 huevos", "1.25 yogurts" o "0.75 panes"
INGREDIENTES_DISCRETOS = {"huevo", "pan", "yogurt"}


def _coincide_termino_exclusion(termino: str, ingrediente_norm: str) -> bool:
    """Coincidencia segura por límite de palabra (evita que 'mar' bloquee 'marraqueta')."""
    t = db.normalizar_ingrediente(termino)
    ing = db.normalizar_ingrediente(ingrediente_norm)
    if not t or not ing:
        return False
    if t == ing:
        return True
    return bool(re.search(rf"\b{re.escape(t)}", ing))


def expandir_exclusiones(exclusiones: list[str]) -> set[str]:
    """Expande etiquetas/grupos conocidos a ingredientes concretos sin incluir etiquetas ambiguas."""
    terminos: set[str] = set()
    for ex in exclusiones:
        ex_n = db.normalizar_ingrediente(ex)
        if not ex_n:
            continue
        if ex_n in GRUPOS_EXCLUSION:
            for t in GRUPOS_EXCLUSION[ex_n]:
                terminos.add(db.normalizar_ingrediente(t))
        else:
            terminos.add(ex_n)
    return terminos


def evaluar_exclusiones(exclusiones: list[str], db_path: Path = db.DB_PATH) -> list[dict]:
    """
    Evalúa cada exclusión cargada para informar en UI si es un grupo activo,
    cuántos ingredientes conocidos bloquea, o si no coincide con nada todavía.
    """
    conocidos: set[str] = {db.normalizar_ingrediente(x["nombre"]) for x in NUTRICION_LOCAL_100G}
    try:
        with db.get_connection(db_path) as conn:
            for r in conn.execute("SELECT ingredientes_json FROM recetas").fetchall():
                for it in json.loads(r["ingredientes_json"]):
                    conocidos.add(db.normalizar_ingrediente(it["ingrediente"]))
            for r in conn.execute("SELECT ingrediente FROM despensa").fetchall():
                conocidos.add(db.normalizar_ingrediente(r["ingrediente"]))
            for r in conn.execute("SELECT ingrediente FROM precios").fetchall():
                conocidos.add(db.normalizar_ingrediente(r["ingrediente"]))
    except Exception:
        pass

    salida = []
    for ex in exclusiones:
        ex_n = db.normalizar_ingrediente(ex)
        if ex_n in GRUPOS_EXCLUSION:
            grupo = GRUPOS_EXCLUSION[ex_n]
            salida.append(
                {
                    "valor": ex,
                    "estado": f"Grupo activo ({len(grupo)} términos protegidos)",
                    "activo": True,
                }
            )
            continue

        matches = [c for c in conocidos if _coincide_termino_exclusion(ex_n, c)]
        if matches:
            salida.append(
                {
                    "valor": ex,
                    "estado": f"Activa ({len(matches)} coincidencia(s))",
                    "activo": True,
                }
            )
        else:
            salida.append(
                {
                    "valor": ex,
                    "estado": "Aviso: sin coincidencia en recetas/base actual",
                    "activo": False,
                }
            )
    return salida


class CanceladoError(Exception):
    """Se lanza cuando el usuario aborta una generación en curso."""


def _llamar_ollama_json(
    payload_dict: dict,
    timeout: int = 600,
    cancel_event=None,
    on_token=None,
) -> dict:
    """
    Llama a Ollama en modo streaming usando http.client y devuelve el JSON generado.
    Si `cancel_event` se activa en cualquier momento (incluso durante la carga del modelo
    o la lectura inicial del prompt), un hilo vigilante cierra el socket TCP de inmediato:
    esto desbloquea Python al instante y hace que Ollama cancele la inferencia en CPU/GPU.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise CanceladoError("Generación abortada por el usuario.")

    payload_dict = dict(payload_dict)
    payload_dict["stream"] = True
    opciones = dict(payload_dict.get("options") or {})
    opciones.setdefault("num_ctx", OLLAMA_NUM_CTX)
    payload_dict["options"] = opciones

    espera = max(int(timeout), OLLAMA_TIMEOUT)
    body = json.dumps(payload_dict).encode("utf-8")

    parsed_url = urllib.parse.urlparse(OLLAMA_URL)
    host = parsed_url.hostname or "localhost"
    port = parsed_url.port or (443 if parsed_url.scheme == "https" else 80)
    path = parsed_url.path or "/api/generate"
    if parsed_url.query:
        path += "?" + parsed_url.query

    conn_cls = http.client.HTTPSConnection if parsed_url.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(host, port, timeout=espera)

    fin_peticion = threading.Event()

    def _vigilar_cancelacion() -> None:
        while not fin_peticion.is_set():
            if cancel_event.wait(0.15):
                sock = getattr(conn, "sock", None)
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    try:
                        sock.close()
                    except OSError:
                        pass
                try:
                    conn.close()
                except Exception:
                    pass
                return

    watcher = None
    if cancel_event is not None:
        watcher = threading.Thread(target=_vigilar_cancelacion, daemon=True)
        watcher.start()

    partes: list[str] = []
    total_chars = 0
    motivo_fin = ""
    try:
        conn.request("POST", path, body=body, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status >= 400:
            detalle = resp.read().decode("utf-8", errors="replace")[:200]
            raise RuntimeError(f"Ollama devolvió HTTP {resp.status}: {detalle}")

        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise CanceladoError("Generación abortada por el usuario.")
            linea = resp.readline()
            if not linea:
                break
            linea = linea.strip()
            if not linea:
                continue
            trozo = json.loads(linea.decode("utf-8"))
            if trozo.get("error"):
                raise RuntimeError(f"Ollama devolvió un error: {trozo['error']}")
            txt_tok = trozo.get("response", "")
            if txt_tok:
                partes.append(txt_tok)
                total_chars += len(txt_tok)
                if on_token is not None:
                    on_token(total_chars)
            if trozo.get("done"):
                motivo_fin = trozo.get("done_reason", "")
                break
    except CanceladoError:
        raise
    except (TimeoutError, socket.timeout):
        if cancel_event is not None and cancel_event.is_set():
            raise CanceladoError("Generación abortada por el usuario.")
        raise TimeoutError(
            f"Ollama no respondió en {espera} s (carga del modelo + lectura del prompt). "
            "Sube OLLAMA_TIMEOUT (segundos) o prueba un modelo más pequeño."
        )
    except OSError:
        if cancel_event is not None and cancel_event.is_set():
            raise CanceladoError("Generación abortada por el usuario.")
        raise
    finally:
        fin_peticion.set()
        try:
            conn.close()
        except Exception:
            pass
        if watcher is not None:
            watcher.join(timeout=0.5)

    if cancel_event is not None and cancel_event.is_set():
        raise CanceladoError("Generación abortada por el usuario.")

    texto = "".join(partes).strip()
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        if motivo_fin == "length":
            raise ValueError("El modelo se quedó sin espacio de salida (num_predict) y el JSON quedó cortado.")
        raise ValueError(f"El modelo no devolvió un JSON válido: {texto[:200]}")

def estimar_precios_por_zona(
    ingredientes_unidades: list[tuple[str, str]],
    modelo: str,
    proveedores_mods: list | None = None,
    respetar_real: bool = True,
    usar_ia: bool = True,
    tamano_lote: int = 4,
    on_progress=None,
    db_path: Path = db.DB_PATH,
) -> dict:
    """
    Busca precios referenciales según País, Ciudad y Época configurados:
    1) Consulta primero proveedores externos registrados por Mods (ej. ODEPA).
    2) Si usar_ia=True, estima los faltantes en lotes pequeños con Ollama.
    """
    if not ingredientes_unidades:
        return {"guardados": 0, "omitidos_reales": 0, "errores_lotes": 0, "detalle": []}

    zona = db.obtener_zona_precios(db_path=db_path)
    pais = zona["pais"]
    ciudad = zona["ciudad"]
    epoca = zona["epoca_resuelta"]
    moneda = zona["moneda"]

    guardados = 0
    omitidos_reales = 0
    errores_lotes = 0
    detalle = []
    pendientes_ia = []

    errores_mods = []
    if proveedores_mods and on_progress:
        on_progress(f"Consultando proveedores externos (ODEPA/Mods) para {len(ingredientes_unidades)} ingrediente(s)...")

    for ing, u_sug in ingredientes_unidades:
        resuelto = False
        for fn in (proveedores_mods or []):
            try:
                res = fn(ing, pais, ciudad, epoca)
                if res and "precio_total" in res:
                    ok = db.registrar_precio(
                        ing,
                        int(res["precio_total"]),
                        float(res.get("cantidad_envase", 1)),
                        str(res.get("unidad", u_sug)),
                        fuente=str(res.get("fuente", "mod_web")),
                        respetar_real=respetar_real,
                        db_path=db_path,
                    )
                    por_can = res.get("por_canal") or {}
                    if isinstance(por_can, dict) and por_can:
                        ahora_f = __import__("datetime").date.today().isoformat()
                        with db.get_connection(db_path) as conn:
                            for can_k, c_info in por_can.items():
                                if isinstance(c_info, dict) and "precio_total" in c_info:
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
                                        (
                                            db.normalizar_ingrediente(ing),
                                            db.normalizar_ingrediente(can_k),
                                            int(c_info["precio_total"]),
                                            float(c_info.get("cantidad_envase", 1)),
                                            str(c_info.get("unidad", u_sug)),
                                            ahora_f,
                                            str(c_info.get("fuente", res.get("fuente", "odepa"))),
                                        ),
                                    )
                    if ok:
                        guardados += 1
                        detalle.append(f"{ing}: ${int(res['precio_total']):,} ({res.get('fuente', 'mod_web')})")
                    else:
                        omitidos_reales += 1
                    resuelto = True
                    break
            except Exception as e:
                errores_mods.append(str(e))
                continue
        if not resuelto:
            pendientes_ia.append((ing, u_sug))

    if not pendientes_ia or not usar_ia:
        if not usar_ia and guardados == 0 and omitidos_reales == 0 and errores_mods:
            raise RuntimeError(f"Error consultando proveedor externo: {errores_mods[0]}")
        return {
            "guardados": guardados,
            "omitidos_reales": omitidos_reales,
            "errores_lotes": 0,
            "sin_coincidencia": [x[0] for x in pendientes_ia],
            "detalle": detalle,
        }

    ubicacion = f"{ciudad}, {pais}" if ciudad else pais
    lote_sz = max(1, int(tamano_lote))
    lotes = [pendientes_ia[i : i + lote_sz] for i in range(0, len(pendientes_ia), lote_sz)]
    total_lotes = len(lotes)

    for idx, lote in enumerate(lotes, start=1):
        if on_progress:
            nombres_lote = ", ".join(x[0] for x in lote)
            on_progress(f"Lote {idx}/{total_lotes} ({nombres_lote})... Guardados: {guardados}")

        items_str = ", ".join(f"{db.normalizar_ingrediente(ing)} [envase sugerido: {u}]" for ing, u in lote)
        prompt = (
            f"Estima SOLO el precio MAS BARATO disponible en {ubicacion} ({epoca}), en {moneda} (enteros).\n"
            f"Criterio estricto: marca propia economica de supermercado o feria libre/mercado "
            f"(NUNCA gourmet, organico ni aceite de oliva; si dice 'aceite' es aceite vegetal economico comun).\n"
            f"El campo 'ingrediente' debe llevar SOLO el nombre limpio, SIN unidades ni parentesis.\n"
            f"Items: {items_str}.\n"
            f'Responde SOLO JSON: {{"precios":[{{"ingrediente":"papa","precio_total":1100,"cantidad_envase":1,"unidad":"kg"}}]}}'
        )

        keep_alive = 0 if idx == total_lotes else "5m"

        try:
            parsed = _llamar_ollama_json(
                {
                    "model": modelo,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                    "keep_alive": keep_alive,
                    "options": {"temperature": 0.1, "num_predict": 320},
                },
                timeout=600,
            )
        except Exception:
            errores_lotes += 1
            if idx == 1 and guardados == 0 and total_lotes == 1:
                raise
            continue

        for item in parsed.get("precios", []):
            ing = db.normalizar_ingrediente(item.get("ingrediente", ""))
            try:
                precio = int(round(float(item.get("precio_total", 0) or 0)))
                cant_env = float(item.get("cantidad_envase", 1) or 1)
            except (ValueError, TypeError):
                continue
            u = str(item.get("unidad", "unidad")).strip()
            if not ing or precio <= 0 or cant_env <= 0:
                continue
            if u not in db.UNIDADES_VALIDAS:
                u = "unidad"
            ok = db.registrar_precio(
                ing,
                precio,
                cant_env,
                u,
                fuente=f"estimado_ia_barato ({epoca})",
                respetar_real=respetar_real,
                db_path=db_path,
            )
            if ok:
                guardados += 1
                detalle.append(f"{ing}: ${precio:,} / {cant_env} {u}")
            else:
                omitidos_reales += 1

        if on_progress:
            on_progress(f"Lote {idx}/{total_lotes} listo. Guardados: {guardados}")

    return {
        "guardados": guardados,
        "omitidos_reales": omitidos_reales,
        "errores_lotes": errores_lotes,
        "detalle": detalle,
    }


PENALIZACION_SIN_PRECIO_OPT = 2500
MAX_REPETICIONES_SEMANA = {
    "almuerzo": 2,
    "cena": 2,
    "merienda": 3,
    "desayuno": 3,
}
TOP_K_POR_COMIDA = {
    "almuerzo": 18,
    "cena": 12,
    "merienda": 10,
    "desayuno": 8,
}


def filtrar_recetas_candidatas(
    exclusiones: list[str],
    comidas_activas: list[str],
    db_path: Path = db.DB_PATH,
    stock_map: dict[str, dict] | None = None,
    precios_map: dict[str, dict] | None = None,
    canales_map: dict[str, dict[str, dict]] | None = None,
    temporada: str | None = None,
    min_candidatas_estacion: int = 3,
) -> dict[str, list[dict]]:
    """
    Aplica reglas lógicas duras antes de llamar a la IA:
    - Descarta recetas con ingredientes prohibidos (exclusiones).
    - Carga despensa y precios una sola vez en memoria.
    - Calcula costo real en caja, costo proporcional, ahorro monetario real de despensa
      y penaliza ítems sin precio para evitar el sesgo de tratarlos como '$0 = gratis'.
    """
    if stock_map is None or precios_map is None or canales_map is None:
        st_db, pr_db, ch_db = db.cargar_contexto_costos(db_path=db_path)
        if stock_map is None:
            stock_map = st_db
        if precios_map is None:
            precios_map = pr_db
        if canales_map is None:
            canales_map = ch_db

    with db.get_connection(db_path) as conn:
        recetas_rows = conn.execute("SELECT * FROM recetas ORDER BY id").fetchall()

    stock_set = set(stock_map.keys())
    excl_expandidas = expandir_exclusiones(exclusiones)

    candidatas = {c: [] for c in comidas_activas}
    for r in recetas_rows:
        tipo = r["tipo_comida"]
        if tipo not in candidatas:
            continue
        ings = json.loads(r["ingredientes_json"])
        prohibida = False
        for item in ings:
            ing_nom = db.normalizar_ingrediente(item["ingrediente"])
            if any(_coincide_termino_exclusion(ex, ing_nom) for ex in excl_expandidas):
                prohibida = True
                break
        if prohibida:
            continue

        coincidencias_stock = sum(1 for item in ings if db.normalizar_ingrediente(item["ingrediente"]) in stock_set)
        costo_info = db.calcular_faltante_y_costo(
            ings, db_path=db_path, stock_map=stock_map, precios_map=precios_map, canales_map=canales_map
        )
        sin_precio = costo_info["items_sin_precio"]
        ahorro_stock = costo_info.get("ahorro_despensa_total", 0)
        es_legumbre = any(
            any(leg in item["ingrediente"].lower() for leg in ("lenteja", "poroto", "garbanzo"))
            and "porotos verdes" not in item["ingrediente"].lower()
            and "poroto verde" not in item["ingrediente"].lower()
            for item in ings
        )

        candidatas[tipo].append(
            {
                "id": r["id"],
                "nombre": r["nombre"],
                "tipo_comida": tipo,
                "energia": r["energia"],
                "kcal": r["kcal"],
                "proteina_g": r["proteina_g"],
                "carbo_g": r["carbo_g"],
                "grasa_g": r["grasa_g"],
                "es_legumbre": es_legumbre,
                "ingredientes": ings,
                "pasos": r["pasos"],
                "coincidencias_despensa": coincidencias_stock,
                "ahorro_despensa_clp": ahorro_stock,
                "costo_caja_clp": costo_info["costo_caja_total"],
                "costo_proporcional_clp": costo_info["costo_proporcional_total"],
                "costo_faltante_clp": costo_info["costo_caja_total"],
                "sin_precio_count": sin_precio,
            }
        )

    # Filtro híbrido por estación: prioriza recetas de `temporada` (o 'todo'/'sin_etiqueta')
    # y hace fallback al resto de candidatas válidas solo si un tipo tiene pocas opciones.
    temp_n = db.normalizar_ingrediente(temporada or "")
    for tipo in candidatas:
        candidatas[tipo].sort(
            key=lambda x: (
                x["sin_precio_count"] > 0,
                x["costo_caja_clp"] + (x["sin_precio_count"] * PENALIZACION_SIN_PRECIO_OPT) - x["ahorro_despensa_clp"],
                x["costo_proporcional_clp"],
                -x["proteina_g"],
            )
        )
        if temp_n and temp_n not in ("todo", "auto"):
            estacionales = []
            otras = []
            for rec_item in candidatas[tipo]:
                t_rec = db.inferir_temporada_receta(rec_item["nombre"], rec_item["ingredientes"])
                if t_rec in (temp_n, "todo"):
                    estacionales.append(rec_item)
                else:
                    otras.append(rec_item)
            if len(estacionales) >= min_candidatas_estacion:
                candidatas[tipo] = estacionales
            elif estacionales:
                candidatas[tipo] = estacionales + otras

    return candidatas


def seleccionar_top_k_para_ia(
    candidatas: dict[str, list[dict]],
    comidas_activas: list[str],
    req_nut: dict,
) -> dict[str, list[dict]]:
    """
    Pre-filtra un subconjunto diverso Top-K por tipo de comida para el prompt de Ollama.
    Evita timeouts en CPU cuando hay 80–300+ recetas activas y asegura variedad:
    despensa, económicas, alta proteína, legumbres y baja energía.
    """
    seleccionadas: dict[str, list[dict]] = {}
    for tipo in comidas_activas:
        lista = candidatas.get(tipo, [])
        k_max = TOP_K_POR_COMIDA.get(tipo, 12)
        if len(lista) <= k_max:
            seleccionadas[tipo] = list(lista)
            continue

        elegidas: list[dict] = []
        vistos: set[int] = set()

        def _agregar(sublista: list[dict], limite: int) -> None:
            agreg = 0
            for r in sublista:
                if len(elegidas) >= k_max or agreg >= limite:
                    break
                if r["id"] not in vistos:
                    elegidas.append(r)
                    vistos.add(r["id"])
                    agreg += 1

        con_desp = [r for r in lista if r.get("ahorro_despensa_clp", 0) > 0]
        con_desp.sort(key=lambda x: (-x["ahorro_despensa_clp"], x["costo_proporcional_clp"]))
        _agregar(con_desp, 4)

        por_costo = sorted(
            lista,
            key=lambda x: (
                x["sin_precio_count"] > 0,
                x["costo_caja_clp"] + x["sin_precio_count"] * PENALIZACION_SIN_PRECIO_OPT - x.get("ahorro_despensa_clp", 0),
                x["costo_proporcional_clp"],
            ),
        )
        _agregar(por_costo, 4)

        legumbres = [r for r in lista if r["es_legumbre"]]
        _agregar(legumbres, 4 if tipo == "almuerzo" else 2)

        bajas = [r for r in lista if r["energia"] == "baja"]
        _agregar(bajas, 4)

        por_prot = sorted(
            lista,
            key=lambda x: (
                x["sin_precio_count"] > 0,
                -x["proteina_g"],
                x["costo_proporcional_clp"],
            ),
        )
        _agregar(por_prot, 4)

        _agregar(lista, k_max)
        seleccionadas[tipo] = elegidas

    return seleccionadas


def calcular_factor_escala(kcal_base_dia: int, kcal_objetivo: int) -> float:
    """
    Si el total calórico base del día se aleja más de 8% del objetivo, devuelve un factor de porción
    acotado entre 0.80 y 1.45 en pasos de 0.05.
    """
    if kcal_base_dia <= 0 or kcal_objetivo <= 0:
        return 1.0
    ratio = kcal_objetivo / float(kcal_base_dia)
    if 0.92 <= ratio <= 1.08:
        return 1.0
    acotado = max(0.80, min(1.45, ratio))
    return round(acotado * 20) / 20.0


def _es_item_discreto(ingrediente: str, unidad: str) -> bool:
    return unidad.strip() == "unidad" and db.normalizar_ingrediente(ingrediente) in INGREDIENTES_DISCRETOS


@lru_cache(maxsize=8192)
def _estimar_kcal_ingrediente(ingrediente: str, cantidad: float, unidad: str) -> float:
    """Estima peso energético relativo de un ingrediente para repartir el escalado entre discretos y continuos."""
    ing_n = db.normalizar_ingrediente(ingrediente)
    gramos, _ = db.convertir_cantidad_puente(ing_n, float(cantidad), unidad, "g")
    if gramos is None:
        gramos, _ = db.convertir_cantidad_puente(ing_n, float(cantidad), unidad, "ml")
    if gramos is None:
        gramos = float(cantidad) * 100.0

    for entry in NUTRICION_LOCAL_100G:
        nom_e = _norm_texto(entry["nombre"])
        if ing_n == nom_e or _coincide_termino_exclusion(ing_n, nom_e):
            return max(1.0, (gramos / 100.0) * float(entry["kcal"]))
    return max(1.0, gramos * 1.2)


def _escalar_cantidad(ingrediente: str, cantidad: float, unidad: str, factor: float, objetivo: str) -> float:
    """
    Escala una cantidad de forma realista para cocinar:
    - Ítems discretos en unidad (huevo, pan, yogurt): SIEMPRE enteros >= 1 (nunca 2.5 huevos ni 1.25 yogurts).
    - Aceite: acotado a <=1.0x en déficit y <=1.15x en mantención/volumen.
    - Resto de unidades divisibles (ej. cebolla, pimentón): pasos limpios de 0.5 (o 0.25 si era cuarto).
    """
    ing_n = db.normalizar_ingrediente(ingrediente)
    u = unidad.strip()

    if _es_item_discreto(ing_n, u):
        return float(max(1, int(round(float(cantidad) * factor))))

    f_efectivo = factor
    if "aceite" in ing_n:
        f_efectivo = min(factor, 1.0) if objetivo == "deficit" else min(factor, 1.15)

    nueva = float(cantidad) * f_efectivo
    if u == "unidad":
        if float(cantidad) <= 0.35 and nueva < 0.45:
            return 0.25
        return max(0.5, round(nueva * 2) / 2.0)
    return round(nueva, 1)


def _evaluar_semana(
    dias_recetas: list[dict],
    comidas_activas: list[str],
    req_nut: dict,
    db_path: Path = db.DB_PATH,
    stock_map: dict[str, dict] | None = None,
    precios_map: dict[str, dict] | None = None,
    canales_map: dict[str, dict[str, dict]] | None = None,
    _ctx_condiciones: dict | None = None,
) -> tuple[list[dict], dict]:
    """
    Aplica escalado inteligente de porciones a los 7 días y calcula costos en memoria.
    """
    dias_nombres = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    objetivo = req_nut["objetivo"]
    kcal_meta = req_nut["kcal_objetivo"]

    dias_out = []
    acumulado_ing = {}

    for idx, elegidas in enumerate(dias_recetas):
        dia_nombre = dias_nombres[idx]
        kcal_base_dia = sum(elegidas[t]["kcal"] for t in comidas_activas)
        factor = calcular_factor_escala(kcal_base_dia, kcal_meta)

        comidas_dia = {}
        kcal_dia = 0
        prot_dia = 0
        carb_dia = 0
        grasa_dia = 0

        for tipo in comidas_activas:
            rec = elegidas[tipo]
            ings_orig = rec["ingredientes"]

            pesos_kcal = [_estimar_kcal_ingrediente(it["ingrediente"], it["cantidad"], it["unidad"]) for it in ings_orig]
            total_peso = sum(pesos_kcal) or 1.0

            kcal_fijos_esc = 0.0
            kcal_cont_base = 0.0
            cantidades_fijas = {}

            for i_it, it in enumerate(ings_orig):
                ing_n = db.normalizar_ingrediente(it["ingrediente"])
                u = str(it["unidad"]).strip()
                c_orig = float(it["cantidad"])
                w = pesos_kcal[i_it]

                if _es_item_discreto(ing_n, u) or "aceite" in ing_n:
                    c_esc = _escalar_cantidad(ing_n, c_orig, u, factor, objetivo)
                    cantidades_fijas[i_it] = c_esc
                    kcal_fijos_esc += w * (c_esc / c_orig if c_orig > 0 else 1.0)
                else:
                    kcal_cont_base += w

            if factor == 1.0 or kcal_cont_base <= 0:
                factor_cont = factor
            else:
                kcal_objetivo_rec = total_peso * factor
                factor_cont = (kcal_objetivo_rec - kcal_fijos_esc) / kcal_cont_base
                factor_cont = max(0.75, min(1.55, factor_cont))

            ings_escalados = []
            kcal_esc_total_est = 0.0
            ajuste_aceite_grasa = 0.0

            for i_it, it in enumerate(ings_orig):
                ing_n = db.normalizar_ingrediente(it["ingrediente"])
                u = str(it["unidad"]).strip()
                c_orig = float(it["cantidad"])
                w = pesos_kcal[i_it]

                if i_it in cantidades_fijas:
                    c_esc = cantidades_fijas[i_it]
                    if "aceite" in ing_n and factor > 1.0:
                        delta_ml = max(0.0, c_orig * factor - c_esc)
                        ajuste_aceite_grasa += delta_ml * 0.92
                else:
                    c_esc = _escalar_cantidad(ing_n, c_orig, u, factor_cont, objetivo)

                ratio_item = (c_esc / c_orig) if c_orig > 0 else 1.0
                kcal_esc_total_est += w * ratio_item

                c_mostrar = int(c_esc) if (u == "unidad" and float(c_esc).is_integer()) else c_esc
                ings_escalados.append(
                    {"ingrediente": it["ingrediente"], "cantidad": c_mostrar, "unidad": u}
                )
                cant_n, u_n = db.normalizar_unidad(float(c_esc), u)
                acumulado_ing[(ing_n, u_n)] = acumulado_ing.get((ing_n, u_n), 0.0) + cant_n

            factor_real = (kcal_esc_total_est / total_peso) if total_peso > 0 else factor
            kcal_r = max(50, int(round(rec["kcal"] * factor_real)))
            prot_r = max(1, int(round(rec["proteina_g"] * factor_real)))
            carb_r = max(0, int(round(rec["carbo_g"] * factor_real)))
            grasa_r = max(1, int(round(rec["grasa_g"] * factor_real - ajuste_aceite_grasa * 0.5)))

            comidas_dia[tipo] = {
                "id": rec["id"],
                "nombre": rec["nombre"],
                "energia": rec["energia"],
                "factor_porcion": round(factor_real, 2),
                "kcal": kcal_r,
                "proteina_g": prot_r,
                "carbo_g": carb_r,
                "grasa_g": grasa_r,
                "ingredientes": ings_escalados,
                "pasos": rec["pasos"],
            }
            kcal_dia += kcal_r
            prot_dia += prot_r
            carb_dia += carb_r
            grasa_dia += grasa_r

        dias_out.append(
            {
                "dia": dia_nombre,
                "factor_porcion": factor,
                "kcal_total": kcal_dia,
                "proteina_total_g": prot_dia,
                "carbo_total_g": carb_dia,
                "grasa_total_g": grasa_dia,
                "comidas": comidas_dia,
            }
        )

    requeridos = [
        {"ingrediente": n, "cantidad": c, "unidad": u}
        for (n, u), c in acumulado_ing.items()
    ]
    kw = dict(db_path=db_path, stock_map=stock_map, precios_map=precios_map, canales_map=canales_map)
    barato = db.calcular_faltante_y_costo(requeridos, preferir_canal=None, **kw)
    en_super = db.calcular_faltante_y_costo(requeridos, preferir_canal="supermercado", **kw)

    if _ctx_condiciones is not None:
        asig_bar = _asignar_con_ctx(barato.get("costo_super_caja", 0), barato.get("costo_no_super_caja", 0), _ctx_condiciones)
        asig_sup = _asignar_con_ctx(en_super.get("costo_super_caja", 0), en_super.get("costo_no_super_caja", 0), _ctx_condiciones)
    else:
        asig_bar = db.asignar_presupuesto_por_condiciones(
            barato.get("costo_super_caja", 0), barato.get("costo_no_super_caja", 0), db_path=db_path
        )
        asig_sup = db.asignar_presupuesto_por_condiciones(
            en_super.get("costo_super_caja", 0), en_super.get("costo_no_super_caja", 0), db_path=db_path
        )

    usar_super = (
        asig_bar["deficit_total"] > 0
        and asig_sup["deficit_total"] < asig_bar["deficit_total"]
    )
    compras = en_super if usar_super else barato
    asig_cond = asig_sup if usar_super else asig_bar

    items_super = {it["ingrediente"]: it for it in en_super["items"]}
    for it in compras["items"]:
        alt = items_super.get(it["ingrediente"])
        it["costo_super"] = alt.get("costo_caja") if alt else None
        it["canal_super"] = alt.get("canal") if alt else None
    compras["dual"] = {
        "costo_barato": barato["costo_caja_total"],
        "costo_super": en_super["costo_caja_total"],
        "diferencia": en_super["costo_caja_total"] - barato["costo_caja_total"],
        "modo_elegido": "supermercado" if usar_super else "barato",
        "items_sin_super": en_super.get("items_sin_super", 0),
    }
    compras["deficit_canal"] = asig_cond["deficit_total"]
    compras["deficit_super"] = asig_cond["deficit_super"]
    compras["deficit_no_super"] = asig_cond["deficit_no_super"]
    compras["cumple_condiciones_canal"] = asig_cond["cumple_condiciones_canal"]
    return dias_out, compras


def _construir_ctx_condiciones(db_path: Path, hoy=None) -> dict:
    """Precalcula en memoria el estado de cuentas, compromisos y condiciones para evitar I/O repetido en bucles."""
    import calendar
    from datetime import date as _date

    hoy = hoy or _date.today()
    dias_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    dias_restantes = max(1, dias_mes - hoy.day + 1)
    semanas_restantes = max(1.0, dias_restantes / 7.0)

    compromisos = db.obtener_estado_compromisos(hoy, db_path)
    reserva_pendiente = sum(c["pendiente_mes"] for c in compromisos)

    with db.get_connection(db_path) as conn:
        cuentas = conn.execute("SELECT id, nombre, tipo, saldo FROM cuentas ORDER BY id").fetchall()

    saldo_libre_total = 0
    reglas_cuentas = []
    for cta in cuentas:
        nombre_c = str(cta["nombre"])
        tipo_c = str(cta["tipo"])
        saldo_c = int(cta["saldo"])
        regla = db.obtener_condicion_cuenta(nombre_c, tipo_c)
        cats_perm = regla.get("categorias_permitidas") or []
        canales_perm = regla.get("canales_permitidos") or ["todos"]
        if not cats_perm:
            saldo_libre_total += saldo_c
        reglas_cuentas.append((nombre_c, tipo_c, saldo_c, regla, cats_perm, canales_perm))

    factor_libre = max(0.0, (saldo_libre_total - reserva_pendiente) / saldo_libre_total) if saldo_libre_total > 0 else 0.0

    cupo_super_sem = 0
    cupo_no_super_sem = 0
    cupo_total_sem = 0
    for _nombre_c, _tipo_c, saldo_c, _regla, cats_perm, canales_perm in reglas_cuentas:
        if cats_perm and "comida" not in cats_perm:
            continue
        saldo_util = int(saldo_c * factor_libre) if not cats_perm else saldo_c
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

    return {
        "cupo_super_sem": cupo_super_sem,
        "cupo_no_super_sem": cupo_no_super_sem,
        "cupo_total_sem": cupo_total_sem,
    }


def _asignar_con_ctx(costo_super_caja: int, costo_no_super_caja: int, ctx: dict) -> dict:
    rem_super_cap = ctx["cupo_super_sem"]
    rem_no_super_cap = ctx["cupo_no_super_sem"]
    rem_total_cap = ctx["cupo_total_sem"]

    cubierto_super = min(int(costo_super_caja), rem_super_cap)
    deficit_super = max(0, int(costo_super_caja) - cubierto_super)
    rem_total_cap = max(0, rem_total_cap - cubierto_super)
    usado_compartido_super = max(0, cubierto_super - max(0, ctx["cupo_super_sem"] - ctx["cupo_no_super_sem"]))
    rem_no_super_cap = max(0, rem_no_super_cap - usado_compartido_super)

    cubierto_no_super = min(int(costo_no_super_caja), rem_no_super_cap, rem_total_cap)
    deficit_no_super = max(0, int(costo_no_super_caja) - cubierto_no_super)
    deficit_total = deficit_super + deficit_no_super

    return {
        "presupuesto_semanal_comida": ctx["cupo_total_sem"],
        "cupo_super_semanal": ctx["cupo_super_sem"],
        "cupo_no_super_semanal": ctx["cupo_no_super_sem"],
        "costo_super_caja": int(costo_super_caja),
        "costo_no_super_caja": int(costo_no_super_caja),
        "deficit_super": deficit_super,
        "deficit_no_super": deficit_no_super,
        "deficit_total": deficit_total,
        "cumple_condiciones_canal": (deficit_total == 0),
    }


def _repite_comida_vecina(dias_recetas: list[dict], idx: int, tipo: str, rec_id: int) -> bool:
    if tipo not in ("almuerzo", "cena"):
        return False
    if idx > 0 and dias_recetas[idx - 1].get(tipo, {}).get("id") == rec_id:
        return True
    if idx + 1 < len(dias_recetas) and dias_recetas[idx + 1].get(tipo, {}).get("id") == rec_id:
        return True
    return False


def _conteo_repeticiones(dias_recetas: list[dict], tipo: str, rec_id: int, ignorar_idxs: set[int] | None = None) -> int:
    ign = ignorar_idxs or set()
    return sum(
        1 for i, d in enumerate(dias_recetas)
        if i not in ign and d.get(tipo, {}).get("id") == rec_id
    )


def _max_rep_permitido(tipo: str, total_candidatas: int) -> int:
    base = MAX_REPETICIONES_SEMANA.get(tipo, 3)
    if total_candidatas <= 0:
        return 7
    minimo_necesario = (7 + total_candidatas - 1) // total_candidatas
    return max(base, minimo_necesario)


def _contar_dias_legumbres(dias_recetas: list[dict], comidas_activas: list[str]) -> int:
    return sum(
        1 for d in dias_recetas
        if any(d[t].get("es_legumbre") for t in comidas_activas)
    )


def _contar_baja_energia(dias_recetas: list[dict], comidas_activas: list[str]) -> int:
    return sum(
        1 for d in dias_recetas for t in comidas_activas
        if d[t].get("energia") == "baja"
    )


def _costo_efectivo_opt(compras: dict) -> int:
    """Penaliza ítems sin precio y déficits de canal (ej. BAES solo supermercado) para evitar trampa de $0."""
    pen_canal = int(compras.get("deficit_canal", 0)) * 2 + int(compras.get("items_sin_super", 0)) * 1200
    return compras["costo_caja_total"] + (compras["items_sin_precio"] * PENALIZACION_SIN_PRECIO_OPT) + pen_canal


def _es_cambio_valido_estructura(
    dias_recetas: list[dict],
    indices: list[int],
    tipo: str,
    cand: dict,
    comidas_activas: list[str],
    candidatas: dict[str, list[dict]],
    min_legumbres: int,
    min_baja_energia: int,
) -> bool:
    """Verifica que reemplazar `indices` en `tipo` por `cand` respete variedad, no-consecutividad y pisos."""
    idx_set = set(indices)
    max_rep = _max_rep_permitido(tipo, len(candidatas.get(tipo, [])))

    rep_otras = _conteo_repeticiones(dias_recetas, tipo, cand["id"], ignorar_idxs=idx_set)
    if rep_otras + len(indices) > max_rep:
        return False

    if tipo in ("almuerzo", "cena"):
        for i in indices:
            if (i - 1) in idx_set or (i + 1) in idx_set:
                return False
            if i > 0 and (i - 1) not in idx_set and dias_recetas[i - 1][tipo]["id"] == cand["id"]:
                return False
            if i < 6 and (i + 1) not in idx_set and dias_recetas[i + 1][tipo]["id"] == cand["id"]:
                return False

    leg_antes = _contar_dias_legumbres(dias_recetas, comidas_activas)
    baja_antes = _contar_baja_energia(dias_recetas, comidas_activas)

    respaldo = [dias_recetas[i][tipo] for i in indices]
    for i in indices:
        dias_recetas[i][tipo] = cand
    leg_desp = _contar_dias_legumbres(dias_recetas, comidas_activas)
    baja_desp = _contar_baja_energia(dias_recetas, comidas_activas)
    for i, r_orig in zip(indices, respaldo):
        dias_recetas[i][tipo] = r_orig

    if leg_antes >= min_legumbres and leg_desp < min_legumbres:
        return False
    if baja_antes >= min_baja_energia and baja_desp < min_baja_energia:
        return False
    return True


MAX_EVALS_OPTIMIZADOR = 800
MAX_SEGUNDOS_OPTIMIZADOR = 12.0
TOLERANCIA_PRESUPUESTO_PCT = 0.45  # Margen relativo máximo (+45%) sobre el presupuesto semanal calculado


def _podar_candidatas_opt(candidatas: dict[str, list[dict]], comidas_activas: list[str], tope: int = 24) -> dict[str, list[dict]]:
    """Recorta candidatas por comida priorizando desembolso real en caja y aprovechamiento de despensa."""
    podadas: dict[str, list[dict]] = {}
    for tipo in comidas_activas:
        lista = candidatas.get(tipo, [])
        if len(lista) <= tope:
            podadas[tipo] = list(lista)
            continue
        elegidas: list[dict] = []
        vistos: set[int] = set()
        for sub in (
            sorted(lista, key=lambda x: (x["sin_precio_count"] > 0, x["costo_caja_clp"] - x.get("ahorro_despensa_clp", 0), x["costo_proporcional_clp"]))[:10],
            sorted([r for r in lista if r.get("es_legumbre")], key=lambda x: (x["sin_precio_count"] > 0, x["costo_caja_clp"]))[:4],
            sorted([r for r in lista if r.get("energia") == "baja"], key=lambda x: (x["sin_precio_count"] > 0, x["costo_caja_clp"]))[:4],
            sorted(lista, key=lambda x: (x["sin_precio_count"] > 0, -x["proteina_g"], x["costo_caja_clp"]))[:4],
            lista[:tope],
        ):
            for r in sub:
                if r["id"] not in vistos and len(elegidas) < tope:
                    elegidas.append(r)
                    vistos.add(r["id"])
        podadas[tipo] = elegidas
    return podadas


def optimizar_semana_post_ia(
    dias_recetas: list[dict],
    comidas_activas: list[str],
    candidatas: dict[str, list[dict]],
    req_nut: dict,
    presupuesto: int,
    db_path: Path = db.DB_PATH,
    stock_map: dict[str, dict] | None = None,
    precios_map: dict[str, dict] | None = None,
    canales_map: dict[str, dict[str, dict]] | None = None,
    min_legumbres: int = 2,
    min_baja_energia: int = 3,
    cancel_event=None,
) -> tuple[list[dict], dict, list[str]]:
    """
    Capa determinista en Python posterior a Ollama (100% en memoria, con presupuestos de tiempo/evaluaciones):
    1) Reparación estructural: elimina repeticiones excesivas/consecutivas y asegura legumbres y baja energía.
    2) Ajuste presupuestario y de canal duro: reduce desembolso y respeta restricciones por cuenta (ej. BAES).
    3) Refuerzo proteico (post-presupuesto): sube proteína en días bajos sin romper presupuesto ni canal.
    """
    if stock_map is None or precios_map is None or canales_map is None:
        st_db, pr_db, ch_db = db.cargar_contexto_costos(db_path=db_path)
        if stock_map is None:
            stock_map = st_db
        if precios_map is None:
            precios_map = pr_db
        if canales_map is None:
            canales_map = ch_db

    ctx_cond = _construir_ctx_condiciones(db_path)
    cands_opt = _podar_candidatas_opt(candidatas, comidas_activas, tope=24)

    t_inicio = time.monotonic()
    evals = 0

    def _eval(d_rec):
        nonlocal evals
        if cancel_event is not None and cancel_event.is_set():
            raise CanceladoError("Generación abortada por el usuario.")
        evals += 1
        return _evaluar_semana(
            d_rec, comidas_activas, req_nut, db_path,
            stock_map=stock_map, precios_map=precios_map, canales_map=canales_map,
            _ctx_condiciones=ctx_cond,
        )

    def _sin_presupuesto_opt() -> bool:
        return evals >= MAX_EVALS_OPTIMIZADOR or (time.monotonic() - t_inicio) >= MAX_SEGUNDOS_OPTIMIZADOR

    ajustes = []
    dias_out, compras = _eval(dias_recetas)

    hay_legumbres = any(r["es_legumbre"] for t in comidas_activas for r in candidatas.get(t, []))
    meta_leg = min_legumbres if hay_legumbres else 0
    hay_baja = any(r["energia"] == "baja" for t in comidas_activas for r in candidatas.get(t, []))
    meta_baja = min_baja_energia if hay_baja else 0

    # PASO 1: Reparación estructural
    reparaciones_est = 0

    for tipo in comidas_activas:
        if _sin_presupuesto_opt():
            break
        max_rep = _max_rep_permitido(tipo, len(candidatas.get(tipo, [])))
        for idx in range(7):
            if _sin_presupuesto_opt():
                break
            rec_act = dias_recetas[idx][tipo]
            choca_vecino = _repite_comida_vecina(dias_recetas, idx, tipo, rec_act["id"])
            excede_rep = _conteo_repeticiones(dias_recetas, tipo, rec_act["id"]) > max_rep
            if not (choca_vecino or excede_rep):
                continue

            mejor_cand = None
            mejor_score = None
            for cand in cands_opt[tipo]:
                if _sin_presupuesto_opt():
                    break
                if cand["id"] == rec_act["id"]:
                    continue
                if _repite_comida_vecina(dias_recetas, idx, tipo, cand["id"]):
                    continue
                if _conteo_repeticiones(dias_recetas, tipo, cand["id"], ignorar_idxs={idx}) + 1 > max_rep:
                    continue
                dias_recetas[idx][tipo] = cand
                _d_try, c_try = _eval(dias_recetas)
                dias_recetas[idx][tipo] = rec_act
                score = (
                    _costo_efectivo_opt(c_try),
                    c_try["costo_proporcional_total"],
                    len(c_try["items"]),
                    -c_try.get("ahorro_despensa_total", 0),
                )
                if mejor_score is None or score < mejor_score:
                    mejor_score = score
                    mejor_cand = cand

            if mejor_cand:
                dias_recetas[idx][tipo] = mejor_cand
                reparaciones_est += 1

    if meta_leg > 0 and not _sin_presupuesto_opt():
        for _ in range(meta_leg):
            if _contar_dias_legumbres(dias_recetas, comidas_activas) >= meta_leg or _sin_presupuesto_opt():
                break
            mejor_sw = None
            mejor_score = None
            for idx in range(7):
                if any(dias_recetas[idx][t]["es_legumbre"] for t in comidas_activas):
                    continue
                for tipo in comidas_activas:
                    leg_cands = [c for c in cands_opt[tipo] if c["es_legumbre"]]
                    if not leg_cands:
                        continue
                    rec_act = dias_recetas[idx][tipo]
                    for cand in leg_cands:
                        if _sin_presupuesto_opt():
                            break
                        if not _es_cambio_valido_estructura(
                            dias_recetas, [idx], tipo, cand, comidas_activas, candidatas, 0, meta_baja
                        ):
                            continue
                        dias_recetas[idx][tipo] = cand
                        d_try, c_try = _eval(dias_recetas)
                        dias_recetas[idx][tipo] = rec_act
                        score = (_costo_efectivo_opt(c_try), c_try["costo_proporcional_total"], -d_try[idx]["proteina_total_g"])
                        if mejor_score is None or score < mejor_score:
                            mejor_score = score
                            mejor_sw = (idx, tipo, cand)
            if not mejor_sw:
                break
            i_s, t_s, c_s = mejor_sw
            dias_recetas[i_s][t_s] = c_s
            reparaciones_est += 1

    if meta_baja > 0 and not _sin_presupuesto_opt():
        for _ in range(meta_baja):
            if _contar_baja_energia(dias_recetas, comidas_activas) >= meta_baja or _sin_presupuesto_opt():
                break
            mejor_sw = None
            mejor_score = None
            for idx in range(7):
                for tipo in comidas_activas:
                    if dias_recetas[idx][tipo]["energia"] == "baja":
                        continue
                    baja_cands = [c for c in cands_opt[tipo] if c["energia"] == "baja"]
                    if not baja_cands:
                        continue
                    rec_act = dias_recetas[idx][tipo]
                    for cand in baja_cands:
                        if _sin_presupuesto_opt():
                            break
                        if not _es_cambio_valido_estructura(
                            dias_recetas, [idx], tipo, cand, comidas_activas, candidatas, meta_leg, 0
                        ):
                            continue
                        dias_recetas[idx][tipo] = cand
                        d_try, c_try = _eval(dias_recetas)
                        dias_recetas[idx][tipo] = rec_act
                        score = (_costo_efectivo_opt(c_try), c_try["costo_proporcional_total"], -d_try[idx]["proteina_total_g"])
                        if mejor_score is None or score < mejor_score:
                            mejor_score = score
                            mejor_sw = (idx, tipo, cand)
            if not mejor_sw:
                break
            i_s, t_s, c_s = mejor_sw
            dias_recetas[i_s][t_s] = c_s
            reparaciones_est += 1

    if reparaciones_est > 0:
        dias_out, compras = _eval(dias_recetas)
        ajustes.append(f"Equilibrio estructural: {reparaciones_est} ajuste(s) para asegurar variedad, legumbres y comidas rápidas.")

    # PASO 2: Ajuste presupuestario con tolerancia porcentual relativa (+45%) sobre el presupuesto calculado
    techo_tolerancia = int(round(presupuesto * (1.0 + TOLERANCIA_PRESUPUESTO_PCT))) if presupuesto > 0 else 0
    if ((techo_tolerancia > 0 and compras["costo_caja_total"] > techo_tolerancia) or compras.get("deficit_canal", 0) > 0) and not _sin_presupuesto_opt():
        costo_antes_recorte = compras["costo_caja_total"]
        swaps_ppto = 0

        cands_baratas = {
            t: sorted(
                cands_opt[t],
                key=lambda x: (
                    x["sin_precio_count"] > 0,
                    x["costo_caja_clp"] - x.get("ahorro_despensa_clp", 0),
                    x["costo_proporcional_clp"],
                ),
            )[:8]
            for t in comidas_activas
        }

        def _receta_usa_ing(rec: dict, ing_canon: str) -> bool:
            return any(
                db.normalizar_ingrediente(it["ingrediente"], canonico=True) == ing_canon
                for it in rec.get("ingredientes", [])
            )

        for _ in range(25):
            if _sin_presupuesto_opt():
                break
            costo_actual = compras["costo_caja_total"]
            eff_actual = _costo_efectivo_opt(compras)
            if (techo_tolerancia <= 0 or costo_actual <= techo_tolerancia) and compras.get("deficit_canal", 0) <= 0:
                break

            # Paso 2A: Intentar eliminar en bloque los ingredientes más caros en caja (o sin precio)
            # que obligan a comprar envases enteros compartidos entre varias recetas.
            items_caros = sorted(
                compras.get("items", []),
                key=lambda it: (it.get("costo_caja") is None, int(it.get("costo_caja") or 0)),
                reverse=True,
            )[:5]
            eliminado_ing = False
            for it_caro in items_caros:
                if _sin_presupuesto_opt():
                    break
                ing_c = db.normalizar_ingrediente(it_caro["ingrediente"], canonico=True)
                slots_con_ing = [
                    (i_d, t_c)
                    for i_d in range(7)
                    for t_c in comidas_activas
                    if _receta_usa_ing(dias_recetas[i_d][t_c], ing_c)
                ]
                if not slots_con_ing or len(slots_con_ing) > 10:
                    continue
                respaldo_slots = [(i_d, t_c, dias_recetas[i_d][t_c]) for i_d, t_c in slots_con_ing]
                ok_todos = True
                for i_d, t_c in slots_con_ing:
                    reemplazo = None
                    for cand in cands_baratas[t_c]:
                        if _receta_usa_ing(cand, ing_c):
                            continue
                        if _es_cambio_valido_estructura(
                            dias_recetas, [i_d], t_c, cand, comidas_activas, candidatas, meta_leg, meta_baja
                        ):
                            reemplazo = cand
                            break
                    if reemplazo is None:
                        ok_todos = False
                        break
                    dias_recetas[i_d][t_c] = reemplazo

                if ok_todos:
                    d_try, c_try = _eval(dias_recetas)
                    if _costo_efectivo_opt(c_try) < eff_actual and (c_try["costo_caja_total"] <= costo_actual or it_caro.get("costo_caja") is None):
                        dias_out, compras = d_try, c_try
                        swaps_ppto += len(slots_con_ing)
                        eliminado_ing = True
                        break
                for i_d, t_c, r_orig in respaldo_slots:
                    dias_recetas[i_d][t_c] = r_orig

            if eliminado_ing:
                continue

            mejor_accion = None
            mejor_score = None

            for idx in range(7):
                if _sin_presupuesto_opt():
                    break
                for tipo in comidas_activas:
                    rec_actual = dias_recetas[idx][tipo]
                    for cand in cands_baratas[tipo]:
                        if _sin_presupuesto_opt():
                            break
                        if cand["id"] == rec_actual["id"]:
                            continue
                        if not _es_cambio_valido_estructura(
                            dias_recetas, [idx], tipo, cand, comidas_activas, candidatas, meta_leg, meta_baja
                        ):
                            continue

                        dias_recetas[idx][tipo] = cand
                        d_try, c_try = _eval(dias_recetas)
                        dias_recetas[idx][tipo] = rec_actual

                        nuevo_eff = _costo_efectivo_opt(c_try)
                        if nuevo_eff < eff_actual and c_try["costo_caja_total"] <= costo_actual:
                            prot_sem = sum(x["proteina_total_g"] for x in d_try)
                            score = (
                                nuevo_eff,
                                c_try["costo_proporcional_total"],
                                len(c_try["items"]),
                                -c_try.get("ahorro_despensa_total", 0),
                                -prot_sem,
                            )
                            if mejor_score is None or score < mejor_score:
                                mejor_score = score
                                mejor_accion = ("uno", [idx], tipo, cand)

            for tipo in comidas_activas:
                if _sin_presupuesto_opt():
                    break
                grupos: dict[int, list[int]] = {}
                for idx in range(7):
                    rid = dias_recetas[idx][tipo]["id"]
                    grupos.setdefault(rid, []).append(idx)

                listas_indices = [idxs for idxs in grupos.values() if 2 <= len(idxs) <= MAX_REPETICIONES_SEMANA.get(tipo, 3)]
                for indices in listas_indices:
                    for cand in cands_baratas[tipo]:
                        if _sin_presupuesto_opt():
                            break
                        if not _es_cambio_valido_estructura(
                            dias_recetas, indices, tipo, cand, comidas_activas, candidatas, meta_leg, meta_baja
                        ):
                            continue
                        respaldo = [dias_recetas[i][tipo] for i in indices]
                        if all(r["id"] == cand["id"] for r in respaldo):
                            continue
                        for i in indices:
                            dias_recetas[i][tipo] = cand
                        d_try, c_try = _eval(dias_recetas)
                        for i, r_orig in zip(indices, respaldo):
                            dias_recetas[i][tipo] = r_orig

                        nuevo_eff = _costo_efectivo_opt(c_try)
                        if nuevo_eff < eff_actual and c_try["costo_caja_total"] <= costo_actual:
                            prot_sem = sum(x["proteina_total_g"] for x in d_try)
                            score = (
                                nuevo_eff,
                                c_try["costo_proporcional_total"],
                                len(c_try["items"]),
                                -c_try.get("ahorro_despensa_total", 0),
                                -prot_sem,
                            )
                            if mejor_score is None or score < mejor_score:
                                mejor_score = score
                                mejor_accion = ("bloque", indices, tipo, cand)

            if not mejor_accion:
                break

            _modo, idxs_s, tipo_s, cand_s = mejor_accion
            for i in idxs_s:
                dias_recetas[i][tipo_s] = cand_s
            dias_out, compras = _eval(dias_recetas)
            swaps_ppto += len(idxs_s)

        if swaps_ppto > 0:
            ajustes.append(
                f"Ajuste presupuestario duro: {swaps_ppto} cambio(s) de plato redujeron el desembolso en caja "
                f"de ${costo_antes_recorte:,} a ${compras['costo_caja_total']:,} manteniendo variedad."
            )
        if techo_tolerancia > 0 and compras["costo_caja_total"] > techo_tolerancia:
            pct_exc = int(round(((compras["costo_caja_total"] - presupuesto) / float(presupuesto)) * 100))
            ajustes.append(
                f"ALERTA PRESUPUESTO (+{pct_exc}%): Incluso optimizando variedad y envases (${compras['costo_caja_total']:,} en caja) "
                f"supera el techo con tolerancia (+{int(TOLERANCIA_PRESUPUESTO_PCT * 100)}%: ${techo_tolerancia:,} sobre base ${presupuesto:,})."
            )
        elif presupuesto > 0 and compras["costo_caja_total"] > presupuesto:
            pct_exc = int(round(((compras["costo_caja_total"] - presupuesto) / float(presupuesto)) * 100))
            ajustes.append(
                f"Presupuesto dentro de tolerancia (+{pct_exc}%): ${compras['costo_caja_total']:,} en caja "
                f"(base ${presupuesto:,}, techo +{int(TOLERANCIA_PRESUPUESTO_PCT * 100)}%: ${techo_tolerancia:,})."
            )
        if compras.get("deficit_canal", 0) > 0:
            ajustes.append(
                f"ALERTA CONDICIÓN DE CUENTA: Quedan ${compras['deficit_canal']:,} sin cubrir por restricciones de canal "
                f"(super=${compras.get('deficit_super', 0):,}, no-super=${compras.get('deficit_no_super', 0):,})."
            )

    # PASO 3: Refuerzo proteico (post-presupuesto)
    if req_nut["objetivo"] in ("deficit", "volumen") and not _sin_presupuesto_opt():
        piso_prot = int(req_nut["proteina_objetivo_g"] * 0.85)
        swaps_prot = 0
        for idx in range(7):
            if _sin_presupuesto_opt():
                break
            if dias_out[idx]["proteina_total_g"] >= piso_prot:
                continue
            mejor_cand = None
            mejor_tipo = None
            mejor_prot = dias_out[idx]["proteina_total_g"]
            costo_actual = compras["costo_caja_total"]
            sin_p_actual = compras["items_sin_precio"]
            techo_ppto = techo_tolerancia if (techo_tolerancia > 0 and costo_actual <= techo_tolerancia) else costo_actual

            for tipo in comidas_activas:
                rec_actual = dias_recetas[idx][tipo]
                for cand in cands_opt[tipo]:
                    if _sin_presupuesto_opt():
                        break
                    if cand["id"] == rec_actual["id"] or cand["proteina_g"] <= rec_actual["proteina_g"]:
                        continue
                    if not _es_cambio_valido_estructura(
                        dias_recetas, [idx], tipo, cand, comidas_activas, candidatas, meta_leg, meta_baja
                    ):
                        continue
                    dias_recetas[idx][tipo] = cand
                    d_try, c_try = _eval(dias_recetas)
                    dias_recetas[idx][tipo] = rec_actual

                    cabe_ppto = (presupuesto <= 0) or (c_try["costo_caja_total"] <= techo_ppto)
                    no_empeora_sin_p = c_try["items_sin_precio"] <= sin_p_actual
                    if cabe_ppto and no_empeora_sin_p and d_try[idx]["proteina_total_g"] > mejor_prot:
                        mejor_prot = d_try[idx]["proteina_total_g"]
                        mejor_cand = cand
                        mejor_tipo = tipo

            if mejor_cand and mejor_tipo:
                dias_recetas[idx][mejor_tipo] = mejor_cand
                dias_out, compras = _eval(dias_recetas)
                swaps_prot += 1

        if swaps_prot > 0:
            ajustes.append(
                f"Refuerzo proteico ({req_nut['objetivo']}): {swaps_prot} plato(s) mejorado(s) dentro del presupuesto "
                f"para acercar la meta de {req_nut['proteina_objetivo_g']}g/día."
            )

    if _sin_presupuesto_opt():
        ajustes.append(f"Optimización acotada ({evals} evaluaciones) para mantener tiempos de respuesta ágiles.")

    if compras.get("ahorro_despensa_total", 0) > 0:
        ajustes.append(
            f"Despensa aprovechada: ahorras aprox. ${compras['ahorro_despensa_total']:,} usando stock que ya tienes en casa."
        )

    if compras["items_sin_precio"] > 0:
        ajustes.append(
            f"AVISO PRECIOS: Hay {compras['items_sin_precio']} ingrediente(s) sin precio registrado en la lista de compras; "
            f"el desembolso real en caja será mayor al total mostrado."
        )

    return dias_out, compras, ajustes


def generar_plan_con_ia(
    modelo: str,
    hooks_extra_reglas: list[str] | None = None,
    db_path: Path = db.DB_PATH,
    cancel_event=None,
    on_progress=None,
) -> None:
    """
    Orquesta la generación semanal:
    1) Carga despensa y precios en memoria una sola vez y filtra recetas válidas.
    2) Pre-filtra un Top-K diverso por comida (con ingredientes resumidos y ahorro de despensa) para Ollama.
    3) Ejecuta reparación estructural, ajuste presupuestario anti-trampa y refuerzo proteico en Python.
    """
    def _prog(pct: int, msg: str) -> None:
        if on_progress is not None:
            on_progress(pct, msg)

    def _chk_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise CanceladoError("Generación abortada por el usuario.")

    _chk_cancel()
    _prog(8, "Cargando presupuesto, despensa y precios...")
    resumen = db.calcular_presupuesto_semanal(db_path=db_path)
    presupuesto = resumen["presupuesto_semanal_comida"]
    cfg = db.obtener_config_dieta(db_path=db_path)
    comidas_activas = cfg["comidas_activas"]
    ventana_ayuno = cfg.get("ventana_ayuno", "")
    min_legumbres = int(cfg.get("min_dias_legumbres", 2) or 2)
    min_baja_energia = int(cfg.get("min_comidas_baja_energia", 3) or 3)
    req_nut = db.calcular_requerimientos_nutricionales(db_path=db_path)
    zona = db.obtener_zona_precios(db_path=db_path)

    stock_map, precios_map, canales_map = db.cargar_contexto_costos(db_path=db_path)

    with db.get_connection(db_path) as conn:
        exclusiones = [r["valor"] for r in conn.execute("SELECT valor FROM preferencias WHERE tipo='exclusion'").fetchall()]

    despensa_txt = [
        f"{nom} ({round(info['cantidad'], 2)} {info['unidad']})"
        for nom, info in sorted(stock_map.items())
    ]

    candidatas = filtrar_recetas_candidatas(
        exclusiones,
        comidas_activas,
        db_path=db_path,
        stock_map=stock_map,
        precios_map=precios_map,
        canales_map=canales_map,
        temporada=zona.get("epoca_resuelta"),
    )
    for tipo, lista in candidatas.items():
        if not lista:
            raise ValueError(f"No hay recetas disponibles para '{tipo}' tras aplicar tus exclusiones.")

    top_k = seleccionar_top_k_para_ia(candidatas, comidas_activas, req_nut)

    catalogo_prompt = {}
    mapa_recetas = {}
    for tipo, lista in candidatas.items():
        for r in lista:
            mapa_recetas[r["id"]] = r

    for tipo, lista in top_k.items():
        catalogo_prompt[tipo] = []
        for r in lista:
            ings_clave = [
                db.normalizar_ingrediente(i["ingrediente"])
                for i in r["ingredientes"]
                if db.normalizar_ingrediente(i["ingrediente"]) != "aceite"
            ][:5]
            catalogo_prompt[tipo].append(
                {
                    "id": r["id"],
                    "nombre": r["nombre"],
                    "ings": ings_clave,
                    "energia": r["energia"],
                    "kcal": r["kcal"],
                    "prot_g": r["proteina_g"],
                    "legumbre": r["es_legumbre"],
                    "ahorro_stock": r["ahorro_despensa_clp"],
                    "costo_caja": r["costo_caja_clp"],
                    "costo_prop": r["costo_proporcional_clp"],
                    "sin_precio": r["sin_precio_count"],
                }
            )

    ejemplo_dia = {"dia": "Lunes"}
    for c in comidas_activas:
        ejemplo_dia[f"{c}_id"] = catalogo_prompt[c][0]["id"]

    reglas_mods = "\n".join(f"- {reg}" for reg in (hooks_extra_reglas or []))
    ubicacion = f"{zona['ciudad']}, {zona['pais']}" if zona["ciudad"] else zona["pais"]

    prompt = f"""Eres un planificador nutricional y económico estricto.
Ubicación y temporada: {ubicacion} ({zona['epoca_resuelta']}).
Objetivo físico: {req_nut['objetivo'].upper()}
Metas diarias: {req_nut['kcal_objetivo']} kcal | Prot: {req_nut['proteina_objetivo_g']}g | Carb: {req_nut['carbo_objetivo_g']}g | Grasa: {req_nut['grasa_objetivo_g']}g.
Horario: {ventana_ayuno}. Comidas diarias: {', '.join(comidas_activas)}.
Presupuesto semanal MAXIMO en caja: ${presupuesto} {zona['moneda']}.
Despensa disponible: {', '.join(despensa_txt) if despensa_txt else 'Vacía'}.

Reglas obligatorias:
1. NO inventes platos nuevos. Selecciona ÚNICAMENTE los 'id' del catálogo.
2. Arma los 7 días (Lunes a Domingo), asignando un ID válido para cada comida ({', '.join(comidas_activas)}).
3. Reutiliza ingredientes ('ings') entre platos de la semana y aprovecha los que tienen mayor 'ahorro_stock' para comprar menos ítems.
4. Prefiere recetas con 'sin_precio': 0 y menor 'costo_caja' (desembolso real en caja), cuadrando proteína={req_nut['proteina_objetivo_g']}g/día.
5. Incluye al menos {min_legumbres} días con 'legumbre': true, al menos {min_baja_energia} platos de 'energia': 'baja', y no repitas almuerzo ni cena dos días seguidos.
{reglas_mods}

CATÁLOGO DE RECETAS VÁLIDAS (Top-K prefiltrado):
{json.dumps(catalogo_prompt, ensure_ascii=False)}

Responde ÚNICAMENTE con un JSON válido:
{{
  "dias": [
    {json.dumps(ejemplo_dia, ensure_ascii=False)}
  ]
}}"""

    _chk_cancel()
    _prog(22, f"Enviando catálogo Top-K a {modelo}...")

    def _on_tok(chars: int) -> None:
        # Avance estimado entre 25% y 78% según caracteres recibidos del JSON (~700 chars típico)
        pct = min(78, 25 + int((chars / 750.0) * 53))
        _prog(pct, f"Generando menú con {modelo} ({chars} caracteres)...")

    seleccion = _llamar_ollama_json(
        {
            "model": modelo,
            "prompt": prompt,
            "format": "json",
            "stream": True,
            "keep_alive": 0,
            "options": {"temperature": 0.2, "num_predict": 650},
        },
        timeout=600,
        cancel_event=cancel_event,
        on_token=_on_tok,
    )
    _chk_cancel()
    _prog(82, "Optimizando presupuesto, variedad y proteína en Python...")

    dias_raw = seleccion.get("dias", [])
    if not dias_raw:
        raise ValueError("El modelo devolvió un plan vacío.")

    dias_recetas = []
    for idx in range(7):
        d_in = dias_raw[idx] if idx < len(dias_raw) else dias_raw[-1]
        elegidas = {}
        for idx_c, tipo in enumerate(comidas_activas):
            rec_id = d_in.get(f"{tipo}_id") or d_in.get(tipo)
            rec = mapa_recetas.get(rec_id)
            if not rec or rec["tipo_comida"] != tipo:
                lista_c = top_k[tipo]
                rec = lista_c[(idx + idx_c) % len(lista_c)]
            elegidas[tipo] = rec
        dias_recetas.append(elegidas)

    dias_finales, compras, ajustes = optimizar_semana_post_ia(
        dias_recetas,
        comidas_activas,
        candidatas,
        req_nut,
        presupuesto,
        db_path=db_path,
        stock_map=stock_map,
        precios_map=precios_map,
        canales_map=canales_map,
        min_legumbres=min_legumbres,
        min_baja_energia=min_baja_energia,
        cancel_event=cancel_event,
    )

    plan_final = {
        "comidas_activas": comidas_activas,
        "ventana_ayuno": ventana_ayuno,
        "objetivo": req_nut["objetivo"],
        "kcal_meta": req_nut["kcal_objetivo"],
        "proteina_meta_g": req_nut["proteina_objetivo_g"],
        "carbo_meta_g": req_nut["carbo_objetivo_g"],
        "grasa_meta_g": req_nut["grasa_objetivo_g"],
        "zona": f"{ubicacion} ({zona['epoca_resuelta']})",
        "presupuesto_semanal": presupuesto,
        "presupuesto_techo_tolerancia": int(round(presupuesto * (1.0 + TOLERANCIA_PRESUPUESTO_PCT))) if presupuesto > 0 else 0,
        "tolerancia_presupuesto_pct": int(round(TOLERANCIA_PRESUPUESTO_PCT * 100)),
        "costo_caja_semanal": compras["costo_caja_total"],
        "costo_proporcional_semanal": compras["costo_proporcional_total"],
        "ahorro_despensa_semanal": compras.get("ahorro_despensa_total", 0),
        "items_sin_precio": compras["items_sin_precio"],
        "presupuesto_cumplido": (presupuesto <= 0) or (compras["costo_caja_total"] <= int(round(presupuesto * (1.0 + TOLERANCIA_PRESUPUESTO_PCT)))),
        "ajustes_automaticos": ajustes,
        "dias": dias_finales,
    }

    _chk_cancel()
    _prog(95, "Guardando plan semanal en SQLite...")
    with db.get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO plan_semanal (fecha_creacion, presupuesto_asignado, plan_json, compras_json) VALUES (?, ?, ?, ?)",
            (
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                presupuesto,
                json.dumps(plan_final, ensure_ascii=False),
                json.dumps(compras, ensure_ascii=False),
            ),
        )


def calcular_macros_ingredientes(ingredientes: list[dict]) -> dict:
    """
    Calcula kcal, proteína, carbohidratos y grasa totales de una lista de ingredientes
    usando NUTRICION_LOCAL_100G y el puente unidad <-> g/ml de db.py.
    Reporta explícitamente qué ingredientes no se encontraron para que el usuario no trabaje a ciegas.
    """
    kcal_tot = 0.0
    prot_tot = 0.0
    carb_tot = 0.0
    grasa_tot = 0.0
    reconocidos = []
    sin_datos = []

    for item in ingredientes:
        nom = db.normalizar_ingrediente(item.get("ingrediente", ""))
        if not nom:
            continue
        try:
            cant = float(item.get("cantidad", 0))
        except (ValueError, TypeError):
            continue
        u = str(item.get("unidad", "g")).strip()
        if cant <= 0:
            continue

        # Convertir a gramos (o ml equivalente para líquidos)
        gramos, _ = db.convertir_cantidad_puente(nom, cant, u, "g")
        if gramos is None:
            gramos, _ = db.convertir_cantidad_puente(nom, cant, u, "ml")

        # Buscar entrada nutricional más específica
        match = None
        for entry in NUTRICION_LOCAL_100G:
            en_n = _norm_texto(entry["nombre"])
            if nom == en_n or en_n.startswith(nom + " ") or _coincide_termino_exclusion(nom, en_n):
                match = entry
                break
        if match is None:
            # Segundo intento por palabra significativa más larga (ej: "tomate larga vida" -> "tomate")
            tokens = sorted([t for t in nom.split() if len(t) >= 4], key=len, reverse=True)
            for tok in tokens:
                for entry in NUTRICION_LOCAL_100G:
                    if _coincide_termino_exclusion(tok, _norm_texto(entry["nombre"])):
                        match = entry
                        break
                if match:
                    break

        if match is None or gramos is None:
            sin_datos.append(nom)
            continue

        factor = gramos / 100.0
        kcal_tot += float(match["kcal"]) * factor
        prot_tot += float(match["prot"]) * factor
        carb_tot += float(match["carb"]) * factor
        grasa_tot += float(match["grasa"]) * factor
        reconocidos.append(nom)

    return {
        "kcal": int(round(kcal_tot)),
        "proteina_g": int(round(prot_tot)),
        "carbo_g": int(round(carb_tot)),
        "grasa_g": int(round(grasa_tot)),
        "reconocidos": reconocidos,
        "sin_datos": sin_datos,
    }


def importar_recetas_desde_datos(data, db_path: Path = db.DB_PATH) -> dict:
    """
    Importa una lista de recetas (o {'recetas': [...]}) validando campos, normalizando ingredientes
    y auto-calculando macros si faltan o vienen en 0.
    """
    lista = data.get("recetas", []) if isinstance(data, dict) else data
    if not isinstance(lista, list) or not lista:
        raise ValueError("El archivo JSON debe contener una lista de recetas (o un objeto con clave 'recetas').")

    guardadas = 0
    errores = []
    for idx, r in enumerate(lista, start=1):
        try:
            nombre = str(r.get("nombre", "")).strip()
            tipo = str(r.get("tipo_comida", "almuerzo")).strip().lower()
            energia = str(r.get("energia", "normal")).strip().lower()
            ings_raw = r.get("ingredientes") or []
            try:
                import normalizador_recetas as _nr
                ings = [x for x in (_nr.normalizar_ingrediente_item(it) for it in ings_raw) if x]
            except Exception:
                ings = ings_raw
            pasos = str(r.get("pasos", "")).strip()

            kcal = int(round(float(r.get("kcal", 0) or 0)))
            prot = int(round(float(r.get("proteina_g", 0) or 0)))
            carb = int(round(float(r.get("carbo_g", 0) or 0)))
            grasa = int(round(float(r.get("grasa_g", 0) or 0)))

            if kcal <= 0:
                calc = calcular_macros_ingredientes(ings)
                kcal = calc["kcal"]
                prot = prot or calc["proteina_g"]
                carb = carb or calc["carbo_g"]
                grasa = grasa or calc["grasa_g"]

            db.agregar_receta(
                nombre=nombre,
                tipo_comida=tipo,
                energia=energia,
                kcal=kcal,
                proteina_g=prot,
                carbo_g=carb,
                grasa_g=grasa,
                ingredientes=ings,
                pasos=pasos,
                respetar_bloqueada=False,
                sobrescribir=True,
                db_path=db_path,
            )
            guardadas += 1
        except Exception as e:
            errores.append(f"Receta #{idx}: {e}")

    return {"guardadas": guardadas, "errores": errores}


def sugerir_receta_borrador_ia(
    tipo_comida: str,
    pista: str,
    modelo: str,
    db_path: Path = db.DB_PATH,
) -> dict:
    """
    Pide a Ollama UN solo borrador de receta práctica y realista (nunca la guarda automáticamente),
    bloquea cualquier exclusión activa y recalcula macros reales en Python desde los ingredientes.
    """
    tipo = tipo_comida.strip().lower()
    if tipo not in db.COMIDAS_POSIBLES:
        tipo = "almuerzo"

    zona = db.obtener_zona_precios(db_path=db_path)
    req_nut = db.calcular_requerimientos_nutricionales(db_path=db_path)

    with db.get_connection(db_path) as conn:
        exclusiones = [r["valor"] for r in conn.execute("SELECT valor FROM preferencias WHERE tipo='exclusion'").fetchall()]
        despensa = [r["ingrediente"] for r in conn.execute("SELECT ingrediente FROM despensa WHERE cantidad > 0").fetchall()]
        con_precio = [r["ingrediente"] for r in conn.execute("SELECT ingrediente FROM precios ORDER BY ingrediente LIMIT 40").fetchall()]

    excl_expandidas = expandir_exclusiones(exclusiones)
    # Filtrar lista de ingredientes sugeridos quitando exclusiones
    disponibles = []
    for ing in despensa + con_precio:
        ing_n = db.normalizar_ingrediente(ing)
        if not ing_n or ing_n in disponibles:
            continue
        if any(_coincide_termino_exclusion(ex, ing_n) for ex in excl_expandidas):
            continue
        disponibles.append(ing_n)

    pista_txt = pista.strip() or f"plato casero rico y práctico para {tipo}"
    ubic = f"{zona['ciudad']}, {zona['pais']}" if zona["ciudad"] else zona["pais"]

    prompt = (
        f"Crea UNA receta casera real, apetitosa y coherente de cocina habitual en {ubic} ({zona['epoca_resuelta']}).\n"
        f"Tipo de comida: {tipo}. Objetivo nutricional: {req_nut['objetivo']}.\n"
        f"Pedido del usuario: {pista_txt}.\n"
        f"Ingredientes disponibles/locales preferentes: {', '.join(disponibles[:25]) if disponibles else 'ingredientes comunes'}.\n"
        f"PROHIBIDOS (nunca usar): {', '.join(exclusiones) if exclusiones else 'ninguno'}.\n"
        f"Reglas: 1 porción individual realista, combinaciones normales (NUNCA mezclas raras), "
        f"unidades SOLO en g, ml o unidad, nombres simples en singular/minúsculas sin paréntesis.\n"
        f'Responde SOLO JSON: {{"nombre":"...","tipo_comida":"{tipo}","energia":"normal","ingredientes":[{{"ingrediente":"pechuga de pollo","cantidad":180,"unidad":"g"}}],"pasos":"2 frases breves."}}'
    )

    data = _llamar_ollama_json(
        {
            "model": modelo,
            "prompt": prompt,
            "format": "json",
            "stream": False,
            "keep_alive": 0,
            "options": {"temperature": 0.35, "num_predict": 380},
        },
        timeout=300,
    )

    ings_raw = data.get("ingredientes") or []
    ings_limpios = []
    for it in ings_raw:
        nom = db.normalizar_ingrediente(it.get("ingrediente", ""))
        if not nom:
            continue
        if any(_coincide_termino_exclusion(ex, nom) for ex in excl_expandidas):
            continue
        try:
            cant = float(it.get("cantidad", 0))
        except (ValueError, TypeError):
            continue
        if cant <= 0:
            continue
        u = str(it.get("unidad", "g")).strip()
        if u not in db.UNIDADES_VALIDAS:
            u = "g"
        ings_limpios.append({"ingrediente": nom, "cantidad": round(cant, 2), "unidad": u})

    if not ings_limpios:
        raise ValueError("Ollama no devolvió ingredientes válidos (o chocaron con tus exclusiones). Intenta con otra pista.")

    macros = calcular_macros_ingredientes(ings_limpios)
    energia = str(data.get("energia", "normal")).strip().lower()
    if energia not in ("baja", "normal"):
        energia = "normal"

    return {
        "nombre": str(data.get("nombre", "")).strip() or f"Receta sugerida ({tipo})",
        "tipo_comida": tipo,
        "energia": energia,
        "kcal": macros["kcal"],
        "proteina_g": macros["proteina_g"],
        "carbo_g": macros["carbo_g"],
        "grasa_g": macros["grasa_g"],
        "sin_datos_macros": macros["sin_datos"],
        "ingredientes": ings_limpios,
        "pasos": str(data.get("pasos", "")).strip(),
    }
