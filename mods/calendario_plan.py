"""
mods/calendario_plan.py — Calendario del plan semanal con fechas reales.

Qué hace (sin tocar el núcleo):
  * "Inicia" un plan en una fecha concreta: cada día pasa a tener fecha real y día de la semana.
  * Muestra qué toca HOY, qué quedó atrasado y qué ya se hizo.
  * "Marcar como hecha" descuenta de la despensa los ingredientes de esa comida (y se puede deshacer).
  * "Dar por comprada la lista" suma a la despensa lo que el plan decía que faltaba comprar.

Tablas propias (se crean solas): plan_ejecucion, plan_comidas_hechas.
Limitación conocida: la despensa guarda lo que compras según el "faltante" del plan, no el envase entero
(si compras 2 envases de 400 g para un faltante de 733 g, el sobrante de 67 g no se registra).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import db

MOD_NAME = "Calendario del Plan"
MOD_DESC = "Plan con fechas reales: qué toca hoy, comidas hechas y descuento automático de la despensa."

DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


# =============================================================================
# Capa de datos (funciones puras, sin interfaz: se pueden probar por separado)
# =============================================================================
def asegurar_tablas(db_path: Path = db.DB_PATH) -> None:
    """Crea las tablas del mod si no existen (idempotente)."""
    with db.get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS plan_ejecucion (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_id INTEGER NOT NULL,           -- plan_semanal.id que se está ejecutando
                fecha_inicio TEXT NOT NULL,         -- fecha real del día 1 del plan
                creado_en TEXT NOT NULL,
                activo INTEGER NOT NULL DEFAULT 1,  -- solo uno activo a la vez
                compra_json TEXT                    -- lo que se sumó a la despensa al "comprar la lista" (NULL = no comprada)
            );
            CREATE TABLE IF NOT EXISTS plan_comidas_hechas (
                ejecucion_id INTEGER NOT NULL,
                dia_idx INTEGER NOT NULL,
                tipo TEXT NOT NULL,
                hecha_en TEXT NOT NULL,
                descontado_json TEXT NOT NULL,      -- qué se descontó de la despensa (para poder deshacer)
                PRIMARY KEY (ejecucion_id, dia_idx, tipo)
            );
            """
        )


def _plan(plan_id: int, db_path: Path) -> dict:
    with db.get_connection(db_path) as conn:
        r = conn.execute("SELECT plan_json, compras_json FROM plan_semanal WHERE id = ?", (plan_id,)).fetchone()
    if not r:
        raise ValueError("El plan ya no existe en la base de datos.")
    return {"plan": json.loads(r["plan_json"]), "compras": json.loads(r["compras_json"] or "{}")}


def ejecucion_activa(db_path: Path = db.DB_PATH) -> dict | None:
    with db.get_connection(db_path) as conn:
        r = conn.execute("SELECT * FROM plan_ejecucion WHERE activo = 1 ORDER BY id DESC LIMIT 1").fetchone()
    return dict(r) if r else None


def iniciar_plan(fecha_inicio: date | None = None, plan_id: int | None = None, db_path: Path = db.DB_PATH) -> int:
    """Activa un plan (por defecto el último generado) empezando en fecha_inicio (por defecto hoy)."""
    fecha_inicio = fecha_inicio or date.today()
    with db.get_connection(db_path) as conn:
        if plan_id is None:
            r = conn.execute("SELECT id FROM plan_semanal ORDER BY id DESC LIMIT 1").fetchone()
            if not r:
                raise ValueError("Aún no hay ningún plan generado. Genéralo primero en la pestaña Planificación.")
            plan_id = r["id"]
        conn.execute("UPDATE plan_ejecucion SET activo = 0 WHERE activo = 1")   # solo un plan en curso
        cur = conn.execute(
            "INSERT INTO plan_ejecucion (plan_id, fecha_inicio, creado_en) VALUES (?, ?, ?)",
            (plan_id, fecha_inicio.isoformat(), datetime.now().isoformat(timespec="seconds")),
        )
        return cur.lastrowid


def terminar_plan(db_path: Path = db.DB_PATH) -> None:
    """Desactiva el plan en curso (el historial de comidas hechas se conserva)."""
    with db.get_connection(db_path) as conn:
        conn.execute("UPDATE plan_ejecucion SET activo = 0 WHERE activo = 1")


def calendario(hoy: date | None = None, db_path: Path = db.DB_PATH) -> dict | None:
    """
    Devuelve el plan en curso con fechas reales y estado de cada comida:
    'hecha', 'hoy', 'atrasada' (fecha pasada sin marcar) o 'pendiente' (futura).
    """
    hoy = hoy or date.today()
    ej = ejecucion_activa(db_path)
    if not ej:
        return None
    datos = _plan(ej["plan_id"], db_path)
    inicio = date.fromisoformat(ej["fecha_inicio"])
    with db.get_connection(db_path) as conn:
        hechas = {(r["dia_idx"], r["tipo"]): r for r in conn.execute(
            "SELECT * FROM plan_comidas_hechas WHERE ejecucion_id = ?", (ej["id"],)).fetchall()}
    dias, total, listas = [], 0, 0
    for idx, d in enumerate(datos["plan"].get("dias", [])):
        fecha = inicio + timedelta(days=idx)
        comidas = []
        for tipo, rec in (d.get("comidas") or {}).items():
            hecha = (idx, tipo) in hechas
            if hecha:
                estado = "hecha"
            elif fecha == hoy:
                estado = "hoy"
            elif fecha < hoy:
                estado = "atrasada"
            else:
                estado = "pendiente"
            total += 1
            listas += 1 if hecha else 0
            comidas.append({"tipo": tipo, "nombre": rec.get("nombre", ""), "kcal": rec.get("kcal", 0),
                            "ingredientes": rec.get("ingredientes", []), "pasos": rec.get("pasos", ""), "estado": estado,
                            "descontado": json.loads(hechas[(idx, tipo)]["descontado_json"]) if hecha else None})
        dias.append({"idx": idx, "fecha": fecha, "dia_semana": DIAS_ES[fecha.weekday()], "comidas": comidas})
    return {"ejecucion": ej, "dias": dias, "total": total, "hechas": listas,
            "comprada": bool(ej["compra_json"]), "fin": inicio + timedelta(days=max(0, len(dias) - 1))}


def _stock(ing_norm: str, conn) -> tuple[float, str] | None:
    r = conn.execute("SELECT cantidad, unidad FROM despensa WHERE ingrediente = ?", (ing_norm,)).fetchone()
    return (float(r["cantidad"]), r["unidad"]) if r else None


def marcar_comida(dia_idx: int, tipo: str, db_path: Path = db.DB_PATH) -> dict:
    """
    Marca una comida como hecha y descuenta sus ingredientes de la despensa.
    Devuelve {'descontado': [...], 'sin_stock': [...], 'sin_conversion': [...]} para informar al usuario.
    Si un ingrediente no está en la despensa (o no alcanza) se descuenta lo que haya y se avisa.
    """
    ej = ejecucion_activa(db_path)
    if not ej:
        raise ValueError("No hay un plan en curso. Inicia uno primero.")
    plan = _plan(ej["plan_id"], db_path)["plan"]
    try:
        rec = plan["dias"][dia_idx]["comidas"][tipo]
    except (IndexError, KeyError):
        raise ValueError("Esa comida no existe en el plan.")
    with db.get_connection(db_path) as conn:
        if conn.execute("SELECT 1 FROM plan_comidas_hechas WHERE ejecucion_id=? AND dia_idx=? AND tipo=?",
                        (ej["id"], dia_idx, tipo)).fetchone():
            raise ValueError("Esa comida ya estaba marcada como hecha.")

    descontado, sin_stock, sin_conv = [], [], []
    for ing in rec.get("ingredientes", []):
        nom = db.normalizar_ingrediente(ing["ingrediente"])
        with db.get_connection(db_path) as conn:
            st = _stock(nom, conn)
        if not st or st[0] <= 0:
            sin_stock.append(nom)
            continue
        cant_stock, u_stock = st
        necesaria, _aprox = db.convertir_cantidad_puente(nom, float(ing["cantidad"]), ing["unidad"], u_stock)
        if necesaria is None:
            sin_conv.append(nom)
            continue
        factor = 1000.0 if u_stock.strip() in ("kg", "L") else 1.0
        necesaria_en_stock = necesaria / factor
        quitar = min(cant_stock, necesaria_en_stock)
        if quitar < necesaria_en_stock - 1e-9:
            sin_stock.append(nom + " (parcial)")
        db.fijar_stock(nom, round(cant_stock - quitar, 4), u_stock, db_path=db_path)
        descontado.append({"ingrediente": nom, "cantidad": round(quitar, 4), "unidad": u_stock})

    with db.get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO plan_comidas_hechas (ejecucion_id, dia_idx, tipo, hecha_en, descontado_json) VALUES (?, ?, ?, ?, ?)",
            (ej["id"], dia_idx, tipo, datetime.now().isoformat(timespec="seconds"), json.dumps(descontado, ensure_ascii=False)),
        )
    return {"descontado": descontado, "sin_stock": sin_stock, "sin_conversion": sin_conv}


def deshacer_comida(dia_idx: int, tipo: str, db_path: Path = db.DB_PATH) -> None:
    """Devuelve a la despensa exactamente lo que se descontó y quita la marca de 'hecha'."""
    ej = ejecucion_activa(db_path)
    if not ej:
        raise ValueError("No hay un plan en curso.")
    with db.get_connection(db_path) as conn:
        r = conn.execute("SELECT descontado_json FROM plan_comidas_hechas WHERE ejecucion_id=? AND dia_idx=? AND tipo=?",
                         (ej["id"], dia_idx, tipo)).fetchone()
    if not r:
        raise ValueError("Esa comida no estaba marcada como hecha.")
    for d in json.loads(r["descontado_json"]):
        with db.get_connection(db_path) as conn:
            st = _stock(d["ingrediente"], conn)
        actual = st[0] if st else 0.0
        db.fijar_stock(d["ingrediente"], round(actual + d["cantidad"], 4), d["unidad"], db_path=db_path)
    with db.get_connection(db_path) as conn:
        conn.execute("DELETE FROM plan_comidas_hechas WHERE ejecucion_id=? AND dia_idx=? AND tipo=?", (ej["id"], dia_idx, tipo))


def comprar_lista(db_path: Path = db.DB_PATH) -> tuple[list[dict], list[str]]:
    """
    Suma a la despensa lo que la lista de compras del plan decía que faltaba. Se hace una sola vez por plan.
    Devuelve (agregados, omitidos); omitidos = ingredientes cuya unidad no se pudo convertir a la de la despensa.
    """
    ej = ejecucion_activa(db_path)
    if not ej:
        raise ValueError("No hay un plan en curso.")
    if ej["compra_json"]:
        raise ValueError("La lista de este plan ya fue dada por comprada.")
    items = _plan(ej["plan_id"], db_path)["compras"].get("items", [])
    agregados, omitidos = [], []
    for it in items:
        falt = float(it.get("faltante") or 0)
        if falt <= 0:
            continue
        nom = db.normalizar_ingrediente(it["ingrediente"])
        with db.get_connection(db_path) as conn:
            st = _stock(nom, conn)
        if st:
            cant_conv, _ = db.convertir_cantidad_puente(nom, falt, it["unidad"], st[1])
            if cant_conv is None:
                omitidos.append(nom)
                continue
            factor = 1000.0 if st[1].strip() in ("kg", "L") else 1.0
            nueva, unidad = st[0] + cant_conv / factor, st[1]
            sumado = cant_conv / factor
        else:
            nueva, unidad = db.normalizar_unidad(falt, it["unidad"])
            sumado = nueva
        db.fijar_stock(nom, round(nueva, 4), unidad, db_path=db_path)
        agregados.append({"ingrediente": nom, "cantidad": round(sumado, 4), "unidad": unidad})
    with db.get_connection(db_path) as conn:
        conn.execute("UPDATE plan_ejecucion SET compra_json = ? WHERE id = ?", (json.dumps(agregados, ensure_ascii=False), ej["id"]))
    return agregados, omitidos


def deshacer_compra(db_path: Path = db.DB_PATH) -> None:
    """Resta de la despensa lo que se sumó con comprar_lista (sin bajar de 0)."""
    ej = ejecucion_activa(db_path)
    if not ej or not ej["compra_json"]:
        raise ValueError("La lista de este plan no está marcada como comprada.")
    for a in json.loads(ej["compra_json"]):
        with db.get_connection(db_path) as conn:
            st = _stock(a["ingrediente"], conn)
        if st:
            db.fijar_stock(a["ingrediente"], round(max(0.0, st[0] - a["cantidad"]), 4), st[1], db_path=db_path)
    with db.get_connection(db_path) as conn:
        conn.execute("UPDATE plan_ejecucion SET compra_json = NULL WHERE id = ?", (ej["id"],))


# =============================================================================
# Interfaz (pestaña "Calendario" dentro de Planificación)
# =============================================================================
class PanelCalendario:
    def __init__(self, frame, app):
        import tkinter as tk
        from tkinter import ttk, scrolledtext
        self.tk, self.ttk = tk, ttk
        self.app = app
        self.frame = frame
        self._filas: dict[str, tuple[int, str]] = {}      # iid de la tabla -> (dia_idx, tipo)
        self._cal: dict | None = None
        self._resumen_hoy: str = ""

        # Cabecera compacta: estado en 1 línea + controles en 1 línea (sin robar altura a la tabla)
        barra = ttk.LabelFrame(frame, text="Plan en curso", padding=(8, 4))
        barra.pack(fill="x", padx=6, pady=(6, 4))

        self.lbl_estado = ttk.Label(barra, text="", font=("Sans", 10, "bold"))
        self.lbl_estado.pack(anchor="w", pady=(0, 4))

        fila = ttk.Frame(barra, style="Card.TFrame")
        fila.pack(fill="x")
        ttk.Label(fila, text="Inicio:").pack(side="left")
        self.ent_inicio = ttk.Entry(fila, width=11)
        self.ent_inicio.insert(0, date.today().isoformat())
        self.ent_inicio.pack(side="left", padx=(4, 6))
        ttk.Button(fila, text="Iniciar último plan", command=self._iniciar).pack(side="left")
        ttk.Button(fila, text="Terminar", style="Danger.TButton", command=self._terminar).pack(side="left", padx=6)
        ttk.Button(fila, text="Dar por comprada la lista", style="Success.TButton", command=self._comprar).pack(side="left", padx=(14, 4))
        ttk.Button(fila, text="Deshacer compra", command=self._deshacer_compra).pack(side="left")

        # Panel dividido horizontalmente: izquierda = tabla Comidas (todo el alto), derecha = Detalle / Hoy
        paned = ttk.PanedWindow(frame, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=6, pady=(2, 6))

        marco = ttk.LabelFrame(paned, text="Comidas (doble clic = marcar como hecha)", padding=6)
        det = ttk.LabelFrame(paned, text="Detalle / Resumen de hoy", padding=6)
        paned.add(marco, weight=3)
        paned.add(det, weight=1)

        self.tree = app._crear_tree_con_scroll(
            marco, ("fecha", "dia", "comida", "plato", "kcal", "estado"),
            [("fecha", "Fecha", 84), ("dia", "Día", 74), ("comida", "Comida", 76),
             ("plato", "Plato", 320), ("kcal", "kcal", 50), ("estado", "Estado", 88)],
        )
        self.tree.tag_configure("hoy", foreground="#fcd34d")
        self.tree.tag_configure("atrasada", foreground="#f87171")
        self.tree.tag_configure("hecha", foreground="#86efac")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._detalle())
        self.tree.bind("<Double-1>", lambda e: self._marcar())

        botones = ttk.Frame(marco, style="Card.TFrame")
        botones.pack(fill="x", pady=(6, 0))
        ttk.Button(botones, text="Marcar como hecha (descuenta despensa)", style="Success.TButton", command=self._marcar).pack(side="left")
        ttk.Button(botones, text="Deshacer", command=self._deshacer).pack(side="left", padx=6)

        self.txt = scrolledtext.ScrolledText(
            det, wrap="word", bg="#181818", fg="#e5e5e5",
            font=("Sans", 9), borderwidth=0, padx=6, pady=6, width=34
        )
        self.txt.pack(fill="both", expand=True)

        self.refrescar()

    # --- acciones
    def _avisar(self, titulo: str, msg: str, error: bool = False):
        from tkinter import messagebox
        (messagebox.showerror if error else messagebox.showinfo)(titulo, msg)

    def _iniciar(self):
        try:
            iniciar_plan(date.fromisoformat(self.ent_inicio.get().strip()))
            self.app.refrescar_todo()
        except ValueError as e:
            self._avisar("Calendario", f"No se pudo iniciar: {e}", True)

    def _terminar(self):
        from tkinter import messagebox
        if messagebox.askyesno("Terminar plan", "¿Terminar el plan en curso? (Se conserva lo ya descontado de la despensa.)"):
            terminar_plan()
            self.app.refrescar_todo()

    def _sel(self) -> tuple[int, str] | None:
        s = self.tree.selection()
        return self._filas.get(s[0]) if s else None

    def _marcar(self):
        sel = self._sel()
        if not sel:
            return
        try:
            res = marcar_comida(*sel)
        except ValueError as e:
            return self._avisar("Calendario", str(e), True)
        extra = ""
        if res["sin_stock"]:
            extra += "\nSin stock suficiente en la despensa: " + ", ".join(res["sin_stock"])
        if res["sin_conversion"]:
            extra += "\nNo se pudo convertir la unidad de: " + ", ".join(res["sin_conversion"])
        self.app.refrescar_todo()
        if extra:
            self._avisar("Comida marcada", "Se descontó lo que había en la despensa." + extra)

    def _deshacer(self):
        sel = self._sel()
        if sel:
            try:
                deshacer_comida(*sel)
                self.app.refrescar_todo()
            except ValueError as e:
                self._avisar("Calendario", str(e), True)

    def _comprar(self):
        try:
            ag, omitidos = comprar_lista()
            self.app.refrescar_todo()
            aviso = f"Se sumaron {len(ag)} ingrediente(s) a la despensa."
            if omitidos:
                aviso += "\nNo se pudo convertir la unidad de: " + ", ".join(omitidos) + " (agrégalos a mano)."
            self._avisar("Compra registrada", aviso)
        except ValueError as e:
            self._avisar("Calendario", str(e), True)

    def _deshacer_compra(self):
        try:
            deshacer_compra()
            self.app.refrescar_todo()
        except ValueError as e:
            self._avisar("Calendario", str(e), True)

    # --- vista
    def _detalle(self):
        sel = self._sel()
        self.txt.config(state="normal")
        self.txt.delete("1.0", "end")
        if sel and self._cal:
            dia = self._cal["dias"][sel[0]]
            com = next(c for c in dia["comidas"] if c["tipo"] == sel[1])
            lin = [
                f"{dia['dia_semana'].capitalize()} {dia['fecha'].isoformat()}",
                f"[{com['tipo'].upper()}] {com['nombre']}",
                "",
                "Ingredientes:",
            ]
            lin += [f"  • {i['ingrediente']}: {i['cantidad']} {i['unidad']}" for i in com["ingredientes"]]
            pasos_raw = str(com.get("pasos") or "").strip()
            if pasos_raw:
                lin += ["", "Preparación:"]
                partes = pasos_raw.splitlines() if "\n" in pasos_raw else [p.strip() for p in pasos_raw.split(". ") if p.strip()]
                for idx_p, paso in enumerate(partes, start=1):
                    lin.append(f"  {idx_p}. {paso}")
            if com["descontado"] is not None:
                lin += ["", "Descontado de la despensa:"]
                if com["descontado"]:
                    lin += [f"  - {d['ingrediente']}: {d['cantidad']} {d['unidad']}" for d in com["descontado"]]
                else:
                    lin.append("  (nada, no había stock)")
            self.txt.insert("1.0", "\n".join(lin))
        elif self._resumen_hoy:
            self.txt.insert("1.0", self._resumen_hoy)
        self.txt.config(state="disabled")

    def refrescar(self):
        cal = calendario()
        self._cal = cal
        for i in self.tree.get_children():
            self.tree.delete(i)
        self._filas = {}
        if not cal:
            self.lbl_estado.config(text="Sin plan en curso. Genera un plan en 'Menú Semanal' e inícialo aquí.")
            self._resumen_hoy = "No hay un plan activo.\n\nAprieta 'Iniciar último plan' arriba para asignar fechas reales."
            return self._detalle()

        atrasadas = sum(1 for d in cal["dias"] for c in d["comidas"] if c["estado"] == "atrasada")
        aviso_atr = f"  |  ⚠ {atrasadas} atrasada(s)" if atrasadas else ""
        self.lbl_estado.config(
            text=(
                f"Del {cal['dias'][0]['fecha'].isoformat()} al {cal['fin'].isoformat()}  |  "
                f"Hechas: {cal['hechas']}/{cal['total']}  |  "
                f"Lista: {'comprada' if cal['comprada'] else 'sin comprar'}{aviso_atr}"
            )
        )

        etiquetas = {"hecha": "✔ Hecha", "hoy": "▶ Hoy", "atrasada": "⚠ Atrasada", "pendiente": "Pendiente"}
        hoy_lines = []
        for d in cal["dias"]:
            for c in d["comidas"]:
                iid = f"{d['idx']}:{c['tipo']}"
                self._filas[iid] = (d["idx"], c["tipo"])
                self.tree.insert("", "end", iid=iid, tags=(c["estado"],), values=(
                    d["fecha"].isoformat(), d["dia_semana"], c["tipo"], c["nombre"], c["kcal"], etiquetas[c["estado"]]))
                if c["estado"] == "hoy":
                    hoy_lines.append(f"• {c['tipo'].upper()}: {c['nombre']}")

        bloque = []
        if hoy_lines:
            bloque.append("HOY TOCA:\n" + "\n".join(hoy_lines))
        elif cal["dias"] and date.today() < cal["dias"][0]["fecha"]:
            bloque.append(f"El plan empieza el {cal['dias'][0]['fecha'].isoformat()}.")
        elif date.today() > cal["fin"]:
            bloque.append("El plan ya terminó: puedes generar uno nuevo.")
        if atrasadas:
            bloque.append(f"⚠ {atrasadas} comida(s) de días pasados sin marcar.")
        bloque.append("Selecciona una fila a la izquierda para ver sus ingredientes o haz doble clic para marcarla como hecha.")
        self._resumen_hoy = "\n\n".join(bloque)
        self._detalle()


def register(ctx):
    """Punto de entrada del mod: crea tablas, registra la pestaña y el gancho de refresco."""
    asegurar_tablas(ctx.db_path)
    paneles: dict[str, PanelCalendario] = {}

    def construir(frame, app):
        paneles["p"] = PanelCalendario(frame, app)

    def refresco(app):
        if "p" in paneles:        # tras "Recargar mods" el panel viejo puede no existir: se ignora
            paneles["p"].refrescar()

    ctx.registrar_pestana("Calendario", construir, "planificacion")
    ctx.registrar_refresco(refresco)
