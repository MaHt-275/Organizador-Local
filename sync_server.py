"""
sync_server.py — Servidor HTTP local bajo demanda para sincronizar la app móvil con sistema.db.
Solo usa la librería estándar de Python (sin dependencias externas).
"""
from __future__ import annotations

import importlib.util
import json
import secrets
import socket
import threading
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

import db
import economia

DEFAULT_PORT = 8765


def _cargar_mod_calendario():
    """Carga mods/calendario_plan.py o ./calendario_plan.py si existe."""
    base = Path(__file__).resolve().parent
    for cand in (base / "mods" / "calendario_plan.py", base / "calendario_plan.py"):
        if cand.exists():
            spec = importlib.util.spec_from_file_location("calendario_plan_sync", cand)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
    return None


def asegurar_tabla_sync(db_path: Path = db.DB_PATH) -> None:
    """Crea la tabla de idempotencia sync_recibidos si no existe."""
    with db.get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_recibidos (
                sync_id TEXT PRIMARY KEY,
                recibido_en TEXT NOT NULL,
                tipo TEXT NOT NULL,
                estado TEXT NOT NULL,
                detalle TEXT DEFAULT ''
            )
            """
        )


def obtener_ip_local() -> str:
    """Detecta la IP local del PC en la red activa (hotspot o Wi-Fi) sin enviar tráfico externo."""
    for destino in (("192.168.43.1", 80), ("8.8.8.8", 80)):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.5)
                s.connect(destino)
                ip = s.getsockname()[0]
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            continue
    return "127.0.0.1"


def construir_catalogo(db_path: Path = db.DB_PATH) -> dict:
    """
    Devuelve el estado de solo lectura para la app móvil:
    cuentas (con reglas de condiciones_cuentas.json), categorías, ingredientes,
    despensa, último plan semanal, lista de compras y estado del calendario.
    """
    economia.asegurar_esquema(db_path=db_path)
    with db.get_connection(db_path) as conn:
        cuentas_rows = conn.execute("SELECT id, nombre, tipo, saldo FROM cuentas ORDER BY id").fetchall()
        despensa_rows = conn.execute(
            "SELECT ingrediente, cantidad, unidad, ultima_actualizacion FROM despensa ORDER BY ingrediente"
        ).fetchall()
        ultimo_plan_row = conn.execute(
            "SELECT id, fecha_creacion, presupuesto_asignado, plan_json, compras_json "
            "FROM plan_semanal ORDER BY id DESC LIMIT 1"
        ).fetchone()

    cuentas = []
    for c in cuentas_rows:
        regla = db.obtener_condicion_cuenta(c["nombre"], c["tipo"])
        cuentas.append(
            {
                "id": int(c["id"]),
                "nombre": str(c["nombre"]),
                "tipo": str(c["tipo"]),
                "saldo": int(c["saldo"]),
                "condicion": regla,
            }
        )

    cats = ["comida"]
    for cat in economia.categorias_conocidas(db_path=db_path):
        if cat not in cats:
            cats.append(cat)

    plan_actual = None
    lista_compras = None
    if ultimo_plan_row:
        plan_actual = {
            "id": int(ultimo_plan_row["id"]),
            "fecha_creacion": str(ultimo_plan_row["fecha_creacion"]),
            "presupuesto_asignado": int(ultimo_plan_row["presupuesto_asignado"]),
            "plan": json.loads(ultimo_plan_row["plan_json"]),
        }
        lista_compras = json.loads(ultimo_plan_row["compras_json"] or "{}")

    cal_estado = None
    mod_cal = _cargar_mod_calendario()
    if mod_cal is not None:
        try:
            mod_cal.asegurar_tablas(db_path)
            cal_estado = mod_cal.calendario(db_path=db_path)
        except Exception:
            cal_estado = None

    return {
        "generado_en": datetime.now().isoformat(timespec="seconds"),
        "cuentas": cuentas,
        "categorias_gasto": cats,
        "subcategorias": economia.subcategorias_conocidas(db_path=db_path),
        "canales": ["supermercado", "feria", "carniceria", "panaderia", "granel", "otro"],
        "ingredientes": db.obtener_ingredientes_conocidos(db_path=db_path),
        "unidades": list(db.UNIDADES_VALIDAS),
        "despensa": [
            {
                "ingrediente": str(r["ingrediente"]),
                "cantidad": round(float(r["cantidad"]), 2),
                "unidad": str(r["unidad"]),
                "ultima_actualizacion": str(r["ultima_actualizacion"]),
            }
            for r in despensa_rows
        ],
        "plan_semanal": plan_actual,
        "lista_compras": lista_compras,
        "calendario": cal_estado,
    }


def _resolver_cuenta_id(ev: dict, db_path: Path) -> int:
    if ev.get("cuenta_id") is not None:
        return int(ev["cuenta_id"])
    nom = str(ev.get("cuenta_nombre") or ev.get("cuenta") or "").strip()
    if not nom:
        raise ValueError("Falta 'cuenta_id' o 'cuenta_nombre'.")
    with db.get_connection(db_path) as conn:
        row = conn.execute("SELECT id FROM cuentas WHERE LOWER(nombre) = LOWER(?)", (nom,)).fetchone()
    if not row:
        raise ValueError(f"No existe la cuenta '{nom}'.")
    return int(row["id"])


def _resolver_cuenta_id_clave(ev: dict, clave_id: str, clave_nom: str, db_path: Path) -> int:
    if ev.get(clave_id) is not None:
        return int(ev[clave_id])
    nom = str(ev.get(clave_nom) or "").strip()
    if not nom:
        raise ValueError(f"Falta '{clave_id}' o '{clave_nom}'.")
    with db.get_connection(db_path) as conn:
        row = conn.execute("SELECT id FROM cuentas WHERE LOWER(nombre) = LOWER(?)", (nom,)).fetchone()
    if not row:
        raise ValueError(f"No existe la cuenta '{nom}'.")
    return int(row["id"])


def _aplicar_despensa_delta(ev: dict, db_path: Path) -> str:
    ing = db.normalizar_ingrediente(ev.get("ingrediente", ""))
    if not ing:
        raise ValueError("Falta 'ingrediente'.")
    delta = float(ev.get("delta", 0))
    if delta == 0:
        raise ValueError("'delta' no puede ser 0.")
    unidad = str(ev.get("unidad", "g")).strip()
    if unidad not in db.UNIDADES_VALIDAS:
        raise ValueError(f"Unidad inválida '{unidad}'.")

    with db.get_connection(db_path) as conn:
        actual = conn.execute(
            "SELECT cantidad, unidad FROM despensa WHERE ingrediente = ?", (ing,)
        ).fetchone()

    if not actual:
        nueva_cant = max(0.0, round(delta, 3))
        db.fijar_stock(ing, nueva_cant, unidad, db_path=db_path)
        return f"Creado {ing}: {nueva_cant} {unidad}"

    cant_act = float(actual["cantidad"])
    u_act = str(actual["unidad"]).strip()
    conv, _ = db.convertir_cantidad_puente(ing, delta, unidad, u_act)
    if conv is None:
        raise ValueError(f"No se puede sumar '{unidad}' a '{ing}' guardado en '{u_act}'.")

    if u_act == "kg":
        conv = conv / 1000.0
    elif u_act == "L":
        conv = conv / 1000.0

    nueva_cant = max(0.0, round(cant_act + conv, 3))
    db.fijar_stock(ing, nueva_cant, u_act, db_path=db_path)
    return f"Actualizado {ing}: {cant_act} -> {nueva_cant} {u_act}"


def _aplicar_despensa_fijar(ev: dict, db_path: Path) -> str:
    ing = db.normalizar_ingrediente(ev.get("ingrediente", ""))
    if not ing:
        raise ValueError("Falta 'ingrediente'.")
    cantidad = float(ev.get("cantidad", 0))
    if cantidad < 0:
        raise ValueError("La cantidad no puede ser negativa.")
    unidad = str(ev.get("unidad", "g")).strip()
    if unidad not in db.UNIDADES_VALIDAS:
        raise ValueError(f"Unidad inválida '{unidad}'.")

    ts_ev = str(ev.get("timestamp") or "").strip()
    if ts_ev:
        with db.get_connection(db_path) as conn:
            actual = conn.execute(
                "SELECT ultima_actualizacion FROM despensa WHERE ingrediente = ?", (ing,)
            ).fetchone()
        if actual and str(actual["ultima_actualizacion"] or "") > ts_ev:
            return f"ignorado_antiguo:{actual['ultima_actualizacion']}"

    db.fijar_stock(ing, round(cantidad, 3), unidad, db_path=db_path)
    return f"Fijado {ing}: {round(cantidad, 3)} {unidad}"


def _aplicar_compra_boleta(ev: dict, db_path: Path) -> str:
    """
    Registra una compra agrupada por boleta:
    1) Crea UN solo gasto en `gastos` (validando reglas de cuenta/canal, ej. BAES).
    2) Actualiza el precio real (`fuente='real'`) de cada ítem comprado.
    3) Suma la cantidad real comprada a `despensa`.
    """
    items = ev.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("La boleta debe incluir una lista no vacía en 'items'.")

    # Validar todos los ítems antes de tocar la base de datos
    items_limpios = []
    suma_items = 0
    for idx, it in enumerate(items, start=1):
        ing = db.normalizar_ingrediente(it.get("ingrediente", ""))
        if not ing:
            raise ValueError(f"Ítem #{idx}: falta 'ingrediente'.")
        cant = float(it.get("cantidad", 0))
        if cant <= 0:
            raise ValueError(f"Ítem #{idx} ({ing}): 'cantidad' debe ser > 0.")
        unidad = str(it.get("unidad", "g")).strip()
        if unidad not in db.UNIDADES_VALIDAS:
            raise ValueError(f"Ítem #{idx} ({ing}): unidad inválida '{unidad}'.")
        precio_real = int(it.get("precio_real", 0))
        if precio_real <= 0:
            raise ValueError(f"Ítem #{idx} ({ing}): 'precio_real' debe ser > 0.")
        suma_items += precio_real
        items_limpios.append(
            {"ingrediente": ing, "cantidad": cant, "unidad": unidad, "precio_real": precio_real}
        )

    monto_total = int(ev.get("monto_total") or suma_items)
    if monto_total <= 0:
        raise ValueError("El monto total de la boleta debe ser > 0.")

    cid = _resolver_cuenta_id(ev, db_path)
    canal = str(ev.get("canal") or "todos")
    desc = str(ev.get("descripcion") or "").strip()
    if not desc:
        nombres = ", ".join(x["ingrediente"] for x in items_limpios[:4])
        extra = f" (+{len(items_limpios) - 4})" if len(items_limpios) > 4 else ""
        desc = f"Compra boleta ({len(items_limpios)} ítems): {nombres}{extra}"

    # 1. Registrar el gasto único (valida reglas de cuenta/canal/sellos)
    gid = economia.registrar_gasto(
        cuenta_id=cid,
        categoria=str(ev.get("categoria") or "comida"),
        monto=monto_total,
        descripcion=desc,
        fecha=ev.get("fecha"),
        subcategoria=str(ev.get("subcategoria") or "compra_semanal"),
        etiquetas=str(ev.get("etiquetas") or "boleta,movil"),
        canal=canal,
        sellos_negras=ev.get("sellos_negras"),
        db_path=db_path,
    )

    # 2. Actualizar precios reales y sumar stock a despensa
    for it in items_limpios:
        db.registrar_precio(
            ingrediente=it["ingrediente"],
            precio_total=it["precio_real"],
            cantidad_envase=it["cantidad"],
            unidad=it["unidad"],
            fuente="real",
            respetar_real=False,
            db_path=db_path,
        )
        _aplicar_despensa_delta(
            {"ingrediente": it["ingrediente"], "delta": it["cantidad"], "unidad": it["unidad"]},
            db_path=db_path,
        )

    return f"Boleta #{gid} (${monto_total:,}): {len(items_limpios)} ítems actualizados en precios y despensa."


def _aplicar_comida_cumplida(ev: dict, db_path: Path) -> str:
    """
    Marca una comida del plan semanal como hecha en el mod Calendario y descuenta sus
    ingredientes de la despensa. Si no hay plan activo, inicia el último plan automáticamente.
    """
    mod_cal = _cargar_mod_calendario()
    if mod_cal is None:
        raise RuntimeError("No se encontró el módulo calendario_plan.py en el PC.")

    mod_cal.asegurar_tablas(db_path)
    dia_idx = int(ev["dia_idx"])
    tipo = str(ev.get("comida") or ev.get("tipo_comida") or "").strip().lower()
    if not tipo:
        raise ValueError("Falta 'comida' (ej. almuerzo, merienda, cena).")

    ej = mod_cal.ejecucion_activa(db_path)
    if not ej:
        plan_id = ev.get("plan_id")
        mod_cal.iniciar_plan(fecha_inicio=date.today(), plan_id=int(plan_id) if plan_id else None, db_path=db_path)
        ej = mod_cal.ejecucion_activa(db_path)

    # Idempotencia por comida: si ya estaba marcada como hecha en el PC, no descontar de nuevo
    with db.get_connection(db_path) as conn:
        ya = conn.execute(
            "SELECT 1 FROM plan_comidas_hechas WHERE ejecucion_id=? AND dia_idx=? AND tipo=?",
            (ej["id"], dia_idx, tipo),
        ).fetchone()
    if ya:
        return f"Comida (día {dia_idx + 1}, {tipo}) ya estaba marcada como hecha."

    res = mod_cal.marcar_comida(dia_idx, tipo, db_path=db_path)
    n_desc = len(res.get("descontado") or [])
    n_sin = len(res.get("sin_stock") or [])
    return f"Comida hecha (día {dia_idx + 1}, {tipo}): {n_desc} descontado(s), {n_sin} sin stock."


def procesar_lote_sync(eventos: list[dict], db_path: Path = db.DB_PATH) -> dict:
    """
    Procesa un lote de eventos enviados por la app móvil garantizando idempotencia por sync_id (UUID).
    """
    economia.asegurar_esquema(db_path=db_path)
    asegurar_tabla_sync(db_path=db_path)

    if not isinstance(eventos, list):
        raise ValueError("El campo 'eventos' debe ser una lista JSON.")

    resultados = []
    conteo = {"ok": 0, "duplicado": 0, "error": 0}
    ahora = datetime.now().isoformat(timespec="seconds")

    for ev in eventos:
        if not isinstance(ev, dict):
            conteo["error"] += 1
            resultados.append({"sync_id": None, "estado": "error", "detalle": "Evento inválido (no es objeto JSON)."})
            continue

        sid = str(ev.get("sync_id") or "").strip()
        tipo = str(ev.get("tipo") or "").strip().lower()
        if not sid:
            conteo["error"] += 1
            resultados.append({"sync_id": None, "estado": "error", "detalle": "Falta 'sync_id' (UUID único)."})
            continue

        with db.get_connection(db_path) as conn:
            ya = conn.execute("SELECT estado FROM sync_recibidos WHERE sync_id = ?", (sid,)).fetchone()
        if ya:
            conteo["duplicado"] += 1
            resultados.append({"sync_id": sid, "estado": "duplicado", "detalle": "Evento ya sincronizado."})
            continue

        try:
            if tipo == "gasto":
                cid = _resolver_cuenta_id(ev, db_path)
                gid = economia.registrar_gasto(
                    cuenta_id=cid,
                    categoria=str(ev.get("categoria") or "comida"),
                    monto=int(ev["monto"]),
                    descripcion=str(ev.get("descripcion") or ""),
                    fecha=ev.get("fecha"),
                    subcategoria=str(ev.get("subcategoria") or ""),
                    etiquetas=str(ev.get("etiquetas") or ""),
                    canal=str(ev.get("canal") or "todos"),
                    sellos_negras=ev.get("sellos_negras"),
                    db_path=db_path,
                )
                detalle = f"Gasto #{gid} registrado."
            elif tipo == "ingreso":
                cid = _resolver_cuenta_id(ev, db_path)
                iid = economia.registrar_ingreso(
                    cuenta_id=cid,
                    monto=int(ev["monto"]),
                    categoria=str(ev.get("categoria") or "otros"),
                    descripcion=str(ev.get("descripcion") or ""),
                    fecha=ev.get("fecha"),
                    origen="movil",
                    db_path=db_path,
                )
                detalle = f"Ingreso #{iid} registrado."
            elif tipo == "despensa_delta":
                detalle = _aplicar_despensa_delta(ev, db_path)
            elif tipo == "despensa_fijar":
                detalle = _aplicar_despensa_fijar(ev, db_path)
            elif tipo == "compra_boleta":
                detalle = _aplicar_compra_boleta(ev, db_path)
            elif tipo == "comida_cumplida":
                detalle = _aplicar_comida_cumplida(ev, db_path)
            elif tipo == "transferencia":
                orig_id = _resolver_cuenta_id_clave(ev, "cuenta_origen_id", "cuenta_origen", db_path)
                dest_id = _resolver_cuenta_id_clave(ev, "cuenta_destino_id", "cuenta_destino", db_path)
                tid = economia.registrar_transferencia(
                    cuenta_origen_id=orig_id,
                    cuenta_destino_id=dest_id,
                    monto=int(ev["monto"]),
                    descripcion=str(ev.get("descripcion") or ""),
                    fecha=ev.get("fecha"),
                    origen="movil",
                    db_path=db_path,
                )
                detalle = f"Transferencia #{tid} registrada."
            else:
                raise ValueError(f"Tipo de evento no soportado: '{tipo}'.")

            with db.get_connection(db_path) as conn:
                conn.execute(
                    "INSERT INTO sync_recibidos (sync_id, recibido_en, tipo, estado, detalle) VALUES (?, ?, ?, 'ok', ?)",
                    (sid, ahora, tipo, detalle),
                )
            conteo["ok"] += 1
            resultados.append({"sync_id": sid, "estado": "ok", "detalle": detalle})
        except Exception as e:
            conteo["error"] += 1
            resultados.append({"sync_id": sid, "estado": "error", "detalle": str(e)})

    return {"resumen": conteo, "resultados": resultados}


class SyncServerManager:
    """Controlador del servidor HTTP efímero en segundo plano."""

    def __init__(
        self,
        puerto: int = DEFAULT_PORT,
        db_path: Path = db.DB_PATH,
        on_log: Callable[[str], None] | None = None,
        on_sync_done: Callable[[], None] | None = None,
    ):
        self.puerto = int(puerto)
        self.db_path = db_path
        self.on_log = on_log
        self.on_sync_done = on_sync_done
        self.token = secrets.token_hex(4)
        self.ip = obtener_ip_local()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://{self.ip}:{self.puerto}"

    @property
    def payload_qr(self) -> str:
        return f"{self.url}|{self.token}"

    def _log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    def iniciar(self) -> None:
        asegurar_tabla_sync(self.db_path)
        manager = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                pass

            def _send_json(self, code: int, data: dict) -> None:
                body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _check_auth(self) -> bool:
                tok = (self.headers.get("X-Sync-Token") or "").strip()
                if tok != manager.token:
                    self._send_json(401, {"error": "Token inválido o faltante (header X-Sync-Token)."})
                    manager._log(f"[401] Acceso rechazado desde {self.client_address[0]}")
                    return False
                return True

            def do_GET(self):  # noqa: N802
                if self.path == "/api/ping":
                    self._send_json(200, {"status": "ok", "app": "OrganizadorLocal"})
                    return
                if self.path == "/api/catalogo":
                    if not self._check_auth():
                        return
                    try:
                        cat = construir_catalogo(db_path=manager.db_path)
                        manager._log(
                            f"[GET /api/catalogo] Enviado a {self.client_address[0]} "
                            f"({len(cat['cuentas'])} cuentas, plan={'sí' if cat['plan_semanal'] else 'no'})"
                        )
                        self._send_json(200, cat)
                    except Exception as e:
                        self._send_json(500, {"error": str(e)})
                    return
                self._send_json(404, {"error": "Ruta no encontrada."})

            def do_POST(self):  # noqa: N802
                if self.path != "/api/sync":
                    self._send_json(404, {"error": "Ruta no encontrada."})
                    return
                if not self._check_auth():
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(length) if length > 0 else b"{}"
                    data = json.loads(raw.decode("utf-8"))
                    eventos = data.get("eventos", [])
                    res = procesar_lote_sync(eventos, db_path=manager.db_path)
                    r = res["resumen"]
                    manager._log(
                        f"[POST /api/sync] {self.client_address[0]} -> OK: {r['ok']} | Duplicados: {r['duplicado']} | Errores: {r['error']}"
                    )
                    if r["ok"] > 0 and manager.on_sync_done:
                        manager.on_sync_done()
                    self._send_json(200, res)
                except Exception as e:
                    manager._log(f"[ERROR /api/sync] {e}")
                    self._send_json(400, {"error": str(e)})

        self._server = ThreadingHTTPServer(("0.0.0.0", self.puerto), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self._log(f"Servidor escuchando en {self.url} (token: {self.token})")

    def detener(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
            self._log("Servidor detenido.")
