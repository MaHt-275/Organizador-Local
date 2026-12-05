"""
economia.py — Capa de datos de Economía v2.

Qué agrega sobre el núcleo (db.py), sin reemplazarlo:
  * Ingresos y abonos recurrentes con vigencia (fecha_desde / fecha_hasta), p. ej. el abono BAES.
  * Subcategoría, etiquetas y canal en cada gasto (columnas nuevas en `gastos`).
  * Consultas con filtros (período, cuenta, tipo, categoría, etiqueta) y series para gráficos.
  * Auditoría NUMÉRICA 100 % en Python + comentario opcional de Ollama validado contra las cifras.
  * Cierres mensuales: una "foto" guardada de cada mes (para gráficos históricos y auditoría).

Principio de diseño: `cuentas.saldo` sigue siendo la única fuente del saldo actual. Todo movimiento
nuevo (ingreso, gasto, abono) lo modifica en la misma transacción, igual que ya hace db.registrar_gasto.
"""
from __future__ import annotations

import calendar
import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import db

# Categorías sugeridas en los desplegables (el usuario puede escribir cualquier otra).
CATEGORIAS_BASE = [
    "comida", "transporte", "servicios", "arriendo", "salud", "educación",
    "ocio", "hogar", "ropa", "ahorro", "otros",
]
CATEGORIAS_INGRESO_BASE = ["abono", "sueldo", "mesada", "venta", "regalo", "reembolso", "otros"]

UMBRAL_HORMIGA_DEFAULT = 5000      # CLP: gastos de este monto o menos cuentan como "pequeños"
MIN_REPETICIONES_HORMIGA = 3       # veces que debe repetirse un gasto pequeño para llamarlo "hormiga"
UMBRAL_VARIACION_ALERTA = 30.0     # % de alza vs. mes anterior para avisar en una categoría
MONTO_MIN_ALERTA = 5000            # no avisar variaciones de categorías con montos insignificantes
DIAS_MIN_RITMO = 5                 # antes de este día del mes el ritmo diario es demasiado ruidoso para alertar "no alcanza"
DIAS_MIN_COMPARACION = 7           # ídem para alertar alzas de categorías contra el mes anterior


# =============================================================================
# Utilidades de fechas y formato
# =============================================================================
def parsear_fecha(texto: str | date | None, hoy: date | None = None) -> date:
    """Convierte texto a date. Vacío = hoy. Acepta AAAA-MM-DD, DD-MM-AAAA y DD/MM/AAAA."""
    if isinstance(texto, date):
        return texto
    s = str(texto or "").strip()
    if not s:
        return hoy or date.today()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Fecha inválida '{s}'. Usa AAAA-MM-DD o DD-MM-AAAA.")


def _fin_de_mes(d: date) -> date:
    """Último día del mes de la fecha dada."""
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _sumar_meses(d: date, n: int) -> date:
    """Primer día del mes que está n meses después (o antes, si n<0) del mes de d."""
    idx = d.year * 12 + (d.month - 1) + n
    return date(idx // 12, idx % 12 + 1, 1)


def periodo_de(d: date) -> str:
    """Clave 'AAAA-MM' del mes de una fecha."""
    return d.strftime("%Y-%m")


def rango_periodo(clave: str, hoy: date | None = None) -> tuple[date | None, date | None]:
    """Traduce una opción de período de la UI a (desde, hasta). None = sin límite."""
    hoy = hoy or date.today()
    ini_mes = hoy.replace(day=1)
    if clave == "mes_actual":
        return ini_mes, _fin_de_mes(hoy)
    if clave == "mes_anterior":
        ini = _sumar_meses(ini_mes, -1)
        return ini, _fin_de_mes(ini)
    if clave == "ultimos_3":
        return _sumar_meses(ini_mes, -2), _fin_de_mes(hoy)
    if clave == "ultimos_6":
        return _sumar_meses(ini_mes, -5), _fin_de_mes(hoy)
    if clave == "anio":
        return date(hoy.year, 1, 1), date(hoy.year, 12, 31)
    return None, None  # "todo" o personalizado: el llamador decide


def fmt_clp(n: float | int) -> str:
    """Formato chileno: $12.345 (punto como separador de miles)."""
    n = int(round(n))
    signo = "-" if n < 0 else ""          # el signo va antes del $: -$12.500 (no $-12.500)
    return signo + "$" + f"{abs(n):,}".replace(",", ".")


def _norm_texto(s: str) -> str:
    """Minúsculas y espacios simples, para comparar descripciones de gastos."""
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def normalizar_etiquetas(texto: str) -> str:
    """'Uber, Salida ,uber' -> 'uber,salida' (minúsculas, sin vacíos ni repetidas, orden estable)."""
    vistas: list[str] = []
    for parte in re.split(r"[,;]", str(texto or "")):
        t = _norm_texto(parte).replace(",", "")
        if t and t not in vistas:
            vistas.append(t)
    return ",".join(vistas)


# =============================================================================
# Esquema (migración idempotente)
# =============================================================================
def asegurar_esquema(db_path: Path = db.DB_PATH) -> None:
    """Crea/actualiza las tablas de Economía v2. Se puede llamar todas las veces que se quiera."""
    with db.get_connection(db_path) as conn:
        # 1) Columnas nuevas en gastos (mismo patrón que la migración de precios.fuente)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(gastos)").fetchall()}
        for col in ("subcategoria", "etiquetas", "canal"):
            if col not in cols:
                conn.execute(f"ALTER TABLE gastos ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")

        # 2) Tablas nuevas
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ingresos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                cuenta_id INTEGER NOT NULL REFERENCES cuentas(id),
                monto INTEGER NOT NULL CHECK(monto > 0),
                categoria TEXT NOT NULL DEFAULT 'otros',
                descripcion TEXT NOT NULL DEFAULT '',
                origen TEXT NOT NULL DEFAULT 'manual',   -- 'manual' o 'abono'
                abono_id INTEGER
            );

            CREATE TABLE IF NOT EXISTS abonos_recurrentes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cuenta_id INTEGER NOT NULL REFERENCES cuentas(id),
                monto INTEGER NOT NULL CHECK(monto > 0),
                dia_mes INTEGER NOT NULL CHECK(dia_mes BETWEEN 1 AND 31),
                fecha_desde TEXT NOT NULL,               -- inicio de la vigencia
                fecha_hasta TEXT,                        -- fin de la vigencia (NULL = sin fin)
                descripcion TEXT NOT NULL DEFAULT '',
                activo INTEGER NOT NULL DEFAULT 1,
                creado_en TEXT NOT NULL                  -- no se abonan fechas anteriores a esta
            );

            -- Registro de qué mes ya se abonó. Está separado de `ingresos` a propósito: si borras
            -- el ingreso a mano, el abono de ese mes NO se vuelve a crear solo.
            CREATE TABLE IF NOT EXISTS abonos_aplicados (
                abono_id INTEGER NOT NULL,
                periodo TEXT NOT NULL,
                ingreso_id INTEGER,
                PRIMARY KEY (abono_id, periodo)
            );

            CREATE TABLE IF NOT EXISTS cierres_mensuales (
                periodo TEXT PRIMARY KEY,                -- 'AAAA-MM'
                creado_en TEXT NOT NULL,
                datos_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS transferencias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                cuenta_origen_id INTEGER NOT NULL REFERENCES cuentas(id),
                cuenta_destino_id INTEGER NOT NULL REFERENCES cuentas(id),
                monto INTEGER NOT NULL CHECK(monto > 0),
                descripcion TEXT NOT NULL DEFAULT '',
                origen TEXT NOT NULL DEFAULT 'manual'
            );
            """
        )


# =============================================================================
# Registro de movimientos
# =============================================================================
def registrar_gasto(
    cuenta_id: int,
    categoria: str,
    monto: int,
    descripcion: str = "",
    fecha: str | date | None = None,
    subcategoria: str = "",
    etiquetas: str = "",
    canal: str = "todos",
    sellos_negras: int | None = None,
    db_path: Path = db.DB_PATH,
) -> int:
    """Registra un gasto con fecha, subcategoría, etiquetas y canal. Valida las reglas de la cuenta."""
    if int(monto) <= 0:
        raise ValueError("El monto debe ser mayor a 0.")
    f = parsear_fecha(fecha)
    # db.registrar_gasto valida condiciones de la cuenta (categoría/canal/sellos) y descuenta el saldo
    gasto_id = db.registrar_gasto(
        cuenta_id, categoria, int(monto), descripcion, fecha=f.isoformat(),
        db_path=db_path, canal=canal or "todos", sellos_negras=sellos_negras,
    )
    canal_n = db.normalizar_ingrediente(canal or "")
    with db.get_connection(db_path) as conn:
        conn.execute(
            "UPDATE gastos SET subcategoria = ?, etiquetas = ?, canal = ? WHERE id = ?",
            (_norm_texto(subcategoria), normalizar_etiquetas(etiquetas),
             "" if canal_n in ("", "todos") else canal_n, gasto_id),
        )
    return gasto_id


def registrar_ingreso(
    cuenta_id: int,
    monto: int,
    categoria: str = "otros",
    descripcion: str = "",
    fecha: str | date | None = None,
    origen: str = "manual",
    abono_id: int | None = None,
    db_path: Path = db.DB_PATH,
) -> int:
    """Registra un ingreso y SUMA el monto al saldo de la cuenta (misma transacción)."""
    monto = int(monto)
    if monto <= 0:
        raise ValueError("El monto del ingreso debe ser mayor a 0.")
    f = parsear_fecha(fecha)
    cat = _norm_texto(categoria) or "otros"
    with db.get_connection(db_path) as conn:
        if not conn.execute("SELECT 1 FROM cuentas WHERE id = ?", (cuenta_id,)).fetchone():
            raise ValueError(f"No existe la cuenta con id={cuenta_id}")
        cur = conn.execute(
            "INSERT INTO ingresos (fecha, cuenta_id, monto, categoria, descripcion, origen, abono_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (f.isoformat(), cuenta_id, monto, cat, str(descripcion).strip(), origen, abono_id),
        )
        conn.execute("UPDATE cuentas SET saldo = saldo + ? WHERE id = ?", (monto, cuenta_id))
        return cur.lastrowid


def eliminar_ingresos(ids: list[int], db_path: Path = db.DB_PATH) -> int:
    """Elimina ingresos y RESTA su monto del saldo. (Un abono eliminado no se recrea solo.)"""
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    ph = ",".join("?" for _ in ids)
    with db.get_connection(db_path) as conn:
        filas = conn.execute(f"SELECT id, cuenta_id, monto FROM ingresos WHERE id IN ({ph})", ids).fetchall()
        for r in filas:
            conn.execute("UPDATE cuentas SET saldo = saldo - ? WHERE id = ?", (r["monto"], r["cuenta_id"]))
        conn.execute(f"DELETE FROM ingresos WHERE id IN ({ph})", ids)
        return len(filas)


def registrar_transferencia(
    cuenta_origen_id: int,
    cuenta_destino_id: int,
    monto: int,
    descripcion: str = "",
    fecha: str | date | None = None,
    origen: str = "manual",
    db_path: Path = db.DB_PATH,
) -> int:
    """
    Mueve dinero entre dos cuentas en una sola transacción sin registrarlo como gasto ni ingreso.
    No aplica restricciones de categoría/canal de cuentas (ej. permite cambiar BAES por efectivo).
    """
    monto = int(monto)
    if monto <= 0:
        raise ValueError("El monto de la transferencia debe ser mayor a 0.")
    orig_id = int(cuenta_origen_id)
    dest_id = int(cuenta_destino_id)
    if orig_id == dest_id:
        raise ValueError("La cuenta de origen y la de destino deben ser distintas.")
    f = parsear_fecha(fecha)
    with db.get_connection(db_path) as conn:
        if not conn.execute("SELECT 1 FROM cuentas WHERE id = ?", (orig_id,)).fetchone():
            raise ValueError(f"No existe la cuenta origen con id={orig_id}")
        if not conn.execute("SELECT 1 FROM cuentas WHERE id = ?", (dest_id,)).fetchone():
            raise ValueError(f"No existe la cuenta destino con id={dest_id}")
        cur = conn.execute(
            "INSERT INTO transferencias (fecha, cuenta_origen_id, cuenta_destino_id, monto, descripcion, origen) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (f.isoformat(), orig_id, dest_id, monto, str(descripcion).strip(), origen),
        )
        conn.execute("UPDATE cuentas SET saldo = saldo - ? WHERE id = ?", (monto, orig_id))
        conn.execute("UPDATE cuentas SET saldo = saldo + ? WHERE id = ?", (monto, dest_id))
        return cur.lastrowid


def listar_transferencias(
    desde: date | None = None,
    hasta: date | None = None,
    cuenta_id: int | None = None,
    db_path: Path = db.DB_PATH,
) -> list[dict]:
    """Lista transferencias entre cuentas (más recientes primero)."""
    cond: list[str] = []
    params: list = []
    if desde:
        cond.append("t.fecha >= ?"); params.append(desde.isoformat())
    if hasta:
        cond.append("t.fecha <= ?"); params.append(hasta.isoformat())
    if cuenta_id:
        cond.append("(t.cuenta_origen_id = ? OR t.cuenta_destino_id = ?)")
        params += [int(cuenta_id), int(cuenta_id)]
    where = (" WHERE " + " AND ".join(cond)) if cond else ""
    sql = (
        "SELECT t.id, t.fecha, t.cuenta_origen_id, co.nombre AS cuenta_origen, "
        "t.cuenta_destino_id, cd.nombre AS cuenta_destino, t.monto, t.descripcion, t.origen "
        "FROM transferencias t "
        "JOIN cuentas co ON co.id = t.cuenta_origen_id "
        "JOIN cuentas cd ON cd.id = t.cuenta_destino_id"
        f"{where} ORDER BY t.fecha DESC, t.id DESC"
    )
    with db.get_connection(db_path) as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def eliminar_transferencias(ids: list[int], db_path: Path = db.DB_PATH) -> int:
    """Elimina transferencias y revierte los saldos (devuelve al origen, resta al destino)."""
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    ph = ",".join("?" for _ in ids)
    with db.get_connection(db_path) as conn:
        filas = conn.execute(
            f"SELECT id, cuenta_origen_id, cuenta_destino_id, monto FROM transferencias WHERE id IN ({ph})",
            ids,
        ).fetchall()
        for r in filas:
            conn.execute("UPDATE cuentas SET saldo = saldo + ? WHERE id = ?", (r["monto"], r["cuenta_origen_id"]))
            conn.execute("UPDATE cuentas SET saldo = saldo - ? WHERE id = ?", (r["monto"], r["cuenta_destino_id"]))
        conn.execute(f"DELETE FROM transferencias WHERE id IN ({ph})", ids)
        return len(filas)


# =============================================================================
# Abonos recurrentes (p. ej. BAES: monto fijo mensual, solo dentro de una vigencia)
# =============================================================================
def crear_abono(
    cuenta_id: int,
    monto: int,
    dia_mes: int,
    fecha_desde: str | date,
    fecha_hasta: str | date | None = None,
    descripcion: str = "",
    incluir_mes_actual: bool = False,
    hoy: date | None = None,
    db_path: Path = db.DB_PATH,
) -> int:
    """
    Crea un abono mensual válido entre fecha_desde y fecha_hasta (inclusive; hasta vacío = indefinido).

    Para NO inflar tu saldo con meses que ya contabilizaste a mano, el abono solo se aplica a fechas
    desde HOY en adelante. Con incluir_mes_actual=True se aplica también el día de este mes aunque
    ya haya pasado (úsalo si todavía no sumaste el abono de este mes).
    """
    hoy = hoy or date.today()
    d_desde = parsear_fecha(fecha_desde)
    d_hasta = parsear_fecha(fecha_hasta) if str(fecha_hasta or "").strip() else None
    if d_hasta and d_hasta < d_desde:
        raise ValueError("La fecha final de vigencia es anterior a la inicial.")
    if int(monto) <= 0:
        raise ValueError("El monto del abono debe ser mayor a 0.")
    if not 1 <= int(dia_mes) <= 31:
        raise ValueError("El día del mes debe estar entre 1 y 31.")
    creado = hoy.replace(day=1) if incluir_mes_actual else hoy
    with db.get_connection(db_path) as conn:
        if not conn.execute("SELECT 1 FROM cuentas WHERE id = ?", (cuenta_id,)).fetchone():
            raise ValueError(f"No existe la cuenta con id={cuenta_id}")
        cur = conn.execute(
            "INSERT INTO abonos_recurrentes (cuenta_id, monto, dia_mes, fecha_desde, fecha_hasta, descripcion, creado_en) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (cuenta_id, int(monto), int(dia_mes), d_desde.isoformat(),
             d_hasta.isoformat() if d_hasta else None, str(descripcion).strip(), creado.isoformat()),
        )
        return cur.lastrowid


def listar_abonos(db_path: Path = db.DB_PATH) -> list[dict]:
    with db.get_connection(db_path) as conn:
        filas = conn.execute(
            "SELECT a.*, c.nombre AS cuenta FROM abonos_recurrentes a "
            "JOIN cuentas c ON c.id = a.cuenta_id ORDER BY a.id"
        ).fetchall()
    return [dict(r) for r in filas]


def eliminar_abono(abono_id: int, db_path: Path = db.DB_PATH) -> None:
    """Borra la regla de abono. Los ingresos ya registrados se conservan en el historial."""
    with db.get_connection(db_path) as conn:
        conn.execute("DELETE FROM abonos_aplicados WHERE abono_id = ?", (abono_id,))
        conn.execute("DELETE FROM abonos_recurrentes WHERE id = ?", (abono_id,))


def activar_abono(abono_id: int, activo: bool, db_path: Path = db.DB_PATH) -> None:
    with db.get_connection(db_path) as conn:
        conn.execute("UPDATE abonos_recurrentes SET activo = ? WHERE id = ?", (1 if activo else 0, abono_id))


def aplicar_abonos_pendientes(hoy: date | None = None, db_path: Path = db.DB_PATH) -> list[dict]:
    """
    Crea los ingresos de abonos cuya fecha ya llegó y que aún no se aplicaron. Es idempotente:
    se puede llamar en cada arranque. Devuelve la lista de abonos aplicados en esta llamada.
    """
    hoy = hoy or date.today()
    aplicados: list[dict] = []
    for ab in listar_abonos(db_path):
        if not ab["activo"]:
            continue
        desde = parsear_fecha(ab["fecha_desde"])
        hasta = parsear_fecha(ab["fecha_hasta"]) if ab["fecha_hasta"] else None
        creado = parsear_fecha(ab["creado_en"])
        # Recorre cada mes entre el inicio efectivo y el último mes posible (hoy o fin de vigencia)
        inicio = max(desde, creado).replace(day=1)
        limite = min(hoy, hasta) if hasta else hoy
        mes = inicio
        while mes <= limite:
            # Si el mes no tiene el día pedido (p. ej. 31 en abril) se usa el último día del mes
            dia = min(int(ab["dia_mes"]), calendar.monthrange(mes.year, mes.month)[1])
            fecha_abono = mes.replace(day=dia)
            en_vigencia = desde <= fecha_abono and (hasta is None or fecha_abono <= hasta)
            if en_vigencia and fecha_abono >= creado and fecha_abono <= hoy:
                per = periodo_de(fecha_abono)
                with db.get_connection(db_path) as conn:
                    ya = conn.execute(
                        "SELECT 1 FROM abonos_aplicados WHERE abono_id = ? AND periodo = ?", (ab["id"], per)
                    ).fetchone()
                if not ya:
                    ing_id = registrar_ingreso(
                        ab["cuenta_id"], ab["monto"], "abono",
                        ab["descripcion"] or f"Abono {ab['cuenta']}", fecha_abono,
                        origen="abono", abono_id=ab["id"], db_path=db_path,
                    )
                    with db.get_connection(db_path) as conn:
                        conn.execute(
                            "INSERT INTO abonos_aplicados (abono_id, periodo, ingreso_id) VALUES (?, ?, ?)",
                            (ab["id"], per, ing_id),
                        )
                    aplicados.append({"cuenta": ab["cuenta"], "monto": ab["monto"], "fecha": fecha_abono.isoformat()})
            mes = _sumar_meses(mes, 1)
    return aplicados


# =============================================================================
# Consultas con filtros
# =============================================================================
_SQL_UNION = """
    SELECT g.id AS id, 'gasto' AS tipo, g.fecha AS fecha, g.cuenta_id AS cuenta_id, c.nombre AS cuenta,
           g.categoria AS categoria, g.subcategoria AS subcategoria, g.etiquetas AS etiquetas,
           g.monto AS monto, g.descripcion AS descripcion, g.canal AS canal, 'manual' AS origen
      FROM gastos g JOIN cuentas c ON c.id = g.cuenta_id
    UNION ALL
    SELECT i.id, 'ingreso', i.fecha, i.cuenta_id, c.nombre, i.categoria, '', '',
           i.monto, i.descripcion, '', i.origen
      FROM ingresos i JOIN cuentas c ON c.id = i.cuenta_id
"""


def movimientos(
    desde: date | None = None,
    hasta: date | None = None,
    cuenta_id: int | None = None,
    tipo: str | None = None,
    categoria: str | None = None,
    etiqueta: str | None = None,
    texto: str | None = None,
    db_path: Path = db.DB_PATH,
) -> list[dict]:
    """Lista unificada de gastos e ingresos (más recientes primero) aplicando los filtros dados."""
    cond: list[str] = []
    params: list = []
    if desde:
        cond.append("fecha >= ?"); params.append(desde.isoformat())
    if hasta:
        cond.append("fecha <= ?"); params.append(hasta.isoformat())
    if cuenta_id:
        cond.append("cuenta_id = ?"); params.append(int(cuenta_id))
    if tipo in ("gasto", "ingreso"):
        cond.append("tipo = ?"); params.append(tipo)
    if categoria:
        cond.append("categoria = ?"); params.append(_norm_texto(categoria))
    if etiqueta:
        cond.append("(',' || etiquetas || ',') LIKE ?"); params.append(f"%,{_norm_texto(etiqueta)},%")
    if texto:
        cond.append("(LOWER(descripcion) LIKE ? OR LOWER(subcategoria) LIKE ?)")
        params += [f"%{_norm_texto(texto)}%"] * 2
    where = (" WHERE " + " AND ".join(cond)) if cond else ""
    sql = f"SELECT * FROM ({_SQL_UNION}){where} ORDER BY fecha DESC, tipo, id DESC"
    with db.get_connection(db_path) as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _suma(tipo: str, desde: date | None, hasta: date | None, cuenta_id: int | None, db_path: Path) -> int:
    """Suma de montos de un tipo ('gasto'/'ingreso') en un rango, opcionalmente de una cuenta."""
    tabla = "gastos" if tipo == "gasto" else "ingresos"
    cond, params = [], []
    if desde:
        cond.append("fecha >= ?"); params.append(desde.isoformat())
    if hasta:
        cond.append("fecha <= ?"); params.append(hasta.isoformat())
    if cuenta_id:
        cond.append("cuenta_id = ?"); params.append(int(cuenta_id))
    where = (" WHERE " + " AND ".join(cond)) if cond else ""
    with db.get_connection(db_path) as conn:
        return int(conn.execute(f"SELECT COALESCE(SUM(monto),0) AS t FROM {tabla}{where}", params).fetchone()["t"])


def gasto_por_categoria(
    desde: date | None, hasta: date | None, cuenta_id: int | None = None, db_path: Path = db.DB_PATH
) -> list[dict]:
    """Distribución del gasto por categoría: [{categoria, monto, pct}] de mayor a menor."""
    movs = movimientos(desde, hasta, cuenta_id, tipo="gasto", db_path=db_path)
    acum: dict[str, int] = {}
    for m in movs:
        acum[m["categoria"]] = acum.get(m["categoria"], 0) + m["monto"]
    total = sum(acum.values())
    filas = [
        {"categoria": c, "monto": v, "pct": (v * 100.0 / total) if total else 0.0}
        for c, v in sorted(acum.items(), key=lambda kv: -kv[1])
    ]
    return filas


def evolucion_mensual(
    n_meses: int = 6, hoy: date | None = None, cuenta_id: int | None = None, db_path: Path = db.DB_PATH
) -> list[dict]:
    """Ingresos y gastos de los últimos n meses (el actual incluido), del más antiguo al más nuevo."""
    hoy = hoy or date.today()
    salida = []
    for k in range(n_meses - 1, -1, -1):
        ini = _sumar_meses(hoy.replace(day=1), -k)
        fin = _fin_de_mes(ini)
        salida.append({
            "periodo": periodo_de(ini),
            "ingresos": _suma("ingreso", ini, fin, cuenta_id, db_path),
            "gastos": _suma("gasto", ini, fin, cuenta_id, db_path),
        })
    return salida


def _abonos_pendientes_mes(hoy: date, cuenta_id: int | None = None, db_path: Path = db.DB_PATH) -> list[dict]:
    """
    Abonos recurrentes que AÚN no llegan este mes (fecha posterior a hoy y hasta fin de mes).
    Replica las reglas de aplicar_abonos_pendientes (vigencia, creado_en, día 31 -> último día del mes)
    pero sin crear nada: solo sirve para no dar por perdido dinero que ya está comprometido a llegar.
    No conoce ingresos esperados que no sean abonos recurrentes (sueldo, mesada, etc.).
    """
    dias_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    per = periodo_de(hoy)
    pendientes: list[dict] = []
    for ab in listar_abonos(db_path):
        if not ab["activo"]:
            continue
        if cuenta_id and int(ab["cuenta_id"]) != int(cuenta_id):
            continue
        fecha_abono = hoy.replace(day=min(int(ab["dia_mes"]), dias_mes))
        desde = parsear_fecha(ab["fecha_desde"])
        hasta = parsear_fecha(ab["fecha_hasta"]) if ab["fecha_hasta"] else None
        creado = parsear_fecha(ab["creado_en"])
        # Misma condición de vigencia que usa aplicar_abonos_pendientes, pero para fechas FUTURAS de este mes
        if not (fecha_abono > hoy and fecha_abono >= desde and fecha_abono >= creado):
            continue
        if hasta and fecha_abono > hasta:
            continue
        with db.get_connection(db_path) as conn:
            ya = conn.execute(
                "SELECT 1 FROM abonos_aplicados WHERE abono_id = ? AND periodo = ?", (ab["id"], per)
            ).fetchone()
        if ya:
            continue
        pendientes.append({"cuenta_id": int(ab["cuenta_id"]), "monto": int(ab["monto"]), "fecha": fecha_abono.isoformat()})
    return pendientes


def ritmo_mes(hoy: date | None = None, cuenta_id: int | None = None, db_path: Path = db.DB_PATH) -> dict:
    """
    Ritmo de gasto del mes en curso vs. días restantes.
    Los pagos fijos (reservas mensuales) se tratan aparte: son compromisos conocidos, no "ritmo"
    (si no, pagar el arriendo el día 5 haría creer que gastas eso todos los días).

    El resto del mes se SIMULA día a día al ritmo actual de cada categoría: el gasto sale primero de las cuentas
    restringidas que lo permiten (p. ej. BAES para comida) y el resto del dinero libre; los abonos recurrentes
    que aún llegan entran el día que llegan; los pagos fijos pendientes se descuentan del dinero libre desde ya.
      * `dias_alcanza`: días que aguanta el dinero libre (None si no hay gasto variable). Si aguanta hasta fin de mes,
        el valor es >= dias_restantes (más allá de esa fecha es conservador).
      * `disponible_tras_fijos`: dinero libre tras fijos + abonos libres + lo que las cuentas restringidas alcanzan
        a absorber; el saldo restringido que no se alcanzará a gastar NO cuenta (no paga arriendo ni transporte).
    Limitaciones: no modela restricciones de canal (BAES solo en supermercado) ni ingresos esperados que no sean
    abonos recurrentes; supone que los gastos de los días restantes repiten el ritmo medio del mes.
    """
    hoy = hoy or date.today()
    ini = hoy.replace(day=1)
    dias_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    dias_restantes = dias_mes - hoy.day
    estado_fijos = db.obtener_estado_compromisos(hoy, db_path)       # una sola consulta (antes se hacía dos veces)
    fijos_cat = {c["categoria"] for c in estado_fijos}
    fijos_pendiente = sum(c["pendiente_mes"] for c in estado_fijos)

    gastos = movimientos(ini, hoy, cuenta_id, tipo="gasto", db_path=db_path)
    variable_por_dia = [0] * dias_mes
    variable_por_cat: dict[str, int] = {}
    total_variable = 0
    total_fijo_pagado = 0
    for g in gastos:
        if g["categoria"] in fijos_cat:
            total_fijo_pagado += g["monto"]
        else:
            d = parsear_fecha(g["fecha"]).day
            variable_por_dia[d - 1] += g["monto"]
            total_variable += g["monto"]
            k = db.normalizar_ingrediente(g["categoria"])           # misma normalización que usan las reglas de cuenta
            variable_por_cat[k] = variable_por_cat.get(k, 0) + g["monto"]

    # Acumulado día a día, solo hasta hoy (los días futuros no se grafican)
    acumulado, corriente = [], 0
    for d in range(hoy.day):
        corriente += variable_por_dia[d]
        acumulado.append(corriente)

    ritmo = total_variable / hoy.day                       # gasto variable medio por día transcurrido

    # --- Bolsillos de dinero: cada cuenta con su saldo; los abonos futuros se suman el día que llegan
    with db.get_connection(db_path) as conn:
        if cuenta_id:
            filas = conn.execute("SELECT id, nombre, tipo, saldo FROM cuentas WHERE id = ?", (int(cuenta_id),)).fetchall()
        else:
            filas = conn.execute("SELECT id, nombre, tipo, saldo FROM cuentas ORDER BY id").fetchall()
    cuentas = [dict(r) for r in filas]
    pendientes = _abonos_pendientes_mes(hoy, cuenta_id, db_path)
    ingresos_pendientes = sum(p["monto"] for p in pendientes)

    saldo_actual = sum(c["saldo"] for c in cuentas)
    libre = 0.0                        # dinero que puede pagar cualquier cosa (incluye fijos)
    bolsillos: dict[int, dict] = {}    # TODAS las cuentas restringidas: {saldo, permitidas}. Una con saldo 0 también
    saldo_restringido = 0              # cuenta: es justo la que espera su abono (p. ej. BAES vacía hasta el día 20)
    for c in cuentas:
        permitidas = [] if cuenta_id else (db.obtener_condicion_cuenta(c["nombre"], c["tipo"]).get("categorias_permitidas") or [])
        if not permitidas:             # sin restricción de categoría (o vista de una sola cuenta)
            libre += c["saldo"]
        else:
            # Un saldo negativo se queda dentro de su cuenta (solo gasta mientras tenga saldo > 0; un abono primero lo cubre)
            bolsillos[c["id"]] = {"saldo": float(c["saldo"]), "permitidas": list(permitidas)}
            saldo_restringido += max(0, c["saldo"])
    fijos_pend = 0 if cuenta_id else fijos_pendiente
    saldo_libre = libre                # antes de descontar fijos (informativo)
    libre -= fijos_pend                # los pagos fijos solo pueden salir de cuentas libres; se descuentan desde ya
    libre_inicial = libre

    # --- Simulación día a día del resto del mes al ritmo actual por categoría.
    # Cada día el gasto de una categoría sale primero de las cuentas restringidas que la permiten (mientras tengan
    # saldo) y el resto de dinero libre. Los abonos entran el día que llegan, no antes: si el abono BAES llega el
    # día 20, la comida de los días anteriores igual se paga con dinero libre.
    ritmo_cat = {cat: v / hoy.day for cat, v in variable_por_cat.items()}
    llegadas: dict[int, list[dict]] = {}
    for p in pendientes:
        llegadas.setdefault(parsear_fecha(p["fecha"]).day, []).append(p)
    cuenta_restringida = set(bolsillos)
    abonos_a_libre = 0.0
    restringido_absorbido = 0.0
    dias_cubiertos = None              # None = el dinero libre no se agota en lo que queda del mes
    for dia in range(hoy.day + 1, dias_mes + 1):
        for p in llegadas.get(dia, []):
            if p["cuenta_id"] in cuenta_restringida:
                bolsillos[p["cuenta_id"]]["saldo"] += p["monto"]
            else:
                libre += p["monto"]
                abonos_a_libre += p["monto"]
        gasto_libre_dia = 0.0
        for cat in sorted(ritmo_cat):
            falta = ritmo_cat[cat]
            for cid in sorted(bolsillos):
                b = bolsillos[cid]
                if falta > 0 and b["saldo"] > 0 and cat in b["permitidas"]:
                    tomar = min(b["saldo"], falta)
                    b["saldo"] -= tomar
                    falta -= tomar
                    restringido_absorbido += tomar
            gasto_libre_dia += falta
        if dias_cubiertos is None and libre < gasto_libre_dia - 1e-9:
            # Primer día en que el dinero libre no alcanza: días completos + la fracción del día que sí cubre
            frac = max(0.0, libre) / gasto_libre_dia if gasto_libre_dia > 0 else 0.0
            dias_cubiertos = (dia - hoy.day - 1) + frac
        libre -= gasto_libre_dia
    if ritmo <= 0:
        dias_alcanza = None
    elif dias_cubiertos is not None:
        dias_alcanza = dias_cubiertos
    else:
        # Aguanta hasta fin de mes. Más allá de esa fecha el valor es conservador (no cuenta saldo restringido sobrante).
        dias_alcanza = dias_restantes + max(0.0, libre) / ritmo
    # Dinero que realmente puede financiar gasto variable de aquí a fin de mes: libre (tras fijos) + abonos libres que
    # llegan + lo que las cuentas restringidas alcanzan a absorber. Es lo que usa el límite del gráfico del Dashboard.
    disponible = libre_inicial + abonos_a_libre + restringido_absorbido
    return {
        "dias_mes": dias_mes,
        "dia_actual": hoy.day,
        "dias_restantes": dias_restantes,
        "acumulado": acumulado,
        "gasto_variable": total_variable,
        "fijos_pagados": total_fijo_pagado,
        "fijos_pendientes": fijos_pend,
        "fijos_categorias": sorted(fijos_cat),
        "ritmo_diario": ritmo,
        "ritmo_fiable": hoy.day >= DIAS_MIN_RITMO,     # con pocos días transcurridos el promedio diario es puro ruido
        "proyeccion_variable_mes": ritmo * dias_mes,
        "saldo_total": int(saldo_actual),
        "saldo_libre": int(saldo_libre),
        "saldo_restringido": int(saldo_restringido),
        "restringido_utilizable": int(round(restringido_absorbido)),
        "ingresos_pendientes_mes": int(ingresos_pendientes),
        "disponible_tras_fijos": int(round(disponible)),
        "necesario_resto_mes": ritmo * dias_restantes,
        "dias_alcanza": dias_alcanza,
    }


# =============================================================================
# Hormigas y concentración
# =============================================================================
def obtener_umbral_hormiga(db_path: Path = db.DB_PATH) -> int:
    with db.get_connection(db_path) as conn:
        r = conn.execute("SELECT valor FROM config_dieta WHERE clave = 'umbral_hormiga'").fetchone()
    try:
        return int(r["valor"]) if r else UMBRAL_HORMIGA_DEFAULT
    except (ValueError, TypeError):
        return UMBRAL_HORMIGA_DEFAULT


def fijar_umbral_hormiga(valor: int, db_path: Path = db.DB_PATH) -> None:
    if int(valor) <= 0:
        raise ValueError("El umbral debe ser mayor a 0.")
    with db.get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO config_dieta (clave, valor) VALUES ('umbral_hormiga', ?) "
            "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor", (str(int(valor)),),
        )


def detectar_hormiga(
    desde: date, hasta: date, umbral: int | None = None, min_rep: int = MIN_REPETICIONES_HORMIGA,
    db_path: Path = db.DB_PATH,
) -> dict:
    """
    Gastos hormiga = gastos de monto <= umbral que se repiten >= min_rep veces con la misma categoría
    y descripción (si no hay descripción se agrupa por categoría+subcategoría).
    """
    umbral = umbral or obtener_umbral_hormiga(db_path)
    grupos: dict[tuple, dict] = {}
    for g in movimientos(desde, hasta, tipo="gasto", db_path=db_path):
        if g["monto"] > umbral:
            continue
        clave = (g["categoria"], _norm_texto(g["descripcion"]) or _norm_texto(g["subcategoria"]) or "(sin detalle)")
        e = grupos.setdefault(clave, {"categoria": clave[0], "detalle": clave[1], "n": 0, "total": 0})
        e["n"] += 1
        e["total"] += g["monto"]
    lista = sorted((e for e in grupos.values() if e["n"] >= min_rep), key=lambda e: -e["total"])
    return {"umbral": umbral, "min_rep": min_rep, "grupos": lista, "total": sum(e["total"] for e in lista)}


def comida_pagada_con_cuentas_libres(desde: date, hasta: date, db_path: Path = db.DB_PATH) -> dict:
    """
    ¿Cuánta comida se pagó con cuentas sin restricción pudiendo usar una cuenta de comida con saldo?
    Conservador: si el gasto no tiene canal registrado y la cuenta de comida restringe canales,
    NO se cuenta (no se puede saber si ahí se podía pagar).
    """
    with db.get_connection(db_path) as conn:
        cuentas = [dict(r) for r in conn.execute("SELECT id, nombre, tipo, saldo FROM cuentas").fetchall()]
    reglas = {c["id"]: db.obtener_condicion_cuenta(c["nombre"], c["tipo"]) for c in cuentas}
    de_comida = [c for c in cuentas if reglas[c["id"]].get("es_desembolso_alimentario") and c["saldo"] > 0]
    libres_ids = {c["id"] for c in cuentas if not (reglas[c["id"]].get("categorias_permitidas") or [])}

    pudo = 0
    total_libres = 0
    for g in movimientos(desde, hasta, tipo="gasto", categoria="comida", db_path=db_path):
        if g["cuenta_id"] not in libres_ids:
            continue
        total_libres += g["monto"]
        for c in de_comida:
            canales = reglas[c["id"]].get("canales_permitidos") or ["todos"]
            if g["canal"]:
                ok, _ = db.permite_gasto_en_cuenta(c["nombre"], c["tipo"], "comida", canal=g["canal"])
            else:
                ok = "todos" in canales      # canal desconocido: solo vale si la cuenta acepta cualquiera
            if ok:
                pudo += g["monto"]
                break
    tope = sum(c["saldo"] for c in de_comida)   # no se puede "haber usado" más saldo del que tiene
    return {
        "comida_en_cuentas_libres": total_libres,
        "pudo_pagarse_con_cuenta_comida": min(pudo, tope) if pudo else 0,
        "cuentas_comida_con_saldo": [c["nombre"] for c in de_comida],
    }


# =============================================================================
# Auditoría numérica (100 % Python) + comentario de Ollama validado
# =============================================================================
def auditar(hoy: date | None = None, db_path: Path = db.DB_PATH) -> dict:
    """Calcula TODAS las cifras de la auditoría del mes en curso. Aquí no interviene ningún modelo."""
    hoy = hoy or date.today()
    ini = hoy.replace(day=1)
    ini_ant = _sumar_meses(ini, -1)
    fin_ant = _fin_de_mes(ini_ant)

    # Comparación justa: este mes llega hasta HOY, así que el mes anterior se corta en el mismo día
    # (si el mes anterior fue más corto, se usa completo). Comparar contra el mes anterior entero
    # daba -80 % a principios de mes con exactamente el mismo ritmo de gasto.
    corte_ant = ini_ant.replace(day=min(hoy.day, fin_ant.day))

    gastos_act = _suma("gasto", ini, hoy, None, db_path)
    ingresos_act = _suma("ingreso", ini, hoy, None, db_path)
    gastos_ant = _suma("gasto", ini_ant, corte_ant, None, db_path)                 # mismo tramo del mes
    gastos_ant_completo = _suma("gasto", ini_ant, fin_ant, None, db_path)
    ingresos_ant = _suma("ingreso", ini_ant, fin_ant, None, db_path)

    ritmo = ritmo_mes(hoy, None, db_path)
    cat_act = gasto_por_categoria(ini, hoy, None, db_path)
    cat_ant = {c["categoria"]: c["monto"] for c in gasto_por_categoria(ini_ant, corte_ant, None, db_path)}
    for c in cat_act:
        ant = cat_ant.get(c["categoria"], 0)
        c["anterior"] = ant
        c["var_pct"] = ((c["monto"] - ant) * 100.0 / ant) if ant > 0 else None   # None = sin mes anterior

    # Concentración por cuenta (cuánto salió de cada una)
    por_cuenta: dict[str, int] = {}
    for g in movimientos(ini, hoy, tipo="gasto", db_path=db_path):
        por_cuenta[g["cuenta"]] = por_cuenta.get(g["cuenta"], 0) + g["monto"]
    conc = [
        {"cuenta": k, "monto": v, "pct": (v * 100.0 / gastos_act) if gastos_act else 0.0}
        for k, v in sorted(por_cuenta.items(), key=lambda kv: -kv[1])
    ]

    hormiga = detectar_hormiga(ini, hoy, db_path=db_path)
    comida = comida_pagada_con_cuentas_libres(ini, hoy, db_path)

    # La variación TOTAL excluye los pagos fijos: el arriendo pagado el día 8 este mes y el 28 el mes pasado
    # produciría +700 % a igual número de días sin que haya cambiado nada en tu forma de gastar.
    fijos = set(ritmo["fijos_categorias"])
    no_fijo_act = sum(c["monto"] for c in cat_act if c["categoria"] not in fijos)
    no_fijo_ant = sum(m for k, m in cat_ant.items() if k not in fijos)

    aud = {
        "hoy": hoy.isoformat(), "periodo": periodo_de(ini), "periodo_anterior": periodo_de(ini_ant),
        "sin_datos": gastos_act == 0 and ingresos_act == 0,
        "ingresos": ingresos_act, "gastos": gastos_act, "balance": ingresos_act - gastos_act,
        "ingresos_anterior": ingresos_ant, "gastos_anterior": gastos_ant,
        "gastos_anterior_completo": gastos_ant_completo, "corte_anterior": corte_ant.isoformat(),
        "dia_corte": corte_ant.day,
        "gastos_no_fijos": no_fijo_act, "gastos_no_fijos_anterior": no_fijo_ant,
        "var_gastos_pct": ((no_fijo_act - no_fijo_ant) * 100.0 / no_fijo_ant) if no_fijo_ant > 0 else None,
        "categorias": cat_act, "concentracion_cuentas": conc,
        "hormiga": hormiga, "comida_cuentas_libres": comida, "ritmo": ritmo,
    }
    aud["alertas"] = _alertas(aud)
    return aud


def _alertas(a: dict) -> list[str]:
    """Reglas fijas que generan las alertas. Todas las cifras salen de `a`, nunca de un modelo."""
    out: list[str] = []
    r = a["ritmo"]
    if a["sin_datos"]:
        return ["No hay movimientos registrados este mes: la auditoría no tiene datos."]
    # Con pocos días transcurridos el promedio diario es ruido: no se alerta "no alcanza" todavía
    if r["ritmo_fiable"] and r["dias_alcanza"] is not None and r["dias_alcanza"] < r["dias_restantes"]:
        incluye = (f" (considera {fmt_clp(r['ingresos_pendientes_mes'])} de abonos que llegan este mes)"
                   if r["ingresos_pendientes_mes"] > 0 else "")
        faltante = r["necesario_resto_mes"] - max(0, r["disponible_tras_fijos"])
        if faltante > 0:
            detalle_falta = f" (falta {fmt_clp(faltante)})"
        else:
            detalle_falta = " (te quedarás sin saldo libre antes de que llegue el próximo abono)"
        out.append(
            f"Al ritmo actual el dinero disponible{incluye} alcanza para {r['dias_alcanza']:.0f} días y quedan "
            f"{r['dias_restantes']} días del mes{detalle_falta}."
        )
    # Alzas por categoría: solo con suficientes días y sin los pagos fijos (caen un día distinto cada mes)
    if r["dia_actual"] >= DIAS_MIN_COMPARACION:
        for c in a["categorias"]:
            if c["categoria"] in r["fijos_categorias"]:
                continue
            if c["var_pct"] is not None and c["var_pct"] >= UMBRAL_VARIACION_ALERTA and c["monto"] >= MONTO_MIN_ALERTA:
                out.append(
                    f"'{c['categoria']}' subió {c['var_pct']:.0f}% vs. el mismo tramo del mes anterior "
                    f"({fmt_clp(c['anterior'])} → {fmt_clp(c['monto'])})."
                )
    h = a["hormiga"]
    if h["total"] > 0:
        pct = h["total"] * 100.0 / a["gastos"] if a["gastos"] else 0
        out.append(f"Gastos hormiga: {fmt_clp(h['total'])} ({pct:.0f}% del gasto) en {len(h['grupos'])} patrón(es) repetido(s).")
    cl = a["comida_cuentas_libres"]
    if cl["pudo_pagarse_con_cuenta_comida"] > 0:
        out.append(
            f"{fmt_clp(cl['pudo_pagarse_con_cuenta_comida'])} de comida se pagó con cuentas libres pudiendo usar "
            f"{', '.join(cl['cuentas_comida_con_saldo'])}."
        )
    if r["fijos_pendientes"] > 0:
        out.append(f"Faltan por pagar {fmt_clp(r['fijos_pendientes'])} en pagos fijos este mes.")
    return out


def resumen_para_llm(a: dict) -> str:
    """Resumen corto (≤ 15 líneas) con cifras ya calculadas. Es lo ÚNICO que ve el modelo."""
    if a["sin_datos"]:
        return "Sin movimientos registrados este mes."
    r = a["ritmo"]
    var = f"{a['var_gastos_pct']:+.0f}%" if a["var_gastos_pct"] is not None else "sin mes anterior para comparar"
    lineas = [
        f"Período: {a['periodo']} (día {r['dia_actual']} de {r['dias_mes']}).",
        f"Ingresos: {fmt_clp(a['ingresos'])}. Gastos: {fmt_clp(a['gastos'])}. Balance: {fmt_clp(a['balance'])}.",
        f"Gastos del mes anterior hasta el día {a['dia_corte']}: {fmt_clp(a['gastos_anterior'])} "
        f"(mes completo: {fmt_clp(a['gastos_anterior_completo'])}).",
        f"Sin contar pagos fijos, a igual número de días: este mes {fmt_clp(a['gastos_no_fijos'])} vs. "
        f"{fmt_clp(a['gastos_no_fijos_anterior'])} el mes anterior (variación: {var}).",
    ]
    if r["dia_actual"] < DIAS_MIN_COMPARACION:
        lineas.append(f"Aviso: solo han pasado {r['dia_actual']} días del mes; comparaciones y ritmo son poco fiables aún.")
    top = a["categorias"][:4]
    if top:
        partes = []
        for c in top:
            v = f", {c['var_pct']:+.0f}% vs. mismo tramo del mes anterior" if c["var_pct"] is not None else ""
            partes.append(f"{c['categoria']} {fmt_clp(c['monto'])} ({c['pct']:.0f}%{v})")
        lineas.append("Categorías principales: " + "; ".join(partes) + ".")
    if a["concentracion_cuentas"]:
        c0 = a["concentracion_cuentas"][0]
        lineas.append(f"Cuenta más usada: {c0['cuenta']} con {fmt_clp(c0['monto'])} ({c0['pct']:.0f}% del gasto).")
    h = a["hormiga"]
    lineas.append(
        f"Gastos hormiga (≤ {fmt_clp(h['umbral'])}, repetidos {h['min_rep']}+ veces): {fmt_clp(h['total'])} en {len(h['grupos'])} patrón(es)."
        + (f" El mayor: '{h['grupos'][0]['detalle']}' ({h['grupos'][0]['n']} veces, {fmt_clp(h['grupos'][0]['total'])})." if h["grupos"] else "")
    )
    cl = a["comida_cuentas_libres"]
    lineas.append(
        f"Comida pagada con cuentas libres: {fmt_clp(cl['comida_en_cuentas_libres'])}; "
        f"de eso, podía pagarse con una cuenta de comida: {fmt_clp(cl['pudo_pagarse_con_cuenta_comida'])}."
    )
    dias = f"{r['dias_alcanza']:.0f} días" if r["dias_alcanza"] is not None else "no calculable (sin gasto variable)"
    lineas.append(
        f"Ritmo de gasto variable: {fmt_clp(r['ritmo_diario'])} por día; el dinero disponible tras pagos fijos "
        f"({fmt_clp(r['disponible_tras_fijos'])}; considera {fmt_clp(r['ingresos_pendientes_mes'])} de abonos por llegar este mes y, "
        f"de las cuentas restringidas, solo lo que se alcanzará a gastar) alcanza {dias}; quedan {r['dias_restantes']} días del mes."
    )
    if r["fijos_pendientes"] > 0:
        lineas.append(f"Pagos fijos pendientes: {fmt_clp(r['fijos_pendientes'])}.")
    if a["alertas"]:
        lineas.append("Alertas calculadas: " + " | ".join(a["alertas"]))
    return "\n".join(lineas)


# Número con signo, símbolo y unidad opcionales. El signo solo cuenta si NO va pegado a una palabra o dígito
# (así "2026-12" no se lee como "2026" y "-12").
_RE_CIFRA = re.compile(r"(?<![\w.,])([+\-−–])?\s?(\$)?\s?(\d[\d.,]*\d|\d)(?:\s?(%)|\s(pesos|clp)\b)?", re.IGNORECASE)


def _valor_cifra(crudo: str, es_dinero: bool = False) -> Decimal | None:
    """
    Convierte '90.000' -> 90000, '12,5' -> 12.5, '12.5' -> 12.5, '1.234,5' -> 1234.5.
    Convención chilena: el punto agrupa miles (grupos de 3) y la coma es el decimal.
    Si lleva símbolo de moneda ($ o CLP), también acepta comas de miles estilo inglés ('$12,500' -> 12500)
    porque los modelos locales suelen mezclar formatos.
    """
    try:
        if re.fullmatch(r"\d{1,3}(\.\d{3})+", crudo):                      # 1.234 / 1.234.567 -> miles
            return Decimal(crudo.replace(".", ""))
        if es_dinero and re.fullmatch(r"\d{1,3}(,\d{3})+", crudo):         # $12,500 -> miles (estilo inglés)
            return Decimal(crudo.replace(",", ""))
        if "," in crudo and "." in crudo:                                    # el último separador es el decimal
            ult = max(crudo.rfind(","), crudo.rfind("."))
            ent = re.sub(r"[.,]", "", crudo[:ult])
            return Decimal(f"{ent}.{crudo[ult + 1:]}")
        return Decimal(crudo.replace(",", "."))                              # 12,5 / 12.5 -> decimal
    except InvalidOperation:
        return None


def _palabra(texto: str) -> str:
    """Primeras 3 letras sin tildes ni mayúsculas ('días' -> 'dia'); '' si no hay palabra."""
    s = unicodedata.normalize("NFKD", texto or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return s[:3]


def _cifras(texto: str) -> list[dict]:
    """
    Extrae cada cifra con su significado mínimo: valor, tipo ('$', '%' o 'n'), signo EXPLÍCITO ('+', '-' o '')
    y la palabra anterior/siguiente (para distinguir '3 patrones' de '3 compras').
    Un número pelado >= 1000 se trata como dinero (el resumen siempre escribe los montos como $12.345).
    """
    # Las fechas AAAA-MM(-DD) se neutralizan: '2026-12' no es la cifra 12 ni un número restado
    texto = re.sub(r"\b\d{4}-\d{2}(?:-\d{2})?\b", "FECHA", texto or "")
    salida = []
    for m in _RE_CIFRA.finditer(texto):
        es_dinero = bool(m.group(2) or m.group(5))
        valor = _valor_cifra(m.group(3), es_dinero=es_dinero)
        if valor is None:
            continue
        tipo = "%" if m.group(4) else ("$" if es_dinero else "n")
        if tipo == "n" and valor >= 1000:
            tipo = "$"
        signo = (m.group(1) or "")
        signo = "-" if signo in ("-", "−", "–") else signo
        if valor == 0:
            signo = ""                                                      # '-0%' es 0%
        sig = re.match(r"[^\w\d]*([^\W\d_]+)", texto[m.end():])
        ant = re.search(r"([^\W\d_]+)[^\w]*$", texto[:m.start()])
        salida.append({
            "texto": m.group(0).strip(), "valor": valor, "tipo": tipo, "signo": signo,
            "ant": _palabra(ant.group(1)) if ant else "", "sig": _palabra(sig.group(1)) if sig else "",
        })
    return salida


def validar_cifras_detallado(texto_modelo: str, resumen: str) -> tuple[list[str], list[str]]:
    """
    Contrasta las cifras del modelo con las del resumen calculado por Python. Devuelve dos listas:

    - no_verificadas: la cifra NO existe en el resumen con ese valor y ese tipo ($, %, número), o el modelo
      escribió un signo explícito (+/-) que no coincide con el del resumen.
    - dudosas: números chicos sueltos (< 1000, sin $ ni %) que sí existen en el resumen, pero rodeados de
      palabras distintas ('3 compras' donde el resumen dice '3 patrones'): puede ser otra cosa.

    LÍMITE (no se puede arreglar con regex): esto comprueba que la cifra EXISTA, no que se refiera a lo
    correcto. Si el modelo dice 'transporte 45 %' y el 45 % del resumen era de comida, no se detecta.
    """
    base = _cifras(resumen)
    estrictas = {(c["valor"], c["tipo"], c["signo"]) for c in base}
    laxas = {(c["valor"], c["tipo"]) for c in base}
    no_verificadas: list[str] = []
    dudosas: list[str] = []
    for c in _cifras(texto_modelo):
        clave = (c["valor"], c["tipo"])
        if c["signo"]:
            ok = (c["valor"], c["tipo"], c["signo"]) in estrictas
        else:
            ok = clave in laxas
        if not ok:
            no_verificadas.append(c["texto"])
            continue
        if c["tipo"] == "n":
            # Mismo número, pero ¿con la misma palabra al lado en el resumen? (si el modelo no deja contexto, se acepta)
            ctx_modelo = {x for x in (c["ant"], c["sig"]) if x}
            if ctx_modelo:
                ctx_resumen = {x for b in base if (b["valor"], b["tipo"]) == clave for x in (b["ant"], b["sig"]) if x}
                if not (ctx_modelo & ctx_resumen):
                    dudosas.append(c["texto"])
    return no_verificadas, dudosas


def validar_cifras(texto_modelo: str, resumen: str) -> list[str]:
    """Devuelve las cifras que el modelo escribió y que NO aparecen (con igual valor, tipo y signo) en el resumen."""
    return validar_cifras_detallado(texto_modelo, resumen)[0]


def comentar_con_ollama(resumen: str, modelo: str) -> dict:
    """
    Pide a Ollama un diagnóstico SOLO a partir del resumen ya calculado. Luego revisa que todas las
    cifras del texto existan en el resumen; las que no, quedan listadas en 'cifras_no_verificadas'.
    """
    import dieta_logica  # import local: evita dependencias circulares al cargar el módulo

    prompt = f"""Eres un asesor de finanzas personales directo y crítico. Recibirás un resumen con cifras YA CALCULADAS.
Reglas estrictas:
- Usa SOLO números que aparezcan textualmente en el resumen. No sumes, no restes, no calcules porcentajes nuevos.
- Si necesitas una cifra que no está, descríbela con palabras (por ejemplo "bastante más") en lugar de inventarla.
- Sé concreto: nombra categorías, cuentas y patrones del resumen. Nada de consejos genéricos.

RESUMEN:
{resumen}

Responde ÚNICAMENTE con un JSON válido con esta forma:
{{"diagnostico": "3 a 5 frases: dónde se está yendo la plata y qué tan sano es el mes",
  "recorte": "el recorte de mayor impacto, en 1 o 2 frases",
  "alertas": ["alertas a atender antes de fin de mes, máximo 3, una frase cada una"]}}"""
    res = dieta_logica._llamar_ollama_json(
        {
            "model": modelo, "prompt": prompt, "format": "json", "stream": True, "keep_alive": 0,
            "options": {"temperature": 0.2, "num_predict": 700},
        },
        timeout=600,
    )
    diag = str(res.get("diagnostico", "")).strip()
    recorte = str(res.get("recorte", "")).strip()
    alertas = [str(x).strip() for x in (res.get("alertas") or []) if str(x).strip()][:3]
    todo = " ".join([diag, recorte] + alertas)
    no_verif, dudosas = validar_cifras_detallado(todo, resumen)
    return {
        "diagnostico": diag, "recorte": recorte, "alertas": alertas,
        "cifras_no_verificadas": no_verif, "cifras_dudosas": dudosas,
    }


# =============================================================================
# Cierres mensuales (la "foto" de cada mes)
# =============================================================================
def calcular_cierre(periodo: str, db_path: Path = db.DB_PATH) -> dict:
    """
    Foto de un mes 'AAAA-MM': totales, categorías, subcategorías y movimiento por cuenta, con saldo
    inicial y final. El saldo del pasado se reconstruye hacia atrás desde el saldo actual restando/
    sumando los movimientos posteriores (válido porque todo cambio de saldo pasa por el libro).
    """
    ini = datetime.strptime(periodo + "-01", "%Y-%m-%d").date()
    fin = _fin_de_mes(ini)
    movs = movimientos(ini, fin, db_path=db_path)
    gastos = [m for m in movs if m["tipo"] == "gasto"]
    ingresos = [m for m in movs if m["tipo"] == "ingreso"]

    def agrupar(lista: list[dict], clave) -> list[dict]:
        acum: dict[str, int] = {}
        for m in lista:
            k = clave(m)
            acum[k] = acum.get(k, 0) + m["monto"]
        return [{"nombre": k, "monto": v} for k, v in sorted(acum.items(), key=lambda kv: -kv[1])]

    por_cuenta = []
    with db.get_connection(db_path) as conn:
        cuentas = [dict(r) for r in conn.execute("SELECT id, nombre, saldo FROM cuentas ORDER BY id").fetchall()]
    trans_mes = listar_transferencias(ini, fin, db_path=db_path)
    dia_siguiente = fin.fromordinal(fin.toordinal() + 1)
    trans_post = listar_transferencias(dia_siguiente, None, db_path=db_path)

    for c in cuentas:
        cid = c["id"]
        ing_mes = sum(m["monto"] for m in ingresos if m["cuenta_id"] == cid)
        gas_mes = sum(m["monto"] for m in gastos if m["cuenta_id"] == cid)
        t_in_mes = sum(t["monto"] for t in trans_mes if t["cuenta_destino_id"] == cid)
        t_out_mes = sum(t["monto"] for t in trans_mes if t["cuenta_origen_id"] == cid)

        ing_post = _suma("ingreso", dia_siguiente, None, cid, db_path)
        gas_post = _suma("gasto", dia_siguiente, None, cid, db_path)
        t_in_post = sum(t["monto"] for t in trans_post if t["cuenta_destino_id"] == cid)
        t_out_post = sum(t["monto"] for t in trans_post if t["cuenta_origen_id"] == cid)

        saldo_final = c["saldo"] - ing_post + gas_post - t_in_post + t_out_post
        saldo_inicial = saldo_final - ing_mes + gas_mes - t_in_mes + t_out_mes
        por_cuenta.append({
            "cuenta": c["nombre"], "ingresos": ing_mes, "gastos": gas_mes,
            "saldo_inicial": saldo_inicial, "saldo_final": saldo_final,
        })

    anterior = _sumar_meses(ini, -1)
    gas_ant = _suma("gasto", anterior, _fin_de_mes(anterior), None, db_path)
    total_gastos = sum(m["monto"] for m in gastos)
    h = detectar_hormiga(ini, fin, db_path=db_path)
    return {
        "periodo": periodo,
        "ingresos": sum(m["monto"] for m in ingresos),
        "gastos": total_gastos,
        "balance": sum(m["monto"] for m in ingresos) - total_gastos,
        "n_movimientos": len(movs),
        "var_gastos_pct": ((total_gastos - gas_ant) * 100.0 / gas_ant) if gas_ant > 0 else None,
        "por_categoria": agrupar(gastos, lambda m: m["categoria"]),
        "por_subcategoria": agrupar([m for m in gastos if m["subcategoria"]], lambda m: f"{m['categoria']} / {m['subcategoria']}"),
        "ingresos_por_categoria": agrupar(ingresos, lambda m: m["categoria"]),
        "por_cuenta": por_cuenta,
        "hormiga_total": h["total"],
    }


def guardar_cierre(periodo: str, db_path: Path = db.DB_PATH) -> dict:
    """Calcula y guarda (reemplazando si existía) el cierre de un mes."""
    datos = calcular_cierre(periodo, db_path)
    with db.get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO cierres_mensuales (periodo, creado_en, datos_json) VALUES (?, ?, ?) "
            "ON CONFLICT(periodo) DO UPDATE SET creado_en = excluded.creado_en, datos_json = excluded.datos_json",
            (periodo, datetime.now().isoformat(timespec="seconds"), json.dumps(datos, ensure_ascii=False)),
        )
    return datos


def cerrar_meses_pendientes(hoy: date | None = None, db_path: Path = db.DB_PATH) -> list[str]:
    """Guarda el cierre de todos los meses ya terminados (desde el primer movimiento) que no tengan uno."""
    hoy = hoy or date.today()
    with db.get_connection(db_path) as conn:
        r = conn.execute(
            "SELECT MIN(f) AS primero FROM (SELECT MIN(fecha) AS f FROM gastos UNION ALL SELECT MIN(fecha) FROM ingresos)"
        ).fetchone()
        existentes = {x["periodo"] for x in conn.execute("SELECT periodo FROM cierres_mensuales").fetchall()}
    if not r or not r["primero"]:
        return []
    mes = parsear_fecha(r["primero"]).replace(day=1)
    limite = hoy.replace(day=1)               # el mes en curso NO se cierra
    cerrados = []
    while mes < limite:
        per = periodo_de(mes)
        if per not in existentes:
            guardar_cierre(per, db_path)
            cerrados.append(per)
        mes = _sumar_meses(mes, 1)
    return cerrados


def listar_cierres(db_path: Path = db.DB_PATH) -> list[dict]:
    """Cierres guardados, del más reciente al más antiguo."""
    with db.get_connection(db_path) as conn:
        filas = conn.execute("SELECT periodo, creado_en, datos_json FROM cierres_mensuales ORDER BY periodo DESC").fetchall()
    return [{"periodo": f["periodo"], "creado_en": f["creado_en"], **json.loads(f["datos_json"])} for f in filas]


# =============================================================================
# Listas para desplegables
# =============================================================================
def categorias_conocidas(db_path: Path = db.DB_PATH) -> list[str]:
    with db.get_connection(db_path) as conn:
        usadas = [r["categoria"] for r in conn.execute("SELECT DISTINCT categoria FROM gastos").fetchall()]
    return sorted(set(CATEGORIAS_BASE) | set(usadas))


def subcategorias_conocidas(categoria: str | None = None, db_path: Path = db.DB_PATH) -> list[str]:
    sql, params = "SELECT DISTINCT subcategoria FROM gastos WHERE subcategoria != ''", []
    if categoria:
        sql += " AND categoria = ?"; params.append(_norm_texto(categoria))
    with db.get_connection(db_path) as conn:
        return sorted(r["subcategoria"] for r in conn.execute(sql, params).fetchall())


def etiquetas_conocidas(db_path: Path = db.DB_PATH) -> list[str]:
    with db.get_connection(db_path) as conn:
        filas = conn.execute("SELECT etiquetas FROM gastos WHERE etiquetas != ''").fetchall()
    return sorted({e for f in filas for e in f["etiquetas"].split(",") if e})
