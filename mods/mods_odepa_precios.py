import json
import re
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime

try:
    import db as _db_mod
except Exception:
    _db_mod = None

MOD_NAME = "ODEPA Precios al Consumidor (Chile · Dietético)"
MOD_DESC = (
    "Consulta precios reales semanales desde ODEPA (datos.odepa.gob.cl, API CKAN) "
    "priorizando cortes/lácteos acordes al objetivo (déficit, mantención o volumen) y menor precio real."
)

CKAN_BASE = "https://datos.odepa.gob.cl/api/3/action"
DATASET_ID = "precios-consumidor"
FALLBACK_RESOURCE_2026 = "9f885df4-afeb-4b75-8bab-9334f79db00f"
USER_AGENT = "OrganizadorLocalUbuntu/1.0 (+ODEPA-CKAN)"

CIUDAD_A_REGION = {
    "arica": "arica",
    "coquimbo": "coquimbo",
    "la serena": "coquimbo",
    "ovalle": "coquimbo",
    "valparaiso": "valparaiso",
    "vina del mar": "valparaiso",
    "san antonio": "valparaiso",
    "quilpue": "valparaiso",
    "villa alemana": "valparaiso",
    "quillota": "valparaiso",
    "concon": "valparaiso",
    "los andes": "valparaiso",
    "san felipe": "valparaiso",
    "santiago": "metropolitana",
    "providencia": "metropolitana",
    "maipu": "metropolitana",
    "puente alto": "metropolitana",
    "las condes": "metropolitana",
    "nunoa": "metropolitana",
    "la florida": "metropolitana",
    "metropolitana": "metropolitana",
    "talca": "maule",
    "curico": "maule",
    "linares": "maule",
    "maule": "maule",
    "chillan": "nuble",
    "nuble": "nuble",
    "concepcion": "biobio",
    "talcahuano": "biobio",
    "los angeles": "biobio",
    "coronel": "biobio",
    "biobio": "biobio",
    "temuco": "araucania",
    "villarrica": "araucania",
    "araucania": "araucania",
    "puerto montt": "los lagos",
    "osorno": "los lagos",
    "castro": "los lagos",
    "los lagos": "los lagos",
}

# Alias base (mantención / volumen)
ALIAS_PRODUCTOS = {
    "aceite": [(["aceite", "vegetal"], ["oliva"]), (["aceite", "maravilla"], ["oliva"])],
    "arroz": [(["arroz"], ["harina", "leche", "integral"]), (["arroz"], ["harina", "leche"])],
    "arroz integral": [(["arroz", "integral"], []), (["arroz"], ["harina", "leche"])],
    "lentejas": [(["lenteja"], [])],
    "porotos": [(["poroto"], ["verde", "granado"])],
    "garbanzos": [(["garbanzo"], [])],
    "tallarines": [(["spaghetti"], []), (["tallarin"], []), (["fideo"], [])],
    "fideos": [(["spaghetti"], []), (["fideo"], []), (["tallarin"], [])],
    "pechuga de pollo": [(["pechuga", "pollo"], []), (["pollo", "pechuga"], [])],
    "trutro de pollo": [(["trutro", "pollo"], []), (["pollo", "trutro"], [])],
    "pollo": [(["pollo", "entero"], []), (["trutro", "pollo"], []), (["pechuga", "pollo"], [])],
    "posta": [(["posta", "rosada"], []), (["posta", "negra"], []), (["posta"], [])],
    "carne molida": [(["molida"], ["pavo"]), (["posta"], [])],
    "huevo": [(["huevo"], [])],
    "leche": [(["leche", "liquida"], ["condensada", "polvo"]), (["leche"], ["condensada", "polvo"])],
    "yogurt": [(["yogurt"], []), (["yoghurt"], [])],
    "quesillo": [(["quesillo"], []), (["queso", "fresco"], [])],
    "queso": [(["queso", "gauda"], []), (["queso"], ["crema", "rallado", "quesillo"])],
    "pan": [(["pan", "corriente"], []), (["pan", "marraqueta"], []), (["marraqueta"], []), (["hallulla"], [])],
    "papa": [(["papa"], ["frita", "dulce", "camote"])],
    "tomate": [(["tomate"], ["salsa", "concentrado", "cherry"])],
    "salsa de tomate": [(["salsa", "tomate"], [])],
    "cebolla": [(["cebolla"], ["cebollin", "morada"]), (["cebolla"], ["cebollin"])],
    "zanahoria": [(["zanahoria"], [])],
    "zapallo": [(["zapallo"], ["italiano"])],
    "zapallo italiano": [(["zapallo", "italiano"], [])],
    "repollo": [(["repollo"], [])],
    "acelga": [(["acelga"], [])],
    "espinaca": [(["espinaca"], [])],
    "lechuga": [(["lechuga"], [])],
    "brocoli": [(["brocoli"], [])],
    "pimenton": [(["pimenton"], []), (["pimiento"], [])],
    "platano": [(["platano"], [])],
    "manzana": [(["manzana"], [])],
    "naranja": [(["naranja"], [])],
    "palta": [(["palta"], [])],
    "pepino": [(["pepino", "ensalada"], []), (["pepino"], ["dulce"])],
    "avena tradicional": [(["avena"], [])],
    "avena": [(["avena"], [])],
    # Variedad regional Zona Central / ferias de Chile
    "porotos verdes": [(["poroto", "verde"], [])],
    "poroto verde": [(["poroto", "verde"], [])],
    "choclo": [(["choclo"], ["congelado"])],
    "betarraga": [(["betarraga"], [])],
    "coliflor": [(["coliflor"], [])],
    "alcachofa": [(["alcachofa"], [])],
    "arvejas": [(["arveja"], ["partida", "seca", "conserva", "enlatada"]), (["arveja"], ["partida"])],
    "habas": [(["haba"], [])],
    "apio": [(["apio"], [])],
    "ajo": [(["ajo"], [])],
    "limon": [(["limon"], [])],
    "durazno": [(["durazno"], ["conserva", "enlatado"])],
    "nectarin": [(["nectarin"], [])],
    "sandia": [(["sandia"], [])],
    "melon": [(["melon"], [])],
    "frutilla": [(["frutilla"], [])],
    "uva": [(["uva"], ["pasa"])],
    "pera": [(["pera"], ["conserva"])],
    "ciruela": [(["ciruela"], ["deshidratada", "seca"])],
    "kiwi": [(["kiwi"], [])],
    "mandarina": [(["mandarina"], [])],
    "clementina": [(["clementina"], [])],
    "pechuga de pavo": [(["pechuga", "pavo"], []), (["pavo"], ["molida"])],
    "lomo de cerdo": [(["lomo", "cerdo"], []), (["pulpa", "cerdo"], [])],
    "pulpa de cerdo": [(["pulpa", "cerdo"], []), (["cerdo"], ["costillar", "chuleta"])],
    "mote": [(["mote"], [])],
    "quinoa": [(["quinoa"], []), (["quinua"], [])],
}

# Prioridades dietéticas específicas para DÉFICIT (intenta primero opciones magras/descremadas antes de caer al genérico)
ALIAS_DEFICIT = {
    "leche": [
        (["leche", "descremada"], ["condensada", "polvo"]),
        (["leche", "semidescremada"], ["condensada", "polvo"]),
        (["leche", "liquida"], ["condensada", "polvo"]),
        (["leche"], ["condensada", "polvo"]),
    ],
    "yogurt": [
        (["yogurt", "light"], []),
        (["yogurt", "descremado"], []),
        (["yogurt", "sin azucar"], []),
        (["yogurt", "natural"], []),
        (["yogurt"], []),
        (["yoghurt"], []),
    ],
    "carne molida": [
        (["molida", "corriente"], ["cerdo"]),
        (["posta", "rosada"], []),
        (["posta", "negra"], []),
        (["posta"], []),
        (["molida"], ["pavo", "cerdo"]),
    ],
    "pan": [
        (["pan", "marraqueta"], []),
        (["marraqueta"], []),
        (["pan", "corriente"], ["hallulla"]),
        (["pan", "corriente"], []),
    ],
}

_CACHE_SNAPSHOT: dict[str, dict] = {}


def _norm(texto: str) -> str:
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.lower()).strip()


def _http_get_json(url: str, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_numero(val) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s:
        return None
    s = re.sub(r"[^0-9,.\-]", "", s)
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        partes = s.split(",")
        if len(partes) == 2 and len(partes[1]) == 3:
            s = "".join(partes)
        else:
            s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _es_registro_mayorista(row: dict, cant_env: float | None = None, unidad_db: str | None = None) -> bool:
    """Descarta puntos de monitoreo mayoristas (Mercado Mayorista/Terminales) y formatos de saco/bulto."""
    punto = _norm(row.get("Tipo de punto monitoreo", ""))
    if any(k in punto for k in ("mayorista", "terminal", "distribuidor", "agroindustrial")):
        return True
    u_raw = _norm(row.get("Unidad", ""))
    if any(k in u_raw for k in ("saco", "quintal", "bin ", "bins", "tonelada", "cajon", "bandeja 30")):
        return True
    if unidad_db == "kg" and cant_env is not None and cant_env >= 10.0:
        return True
    if unidad_db == "L" and cant_env is not None and cant_env >= 10.0:
        return True
    return False


def parsear_unidad_odepa(unidad_raw: str) -> tuple[float, str]:
    u = _norm(unidad_raw)
    u = u.replace("$/", "").replace("$", "").strip()

    if "docena" in u:
        return 12.0, "unidad"

    # Si ODEPA expresa explícitamente el precio por 1 kilo / 1 litro / 1 unidad al inicio
    # (ej. '$/kilo', '$/kilo (saco 25 kg)'), la cotización es por 1 unidad base, no por el saco.
    if re.match(r"^(?:kilo|kilos|kilogramo|kilogramos|kg)\b", u):
        return 1.0, "kg"
    if re.match(r"^(?:litro|litros|lt|lts|l)\b", u):
        return 1.0, "L"
    if re.match(r"^(?:unidad|unidades|unid\.?)\b", u):
        return 1.0, "unidad"

    m = re.search(
        r"(\d+(?:[.,]\d+)?)\s*(kg|kilos?|kilogramos?|grs?|gramos?|g\b|ml|cc|litros?|lt?s?|\bl\b|unidades?|unid\.?|u\b)",
        u,
    )
    if m:
        cant = _parse_numero(m.group(1)) or 1.0
        tok = m.group(2)
        if tok.startswith(("kg", "kilo")):
            return cant, "kg"
        if tok in ("g", "gr", "grs") or tok.startswith("gramo"):
            return cant, "g"
        if tok in ("ml", "cc"):
            return cant, "ml"
        if tok in ("l", "lt", "lts") or tok.startswith("litro"):
            return cant, "L"
        if tok in ("u",) or tok.startswith("unid"):
            return cant, "unidad"

    if any(w in u for w in ("kilo", "kg")):
        return 1.0, "kg"
    if any(w in u for w in ("litro", "lt")):
        return 1.0, "L"
    if "ml" in u or "cc" in u:
        return 1.0, "ml"
    if "gramo" in u:
        return 1.0, "g"
    if "atado" in u or "paquete" in u:
        return 1.0, "paquete"
    if "bandeja" in u:
        return 1.0, "bandeja"
    if "malla" in u:
        return 1.0, "malla"
    if "lata" in u:
        return 1.0, "lata"
    return 1.0, "unidad"


def _obtener_resource_id_activo() -> tuple[str, str]:
    try:
        url = f"{CKAN_BASE}/package_show?id={DATASET_ID}"
        data = _http_get_json(url, timeout=15)
        recursos = data.get("result", {}).get("resources", [])
        activos = [r for r in recursos if r.get("datastore_active")]
        candidatos = activos or recursos

        def _anio_recurso(r):
            txt = f"{r.get('name', '')} {r.get('url', '')}"
            m = re.search(r"(20\d{2})", txt)
            return int(m.group(1)) if m else 0

        candidatos.sort(key=_anio_recurso, reverse=True)
        if candidatos:
            top = candidatos[0]
            return top["id"], top.get("name", "ODEPA")
    except Exception:
        pass
    return FALLBACK_RESOURCE_2026, "Detalle de Precios Consumidor año 2026"


def _resolver_region_clave(ciudad: str) -> str:
    c = _norm(ciudad)
    if not c:
        return ""
    if c in CIUDAD_A_REGION:
        return CIUDAD_A_REGION[c]
    for clave, reg in CIUDAD_A_REGION.items():
        if clave in c or c in clave:
            return reg
    return c


def _extraer_pares_semana(records: list[dict]) -> list[tuple[int, int, object, object]]:
    out = []
    for row in records:
        a_raw = row.get("Anio")
        s_raw = row.get("Semana")
        a_int = int(_parse_numero(a_raw) or 0)
        s_int = int(_parse_numero(s_raw) or 0)
        if a_int > 0 and s_int > 0:
            out.append((a_int, s_int, a_raw, s_raw))
    return out


def _obtener_semanas_ordenadas(rid: str) -> list[tuple[object, object]]:
    """
    Obtiene los pares (Anio, Semana) ordenados NUMÉRICAMENTE de mayor a menor.
    Evita dos fallos reales de CKAN en ODEPA:
    1) Ordenar 'Semana' como texto ('9' > '48').
    2) Que datastore_search ignore distinct=true y devuelva solo las primeras 250 filas (S1/S2).
    """
    pares: list[tuple[int, int, object, object]] = []

    # 1. Primero vía SQL real (SELECT DISTINCT sin CAST problemático; devuelve <=60 filas y se ordena en Python)
    try:
        sql = f'SELECT DISTINCT "Anio", "Semana" FROM "{rid}"'
        q_sql = urllib.parse.urlencode({"sql": sql})
        res_sql = _http_get_json(f"{CKAN_BASE}/datastore_search_sql?{q_sql}", timeout=20)
        pares.extend(_extraer_pares_semana(res_sql.get("result", {}).get("records", [])))
    except Exception:
        pass

    # 2. Fallback: si SQL falló, probar distintos SOLO si CKAN realmente redujo el total (total <= 250)
    if not pares:
        try:
            q_dist = urllib.parse.urlencode(
                {"resource_id": rid, "fields": "Anio,Semana", "distinct": "true", "limit": 250}
            )
            res_dist = _http_get_json(f"{CKAN_BASE}/datastore_search?{q_dist}", timeout=20)
            result_d = res_dist.get("result", {})
            total_d = int(result_d.get("total", 0) or 0)
            if 0 < total_d <= 250:
                pares.extend(_extraer_pares_semana(result_d.get("records", [])))
        except Exception:
            pass

    # 3. Fallback universal por _id desc (últimos registros insertados en el recurso)
    if not pares:
        try:
            q_last = urllib.parse.urlencode(
                {"resource_id": rid, "fields": "Anio,Semana", "limit": 100, "sort": "_id desc"}
            )
            res_last = _http_get_json(f"{CKAN_BASE}/datastore_search?{q_last}", timeout=20)
            pares.extend(_extraer_pares_semana(res_last.get("result", {}).get("records", [])))
        except Exception:
            pass

    # 4. Último respaldo: probar offset al final del recurso si sort=_id desc falló
    if not pares:
        q_meta = urllib.parse.urlencode({"resource_id": rid, "limit": 1})
        meta = _http_get_json(f"{CKAN_BASE}/datastore_search?{q_meta}", timeout=20)
        total = int(meta.get("result", {}).get("total", 0) or 0)
        off = max(0, total - 100)
        q_tail = urllib.parse.urlencode({"resource_id": rid, "fields": "Anio,Semana", "limit": 100, "offset": off})
        res_tail = _http_get_json(f"{CKAN_BASE}/datastore_search?{q_tail}", timeout=20)
        pares.extend(_extraer_pares_semana(res_tail.get("result", {}).get("records", [])))

    if not pares:
        raise RuntimeError("ODEPA no devolvió registros en el recurso activo.")

    # Deduplicar y ordenar por (anio_int, semana_int) descendente
    vistos: dict[tuple[int, int], tuple[object, object]] = {}
    for a_i, s_i, a_r, s_r in pares:
        vistos.setdefault((a_i, s_i), (a_r, s_r))
    claves_ord = sorted(vistos.keys(), reverse=True)
    return [vistos[k] for k in claves_ord]


def _descargar_pagina_odepa(rid: str, filtros: dict, q_texto: str = "", max_offset: int = 10000) -> list[dict]:
    records = []
    offset = 0
    page_size = 2000
    while True:
        params = {
            "resource_id": rid,
            "filters": json.dumps(filtros, ensure_ascii=False),
            "limit": page_size,
            "offset": offset,
        }
        if q_texto:
            params["q"] = q_texto
        url = f"{CKAN_BASE}/datastore_search?{urllib.parse.urlencode(params)}"
        page = _http_get_json(url, timeout=25)
        batch = page.get("result", {}).get("records", [])
        records.extend(batch)
        total = int(page.get("result", {}).get("total", len(records)))
        if len(records) >= total or not batch or offset >= max_offset:
            break
        offset += page_size
    return records


def _cargar_snapshot_semanal(ciudad: str) -> dict:
    reg_clave = _resolver_region_clave(ciudad)
    cache_key = reg_clave or "__nacional__"
    if cache_key in _CACHE_SNAPSHOT:
        return _CACHE_SNAPSHOT[cache_key]

    rid, _rname = _obtener_resource_id_activo()
    semanas_ord = _obtener_semanas_ordenadas(rid)

    region_exacta = None
    if reg_clave:
        try:
            q_reg = urllib.parse.urlencode(
                {"resource_id": rid, "fields": "Region", "distinct": "true", "limit": 40}
            )
            res_reg = _http_get_json(f"{CKAN_BASE}/datastore_search?{q_reg}", timeout=15)
            for row in res_reg.get("result", {}).get("records", []):
                r_val = str(row.get("Region", ""))
                if reg_clave in _norm(r_val):
                    region_exacta = r_val
                    break
        except Exception:
            region_exacta = None

    anio, semana = semanas_ord[0]
    records = []

    # Intentar la última semana (y hasta 2 semanas previas) para la región antes de caer a Nacional
    for cand_anio, cand_sem in semanas_ord[:3]:
        filtros = {}
        if cand_anio is not None:
            filtros["Anio"] = cand_anio
        if cand_sem is not None:
            filtros["Semana"] = cand_sem
        if region_exacta:
            filtros["Region"] = region_exacta

        q_txt = reg_clave if (reg_clave and not region_exacta) else ""
        batch = _descargar_pagina_odepa(rid, filtros, q_texto=q_txt)
        # Filtrar mayoristas al vuelo para verificar que haya datos reales de consumidor
        batch_consumidor = [r for r in batch if not _es_registro_mayorista(r)]
        if batch_consumidor:
            anio, semana = cand_anio, cand_sem
            records = batch_consumidor
            break

    es_nacional = False
    if not records and reg_clave:
        es_nacional = True
        anio, semana = semanas_ord[0]
        filtros_nac = {}
        if anio is not None:
            filtros_nac["Anio"] = anio
        if semana is not None:
            filtros_nac["Semana"] = semana
        batch_nac = _descargar_pagina_odepa(rid, filtros_nac, max_offset=4000)
        records = [r for r in batch_nac if not _es_registro_mayorista(r)]

    snapshot = {
        "anio": anio,
        "semana": semana,
        "region_label": "Nacional" if (es_nacional or not region_exacta) else region_exacta,
        "records": records,
        "cargado_en": datetime.now().isoformat(timespec="seconds"),
    }
    _CACHE_SNAPSHOT[cache_key] = snapshot
    return snapshot


def _extraer_precio_minimo_valido(row: dict) -> float | None:
    for campo in ("Precio minimo", "Precio mínimo", "Precio promedio"):
        if campo in row:
            v = _parse_numero(row.get(campo))
            if v is not None and v > 0:
                return v
    return None


def _buscar_en_registros(
    ingrediente: str,
    records: list[dict],
    objetivo: str = "mantencion",
    filtro_canal: str | None = None,
) -> dict | None:
    """
    Encuentra el registro con menor precio unitario normalizado que coincida con el ingrediente,
    aplicando prioridad dietética cuando objetivo == 'deficit' (ej. leche descremada/semidescremada,
    yogurt light/natural, marraqueta antes de hallulla).
    """
    ing_n = _norm(ingrediente)
    obj = _norm(objetivo) or "mantencion"

    filtro_dietetico_aplicado = False
    if obj == "deficit" and ing_n in ALIAS_DEFICIT:
        reglas = ALIAS_DEFICIT[ing_n]
    else:
        reglas = ALIAS_PRODUCTOS.get(ing_n)
    if not reglas:
        palabras = [p for p in ing_n.split() if len(p) >= 3]
        # Tolerancia básica singular/plural en español (ej: "duraznos" -> "durazno", "arvejas" -> "arveja")
        palabras_sing = [p[:-1] if len(p) > 4 and p.endswith("s") and not p.endswith("es") else (p[:-2] if len(p) > 5 and p.endswith("es") else p) for p in palabras]
        reglas = [(palabras or [ing_n], [])]
        if palabras_sing != palabras:
            reglas.append((palabras_sing, []))

    coincidencias = []
    for idx_regla, (req_words, excl_words) in enumerate(reglas):
        for r in records:
            if _es_registro_mayorista(r):
                continue
            if filtro_canal:
                punto_r = _norm(r.get("Tipo de punto monitoreo", ""))
                es_sup = "supermercado" in punto_r
                if filtro_canal == "supermercado" and not es_sup:
                    continue
                if filtro_canal == "feria" and es_sup:
                    continue
            prod_n = _norm(r.get("Producto", ""))
            if not prod_n:
                continue
            if not all(w in prod_n for w in req_words):
                continue
            if any(ex in prod_n for ex in excl_words):
                continue

            precio = _extraer_precio_minimo_valido(r)
            if not precio:
                continue
            cant_env, unidad_db = parsear_unidad_odepa(r.get("Unidad", ""))
            if _es_registro_mayorista(r, cant_env, unidad_db):
                continue
            if unidad_db == "kg":
                precio_norm = precio / (cant_env * 1000.0)
            elif unidad_db == "L":
                precio_norm = precio / (cant_env * 1000.0)
            else:
                precio_norm = precio / max(cant_env, 1e-6)

            coincidencias.append(
                {
                    "precio_total": int(round(precio)),
                    "cantidad_envase": cant_env,
                    "unidad": unidad_db,
                    "precio_norm": precio_norm,
                    "producto_odepa": r.get("Producto", ""),
                    "punto": r.get("Tipo de punto monitoreo", ""),
                    "region": r.get("Region", ""),
                    "filtro_dietetico": (obj == "deficit" and ing_n in ALIAS_DEFICIT and idx_regla < len(reglas) - 1),
                }
            )
        if coincidencias:
            break

    if not coincidencias:
        return None

    coincidencias.sort(key=lambda x: x["precio_norm"])
    return coincidencias[0]


def limpiar_cache():
    _CACHE_SNAPSHOT.clear()


def _objetivo_actual() -> str:
    if _db_mod is None:
        return "mantencion"
    try:
        return _db_mod.obtener_config_dieta().get("objetivo", "mantencion")
    except Exception:
        return "mantencion"


def _formatear_resultado_odepa(mejor: dict, semana: object, region_label: str) -> dict:
    punto_corto = mejor["punto"].replace("Supermercados", "Super").replace("Ferias libres", "Feria")
    etiqueta_dieta = "·déficit" if mejor.get("filtro_dietetico") else ""
    fuente = f"ODEPA S{semana} ({punto_corto or region_label}{etiqueta_dieta})"
    return {
        "precio_total": mejor["precio_total"],
        "cantidad_envase": mejor["cantidad_envase"],
        "unidad": mejor["unidad"],
        "fuente": fuente,
    }


def proveedor_odepa(
    ingrediente: str,
    pais: str,
    ciudad: str,
    epoca: str,
    objetivo: str | None = None,
    canal: str | None = None,
) -> dict | None:
    if _norm(pais) not in ("chile", "cl", ""):
        return None

    obj = objetivo or _objetivo_actual()
    snap = _cargar_snapshot_semanal(ciudad)
    mejor = _buscar_en_registros(ingrediente, snap["records"], objetivo=obj, filtro_canal=canal)
    if not mejor:
        return None

    res = _formatear_resultado_odepa(mejor, snap["semana"], snap["region_label"])
    # Si no se pidió un canal específico, adjuntar también variantes por canal si existen
    if canal is None:
        m_sup = _buscar_en_registros(ingrediente, snap["records"], objetivo=obj, filtro_canal="supermercado")
        m_fer = _buscar_en_registros(ingrediente, snap["records"], objetivo=obj, filtro_canal="feria")
        por_canal = {}
        if m_sup:
            por_canal["supermercado"] = _formatear_resultado_odepa(m_sup, snap["semana"], snap["region_label"])
        if m_fer:
            por_canal["feria"] = _formatear_resultado_odepa(m_fer, snap["semana"], snap["region_label"])
        if por_canal:
            res["por_canal"] = por_canal
    return res




def _clasificar_categoria_odepa(producto_norm: str, grupo_norm: str) -> str:
    """Clasifica un producto de ODEPA en las categorías internas de la app."""
    g = grupo_norm
    p = producto_norm

    if any(k in g for k in ("fruta",)):
        return "fruta"
    if any(k in g for k in ("hortaliza", "verdura")):
        return "verdura"
    if any(k in g for k in ("carne", "ave", "pescado", "marisco", "cerdo", "bovino", "vacuno", "pavo", "pollo")):
        return "proteina"
    if any(k in g for k in ("lacteo", "huevo", "queso", "leche")):
        return "lacteo_huevo"
    if any(k in g for k in ("legumbre", "cereal", "arroz", "pasta", "fideo", "pan", "harina", "abarrote")):
        if any(k in p for k in ("aceite", "azucar", "sal", "cafe", "te ", "yerba", "salsa", "margarina", "mayonesa")):
            return "otros"
        return "cereal_legumbre"

    # Fallback por palabras clave en el nombre del producto
    if any(k in p for k in (
        "manzana", "platano", "naranja", "pera", "durazno", "nectarin", "sandia", "melon",
        "frutilla", "uva", "ciruela", "kiwi", "mandarina", "clementina", "limon", "palta",
        "cereza", "damasco", "pina", "mango", "chirimoya", "tuna", "arandano", "frambuesa",
    )):
        return "fruta" if "palta" not in p and "limon" not in p else "verdura"
    if any(k in p for k in (
        "tomate", "papa", "cebolla", "zanahoria", "zapallo", "repollo", "acelga", "espinaca",
        "lechuga", "pepino", "pimenton", "pimiento", "brocoli", "coliflor", "choclo", "poroto verde",
        "betarraga", "alcachofa", "apio", "ajo", "arveja", "haba", "cilantro", "perejil", "rabanito",
        "berenjena", "esparrago", "camote", "cebollin", "puerro",
    )):
        return "verdura"
    if any(k in p for k in (
        "pollo", "pavo", "vacuno", "posta", "molida", "cerdo", "lomo", "pulpa", "costillar",
        "chuleta", "asado", "huachalomo", "abastero", " sobrecostilla", "pechuga", "trutro",
        "pescado", "merluza", "reineta", "jurel", "salmon", "atun", "marisco", "camaron", "chorito",
    )):
        return "proteina"
    if any(k in p for k in ("leche", "yogurt", "yoghurt", "queso", "quesillo", "huevo", "mantequilla", "crema")):
        return "lacteo_huevo"
    if any(k in p for k in ("arroz", "lenteja", "poroto", "garbanzo", "tallarin", "spaghetti", "fideo", "avena", "pan", "marraqueta", "hallulla", "harina", "mote", "quinoa", "quinua")):
        return "cereal_legumbre"
    return "otros"


def obtener_catalogo_regional_odepa(
    ciudad: str,
    objetivo: str | None = None,
    exclusiones: list[str] | None = None,
    epoca_actual: str = "todo el año",
    forzar_recarga: bool = False,
) -> dict:
    """
    Descarga la última semana real de ODEPA para la región indicada y construye
    el catálogo completo de productos monitoreados (eligiendo el menor precio por producto
    y descartando los que coincidan con exclusiones activas).
    """
    if forzar_recarga:
        reg_clave = _resolver_region_clave(ciudad)
        _CACHE_SNAPSHOT.pop(reg_clave or "__nacional__", None)

    snap = _cargar_snapshot_semanal(ciudad)
    records = snap.get("records", [])

    # Preparar exclusiones expandidas si dieta_logica está disponible
    excl_expandidas: set[str] = set()
    coincide_fn = None
    if exclusiones:
        try:
            import dieta_logica as _dl
            excl_expandidas = _dl.expandir_exclusiones(exclusiones)
            coincide_fn = _dl._coincide_termino_exclusion
        except Exception:
            excl_expandidas = {_norm(e) for e in exclusiones if str(e).strip()}

    # Agrupar por nombre normalizado de Producto de ODEPA quedándonos con el más barato
    agrupados: dict[str, dict] = {}
    omitidos_exclusion = 0
    vistos_excluidos: set[str] = set()

    for r in records:
        prod_raw = str(r.get("Producto", "")).strip()
        if not prod_raw:
            continue

        if _db_mod is not None and hasattr(_db_mod, "normalizar_ingrediente"):
            prod_norm = _db_mod.normalizar_ingrediente(prod_raw)
        else:
            prod_norm = _norm(prod_raw)
        if not prod_norm:
            continue

        if excl_expandidas:
            bloqueado = False
            if coincide_fn:
                bloqueado = any(coincide_fn(ex, prod_norm) for ex in excl_expandidas)
            else:
                bloqueado = any(ex in prod_norm for ex in excl_expandidas)
            if bloqueado:
                if prod_norm not in vistos_excluidos:
                    vistos_excluidos.add(prod_norm)
                    omitidos_exclusion += 1
                continue

        if _es_registro_mayorista(r):
            continue
        precio = _extraer_precio_minimo_valido(r)
        if not precio:
            continue

        cant_env, unidad_db = parsear_unidad_odepa(r.get("Unidad", ""))
        if _es_registro_mayorista(r, cant_env, unidad_db):
            continue
        if unidad_db in ("kg", "L"):
            precio_norm = precio / (cant_env * 1000.0)
        else:
            precio_norm = precio / max(cant_env, 1e-6)

        grupo_raw = (
            r.get("Grupo")
            or r.get("Subsector")
            or r.get("Sector")
            or r.get("Categoria")
            or r.get("Rubro")
            or ""
        )
        categoria = _clasificar_categoria_odepa(prod_norm, _norm(grupo_raw))
        punto = str(r.get("Tipo de punto monitoreo", "")).strip()
        punto_corto = punto.replace("Supermercados", "Super").replace("Ferias libres", "Feria")

        prev = agrupados.get(prod_norm)
        if prev is None or precio_norm < prev["precio_norm"]:
            es_env = False
            if _db_mod is not None and hasattr(_db_mod, "es_compra_envasada"):
                es_env = _db_mod.es_compra_envasada(prod_norm, unidad_db, cant_env)
            elif unidad_db in ("paquete", "bandeja", "malla", "lata", "L", "ml"):
                es_env = True

            agrupados[prod_norm] = {
                "ingrediente": prod_norm,
                "producto_odepa": prod_raw,
                "categoria": categoria,
                "temporada": epoca_actual if categoria in ("fruta", "verdura") else "todo el año",
                "unidad_base": unidad_db,
                "cantidad_envase": cant_env,
                "compra": "envasado" if es_env else "granel",
                "precio_total": int(round(precio)),
                "precio_norm": precio_norm,
                "fuente": f"ODEPA S{snap['semana']} ({punto_corto or snap['region_label']})",
            }

    items = sorted(agrupados.values(), key=lambda x: (x["categoria"], x["ingrediente"]))
    return {
        "anio": snap["anio"],
        "semana": snap["semana"],
        "region_label": snap["region_label"],
        "total_registros_raw": len(records),
        "omitidos_exclusion": omitidos_exclusion,
        "items": items,
    }


# Exponer el descubridor de catálogo en la función proveedora para consumo desacoplado desde otros mods
proveedor_odepa.listar_catalogo = obtener_catalogo_regional_odepa
proveedor_odepa.limpiar_cache = limpiar_cache


def register(ctx):
    ctx.registrar_proveedor_precios(proveedor_odepa)
