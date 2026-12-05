"""
economia_ui.py — Pestañas nuevas de "2. Economía" (se montan sobre las existentes sin reemplazarlas).

Sub-pestañas que agrega:
  * Libro            : todos los movimientos (gastos + ingresos) con filtros de período, cuenta, tipo, categoría, etiqueta.
  * Ingresos y Abonos: registrar ingresos y definir abonos mensuales con vigencia (p. ej. BAES).
  * Análisis         : distribución por categoría, evolución de 6 meses y ritmo de gasto vs. días restantes.
  * Auditor          : auditoría numérica (Python) + comentario crítico opcional de Ollama.
  * Cierres          : la "foto" guardada de cada mes.
Todos los gráficos se dibujan en tk.Canvas (igual que el gráfico original): no requieren librerías extra.
"""
from __future__ import annotations

import threading
import tkinter as tk
from datetime import date
from tkinter import ttk, messagebox, scrolledtext

import db
import economia as eco

# Opciones del selector de período: (texto visible, clave interna que entiende economia.rango_periodo)
PERIODOS = [
    ("Este mes", "mes_actual"), ("Mes anterior", "mes_anterior"), ("Últimos 3 meses", "ultimos_3"),
    ("Últimos 6 meses", "ultimos_6"), ("Este año", "anio"), ("Todo", "todo"), ("Personalizado", "personalizado"),
]
CANALES = ["(sin especificar)", "supermercado", "feria", "carniceria", "panaderia", "granel"]
COLORES = ["#3b82f6", "#22c55e", "#f59e0b", "#ef4444", "#a855f7", "#14b8a6", "#ec4899", "#64748b"]
COL_INGRESO, COL_GASTO, COL_PROY, COL_LIMITE = "#22c55e", "#3b82f6", "#f59e0b", "#ef4444"


MESES_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _etq_mes(periodo: str) -> str:
    """'2026-07' -> 'jul 26' (evita que '26/07' se lea como día/mes)."""
    return f"{MESES_ES[int(periodo[5:7]) - 1]} {periodo[2:4]}"


def _corto(n: float) -> str:
    """Monto abreviado para etiquetas de gráficos: 12500 -> $12k, 1500000 -> $1.5M."""
    n = abs(n)
    if n >= 1_000_000:
        return f"${n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"${n / 1000:.0f}k"
    return f"${n:.0f}"


class BarraFiltro:
    """Barra reutilizable: selector de período (con fechas personalizadas) + selector de cuenta."""

    def __init__(self, parent, al_aplicar, con_cuenta: bool = True):
        self.frame = ttk.Frame(parent, style="Card.TFrame")
        self.al_aplicar = al_aplicar
        ttk.Label(self.frame, text="Período:").pack(side="left", padx=(0, 4))
        self.cb_periodo = ttk.Combobox(self.frame, state="readonly", width=16, values=[p[0] for p in PERIODOS])
        self.cb_periodo.set("Este mes")
        self.cb_periodo.pack(side="left", padx=(0, 8))
        self.cb_periodo.bind("<<ComboboxSelected>>", self._cambio_periodo)

        ttk.Label(self.frame, text="Desde:").pack(side="left")
        self.ent_desde = ttk.Entry(self.frame, width=11)
        self.ent_desde.pack(side="left", padx=(2, 6))
        ttk.Label(self.frame, text="Hasta:").pack(side="left")
        self.ent_hasta = ttk.Entry(self.frame, width=11)
        self.ent_hasta.pack(side="left", padx=(2, 10))

        self.cb_cuenta = None
        if con_cuenta:
            ttk.Label(self.frame, text="Cuenta:").pack(side="left", padx=(0, 4))
            self.cb_cuenta = ttk.Combobox(self.frame, state="readonly", width=24)
            self.cb_cuenta.pack(side="left", padx=(0, 8))
        self._cambio_periodo()

    def _cambio_periodo(self, _evt=None):
        """Las fechas solo se pueden escribir en modo 'Personalizado'; en los demás se muestran calculadas."""
        clave = self._clave()
        desde, hasta = eco.rango_periodo(clave)
        estado = "normal" if clave == "personalizado" else "disabled"
        for ent, val in ((self.ent_desde, desde), (self.ent_hasta, hasta)):
            ent.config(state="normal")
            if clave != "personalizado":
                ent.delete(0, "end")
                ent.insert(0, val.isoformat() if val else "")
            ent.config(state=estado)
        self.al_aplicar()

    def _clave(self) -> str:
        return next((c for t, c in PERIODOS if t == self.cb_periodo.get()), "mes_actual")

    def fijar_cuentas(self, opciones: list[str]):
        """Actualiza el desplegable de cuentas conservando la selección si sigue existiendo."""
        if self.cb_cuenta is None:
            return
        vals = ["Todas"] + opciones
        previo = self.cb_cuenta.get()
        # El texto de cada opción incluye el saldo (cambia a cada movimiento): se compara solo por id
        pid = previo.split(" - ")[0] if " - " in previo else None
        nuevo = next((o for o in opciones if pid and o.split(" - ")[0] == pid), "Todas")
        self.cb_cuenta["values"] = vals
        self.cb_cuenta.set(nuevo)

    def valores(self) -> tuple[date | None, date | None, int | None]:
        """Devuelve (desde, hasta, cuenta_id). Lanza ValueError si las fechas personalizadas son inválidas."""
        clave = self._clave()
        if clave == "personalizado":
            t_d, t_h = self.ent_desde.get().strip(), self.ent_hasta.get().strip()
            desde = eco.parsear_fecha(t_d) if t_d else None
            hasta = eco.parsear_fecha(t_h) if t_h else None
        else:
            desde, hasta = eco.rango_periodo(clave)
        cuenta_id = None
        if self.cb_cuenta is not None and self.cb_cuenta.get() not in ("", "Todas"):
            cuenta_id = int(self.cb_cuenta.get().split(" - ")[0])
        return desde, hasta, cuenta_id


class PanelEconomia:
    """Construye y mantiene las vistas de Economía v2 dentro de los contenedores reorganizados."""

    def __init__(self, app, contenedores: dict[str, ttk.Frame]):
        self.app = app
        self.cont = contenedores
        self._cargando = True
        self._color_cat: dict[str, str] = {}
        self._resumen_llm = ""
        self._aud = None

        self.f_reg_ingreso = contenedores["reg_ingreso"]
        self.f_reg_abono = contenedores["reg_abono"]
        self.f_reg_trans = contenedores["reg_trans"]
        self.f_libro = contenedores["hist_libro"]
        self.f_hist_trans = contenedores["hist_trans"]
        self.f_hist_abonos = contenedores["hist_abonos"]
        self.f_analisis = contenedores["analisis"]
        self.f_auditor = contenedores["auditor"]
        self.f_cierres = contenedores["cierres"]

        self._construir_libro()
        self._construir_ingresos_y_abonos()
        self._construir_transferencias()
        self._construir_analisis()
        self._construir_auditor()
        self._construir_cierres()
        self._cargando = False

    # ------------------------------------------------------------------ utilidades
    def _opciones_cuentas(self) -> list[str]:
        with db.get_connection() as conn:
            filas = conn.execute("SELECT id, nombre, saldo FROM cuentas ORDER BY id").fetchall()
        return [f"{c['id']} - {c['nombre']} (${c['saldo']:,})" for c in filas]

    @staticmethod
    def _id_cuenta(texto: str) -> int:
        if not texto:
            raise ValueError("Selecciona una cuenta.")
        return int(texto.split(" - ")[0])

    # ------------------------------------------------------------------ LIBRO
    def _construir_libro(self):
        f = self.f_libro
        caja = ttk.LabelFrame(f, text="Filtros", padding=8)
        caja.pack(fill="x", padx=4, pady=(6, 2))
        self.filtro_libro = BarraFiltro(caja, self.refrescar_libro)
        self.filtro_libro.frame.pack(fill="x")

        fila2 = ttk.Frame(caja, style="Card.TFrame")
        fila2.pack(fill="x", pady=(6, 0))
        ttk.Label(fila2, text="Tipo:").pack(side="left", padx=(0, 4))
        self.cb_l_tipo = ttk.Combobox(fila2, state="readonly", width=10, values=["Todos", "Gastos", "Ingresos"])
        self.cb_l_tipo.set("Todos")
        self.cb_l_tipo.pack(side="left", padx=(0, 8))
        ttk.Label(fila2, text="Categoría:").pack(side="left", padx=(0, 4))
        self.cb_l_cat = ttk.Combobox(fila2, width=16)
        self.cb_l_cat.pack(side="left", padx=(0, 8))
        ttk.Label(fila2, text="Etiqueta:").pack(side="left", padx=(0, 4))
        self.ent_l_etq = ttk.Entry(fila2, width=14)
        self.ent_l_etq.pack(side="left", padx=(0, 8))
        ttk.Label(fila2, text="Texto:").pack(side="left", padx=(0, 4))
        self.ent_l_txt = ttk.Entry(fila2, width=16)
        self.ent_l_txt.pack(side="left", padx=(0, 8))
        ttk.Button(fila2, text="Aplicar", command=self.refrescar_libro).pack(side="left", padx=(0, 4))
        ttk.Button(fila2, text="Limpiar", command=self._limpiar_filtros_libro).pack(side="left")

        barra_tot = ttk.Frame(f)
        barra_tot.pack(fill="x", padx=8, pady=(4, 0))
        self.lbl_libro_tot = ttk.Label(barra_tot, text="", font=("Sans", 10, "bold"))
        self.lbl_libro_tot.pack(side="left")
        ttk.Button(
            barra_tot, text="Eliminar selección (ajusta saldos)", style="Danger.TButton",
            command=self._borrar_libro,
        ).pack(side="right")
        self.lbl_abonos_inicio = ttk.Label(f, text="", foreground="#86efac")
        self.lbl_abonos_inicio.pack(anchor="w", padx=8)

        marco = ttk.LabelFrame(f, text="Movimientos (el más reciente arriba)", padding=6)
        marco.pack(fill="both", expand=True, padx=4, pady=(2, 6))
        self.tree_libro = self.app._crear_tree_con_scroll(
            marco,
            ("fecha", "tipo", "cuenta", "categoria", "sub", "etq", "canal", "monto", "detalle"),
            [("fecha", "Fecha", 90), ("tipo", "Tipo", 70), ("cuenta", "Cuenta", 120), ("categoria", "Categoría", 100),
             ("sub", "Subcat.", 90), ("etq", "Etiquetas", 110), ("canal", "Canal", 90), ("monto", "Monto", 100),
             ("detalle", "Detalle", 240)],
            on_delete=self._borrar_libro,
        )


    def _limpiar_filtros_libro(self):
        self.cb_l_tipo.set("Todos")
        self.cb_l_cat.set("")
        self.ent_l_etq.delete(0, "end")
        self.ent_l_txt.delete(0, "end")
        self.refrescar_libro()

    def refrescar_libro(self):
        if self._cargando:
            return
        try:
            desde, hasta, cuenta_id = self.filtro_libro.valores()
        except ValueError as e:
            self.lbl_libro_tot.config(text=f"Filtro inválido: {e}")
            return
        tipo = {"Gastos": "gasto", "Ingresos": "ingreso"}.get(self.cb_l_tipo.get())
        movs = eco.movimientos(
            desde, hasta, cuenta_id, tipo, self.cb_l_cat.get().strip() or None,
            self.ent_l_etq.get().strip() or None, self.ent_l_txt.get().strip() or None,
        )
        for i in self.tree_libro.get_children():
            self.tree_libro.delete(i)
        ing = gas = 0
        for m in movs:
            es_ing = m["tipo"] == "ingreso"
            ing += m["monto"] if es_ing else 0
            gas += 0 if es_ing else m["monto"]
            self.tree_libro.insert(
                "", "end", iid=f"{m['tipo']}:{m['id']}",       # el iid guarda tipo e id para poder borrar
                values=(m["fecha"], "Ingreso" if es_ing else "Gasto", m["cuenta"], m["categoria"],
                        m["subcategoria"], m["etiquetas"].replace(",", ", "), m["canal"],
                        ("+" if es_ing else "-") + f"${m['monto']:,}", m["descripcion"]),
            )
        self.lbl_libro_tot.config(
            text=f"{len(movs)} movimiento(s)   |   Ingresos: {eco.fmt_clp(ing)}   |   Gastos: {eco.fmt_clp(gas)}   |   Balance: {eco.fmt_clp(ing - gas)}"
        )

    def _borrar_libro(self):
        sel = self.tree_libro.selection()
        if not sel:
            return
        if not messagebox.askyesno("Eliminar", f"¿Eliminar {len(sel)} movimiento(s)? Los saldos de las cuentas se ajustarán."):
            return
        gastos = [int(i.split(":")[1]) for i in sel if i.startswith("gasto:")]
        ingresos = [int(i.split(":")[1]) for i in sel if i.startswith("ingreso:")]
        if gastos:
            db.eliminar_gastos(gastos)
        if ingresos:
            eco.eliminar_ingresos(ingresos)
        self.app.refrescar_todo()

    # ------------------------------------------------------------------ INGRESOS Y ABONOS
    def _construir_ingresos_y_abonos(self):
        # 1. Formulario compacto de Ingreso manual (en pestaña "+ Ingreso" de Movimientos)
        fi = self.f_reg_ingreso
        ttk.Label(fi, text="Cuenta:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.cb_i_cuenta = ttk.Combobox(fi, state="readonly", width=24)
        self.cb_i_cuenta.grid(row=0, column=1, sticky="ew", padx=4, pady=3)

        ttk.Label(fi, text="Monto:").grid(row=0, column=2, sticky="w", padx=(10, 4), pady=3)
        self.cb_i_monto = ttk.Entry(fi, width=14)
        self.cb_i_monto.grid(row=0, column=3, sticky="ew", padx=4, pady=3)

        ttk.Label(fi, text="Categoría:").grid(row=0, column=4, sticky="w", padx=(10, 4), pady=3)
        self.cb_i_cat = ttk.Combobox(fi, width=14, values=eco.CATEGORIAS_INGRESO_BASE)
        self.cb_i_cat.set("sueldo")
        self.cb_i_cat.grid(row=0, column=5, sticky="ew", padx=4, pady=3)

        ttk.Label(fi, text="Fecha:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.ent_i_fecha = ttk.Entry(fi, width=14)
        self.ent_i_fecha.insert(0, date.today().isoformat())
        self.ent_i_fecha.grid(row=1, column=1, sticky="w", padx=4, pady=3)

        ttk.Label(fi, text="Detalle:").grid(row=1, column=2, sticky="w", padx=(10, 4), pady=3)
        self.ent_i_desc = ttk.Entry(fi, width=28)
        self.ent_i_desc.grid(row=1, column=3, sticky="ew", padx=4, pady=3)

        ttk.Button(
            fi, text="Guardar Ingreso (+ saldo)", style="Success.TButton", command=self._guardar_ingreso
        ).grid(row=1, column=4, columnspan=2, sticky="ew", padx=(10, 4), pady=3)
        fi.columnconfigure(1, weight=1)
        fi.columnconfigure(3, weight=1)

        # 2. Formulario compacto de Abono recurrente (en pestaña "+ Abono mensual" de Movimientos)
        fa = self.f_reg_abono
        ttk.Label(fa, text="Cuenta:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.cb_a_cuenta = ttk.Combobox(fa, state="readonly", width=22)
        self.cb_a_cuenta.grid(row=0, column=1, sticky="ew", padx=4, pady=3)

        ttk.Label(fa, text="Monto:").grid(row=0, column=2, sticky="w", padx=(10, 4), pady=3)
        self.ent_a_monto = ttk.Entry(fa, width=12)
        self.ent_a_monto.grid(row=0, column=3, sticky="ew", padx=4, pady=3)

        ttk.Label(fa, text="Día mes:").grid(row=0, column=4, sticky="w", padx=(10, 4), pady=3)
        self.ent_a_dia = ttk.Entry(fa, width=6)
        self.ent_a_dia.insert(0, "1")
        self.ent_a_dia.grid(row=0, column=5, sticky="w", padx=4, pady=3)

        ttk.Label(fa, text="Desde:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.ent_a_desde = ttk.Entry(fa, width=12)
        self.ent_a_desde.insert(0, date.today().isoformat())
        self.ent_a_desde.grid(row=1, column=1, sticky="w", padx=4, pady=3)

        ttk.Label(fa, text="Hasta (opc.):").grid(row=1, column=2, sticky="w", padx=(10, 4), pady=3)
        self.ent_a_hasta = ttk.Entry(fa, width=12)
        self.ent_a_hasta.grid(row=1, column=3, sticky="w", padx=4, pady=3)

        ttk.Label(fa, text="Detalle:").grid(row=1, column=4, sticky="w", padx=(10, 4), pady=3)
        self.ent_a_desc = ttk.Entry(fa, width=18)
        self.ent_a_desc.grid(row=1, column=5, sticky="ew", padx=4, pady=3)

        self.var_incl_mes = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            fa, text="Aún no sumé el abono de este mes (aplicarlo también)", variable=self.var_incl_mes
        ).grid(row=2, column=0, columnspan=4, sticky="w", padx=4, pady=(2, 0))

        ttk.Button(fa, text="Crear Abono Mensual", style="Success.TButton", command=self._crear_abono).grid(
            row=2, column=4, columnspan=2, sticky="ew", padx=(10, 4), pady=(2, 0)
        )
        fa.columnconfigure(1, weight=1)
        fa.columnconfigure(5, weight=1)

        # 3. Tabla de Abonos definidos (en panel inferior "Abonos Definidos")
        ft = ttk.LabelFrame(self.f_hist_abonos, text="Abonos mensuales definidos (ej.: BAES)", padding=8)
        ft.pack(fill="both", expand=True, padx=4, pady=6)
        self.tree_abonos = self.app._crear_tree_con_scroll(
            ft, ("id", "cuenta", "monto", "dia", "desde", "hasta", "estado"),
            [("id", "ID", 40), ("cuenta", "Cuenta", 160), ("monto", "Monto", 100), ("dia", "Día", 50),
             ("desde", "Desde", 100), ("hasta", "Hasta", 100), ("estado", "Estado", 100)],
            on_delete=self._borrar_abono,
        )
        barra = ttk.Frame(ft, style="Card.TFrame")
        barra.pack(fill="x", pady=(6, 0))
        ttk.Button(barra, text="Aplicar pendientes ahora", command=self._aplicar_ahora).pack(side="left")
        ttk.Button(barra, text="Pausar / Reanudar", command=self._pausar_abono).pack(side="left", padx=6)
        ttk.Button(barra, text="Eliminar", style="Danger.TButton", command=self._borrar_abono).pack(side="right")

    def _guardar_ingreso(self):
        try:
            eco.registrar_ingreso(
                self._id_cuenta(self.cb_i_cuenta.get()), int(self.cb_i_monto.get().replace(".", "").replace("$", "")),
                self.cb_i_cat.get(), self.ent_i_desc.get(), self.ent_i_fecha.get(),
            )
            self.cb_i_monto.delete(0, "end")
            self.ent_i_desc.delete(0, "end")
            self.app.refrescar_todo()
        except ValueError as e:
            messagebox.showerror("Ingreso", str(e))

    def _crear_abono(self):
        try:
            eco.crear_abono(
                self._id_cuenta(self.cb_a_cuenta.get()), int(self.ent_a_monto.get().replace(".", "").replace("$", "")),
                int(self.ent_a_dia.get()), self.ent_a_desde.get(), self.ent_a_hasta.get() or None,
                self.ent_a_desc.get(), incluir_mes_actual=self.var_incl_mes.get(),
            )
            aplicados = eco.aplicar_abonos_pendientes()
            self.ent_a_monto.delete(0, "end")
            self.app.refrescar_todo()
            if aplicados:
                messagebox.showinfo("Abonos", "Se aplicó: " + "; ".join(f"{a['cuenta']} {eco.fmt_clp(a['monto'])} ({a['fecha']})" for a in aplicados))
        except ValueError as e:
            messagebox.showerror("Abono", str(e))

    def _id_abono_sel(self) -> int | None:
        sel = self.tree_abonos.selection()
        return int(self.tree_abonos.item(sel[0])["values"][0]) if sel else None

    def _pausar_abono(self):
        ab_id = self._id_abono_sel()
        if ab_id is None:
            return
        ab = next(a for a in eco.listar_abonos() if a["id"] == ab_id)
        eco.activar_abono(ab_id, not ab["activo"])
        self.refrescar_abonos()

    def _borrar_abono(self):
        ab_id = self._id_abono_sel()
        if ab_id is None:
            return
        if messagebox.askyesno("Eliminar abono", "Se elimina la regla. Los ingresos ya registrados se conservan. ¿Continuar?"):
            eco.eliminar_abono(ab_id)
            self.refrescar_abonos()

    def _aplicar_ahora(self):
        aplicados = eco.aplicar_abonos_pendientes()
        self.app.refrescar_todo()
        messagebox.showinfo("Abonos", "Se aplicó: " + "; ".join(f"{a['cuenta']} {eco.fmt_clp(a['monto'])} ({a['fecha']})" for a in aplicados)
                            if aplicados else "No había abonos pendientes.")

    def refrescar_abonos(self):
        hoy = date.today()
        for i in self.tree_abonos.get_children():
            self.tree_abonos.delete(i)
        for a in eco.listar_abonos():
            desde = eco.parsear_fecha(a["fecha_desde"])
            hasta = eco.parsear_fecha(a["fecha_hasta"]) if a["fecha_hasta"] else None
            if not a["activo"]:
                estado = "Pausado"
            elif hasta and hoy > hasta:
                estado = "Terminado"
            elif hoy < desde:
                estado = "Futuro"
            else:
                estado = "Vigente"
            self.tree_abonos.insert("", "end", values=(a["id"], a["cuenta"], f"${a['monto']:,}", a["dia_mes"],
                                                       a["fecha_desde"], a["fecha_hasta"] or "—", estado))

    # ------------------------------------------------------------------ TRANSFERENCIAS
    def _construir_transferencias(self):
        # 1. Formulario compacto en pestaña "⇄ Transferencia" de Movimientos
        ft = self.f_reg_trans
        ttk.Label(ft, text="Cuenta origen:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.cb_t_origen = ttk.Combobox(ft, state="readonly", width=24)
        self.cb_t_origen.grid(row=0, column=1, sticky="ew", padx=4, pady=3)

        ttk.Label(ft, text="Cuenta destino:").grid(row=0, column=2, sticky="w", padx=(10, 4), pady=3)
        self.cb_t_destino = ttk.Combobox(ft, state="readonly", width=24)
        self.cb_t_destino.grid(row=0, column=3, sticky="ew", padx=4, pady=3)

        ttk.Label(ft, text="Monto:").grid(row=0, column=4, sticky="w", padx=(10, 4), pady=3)
        self.ent_t_monto = ttk.Entry(ft, width=14)
        self.ent_t_monto.grid(row=0, column=5, padx=4, pady=3)

        ttk.Label(ft, text="Fecha:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.ent_t_fecha = ttk.Entry(ft, width=14)
        self.ent_t_fecha.grid(row=1, column=1, sticky="w", padx=4, pady=3)

        ttk.Label(ft, text="Detalle:").grid(row=1, column=2, sticky="w", padx=(10, 4), pady=3)
        self.ent_t_desc = ttk.Entry(ft, width=30)
        self.ent_t_desc.grid(row=1, column=3, sticky="ew", padx=4, pady=3)

        ttk.Button(
            ft, text="Registrar Transferencia", style="Success.TButton", command=self._guardar_transferencia
        ).grid(row=1, column=4, columnspan=2, sticky="ew", padx=(10, 4), pady=3)
        ft.columnconfigure(1, weight=1)
        ft.columnconfigure(3, weight=1)

        # 2. Tabla de historial en panel inferior "Historial Transferencias"
        fh = ttk.LabelFrame(self.f_hist_trans, text="Historial de Transferencias (no cuentan como gasto ni ingreso)", padding=8)
        fh.pack(fill="both", expand=True, padx=4, pady=6)

        self.tree_trans = self.app._crear_tree_con_scroll(
            fh,
            ("id", "fecha", "origen", "destino", "monto", "descripcion"),
            [
                ("id", "ID", 50), ("fecha", "Fecha", 100), ("origen", "Origen (-)", 180),
                ("destino", "Destino (+)", 180), ("monto", "Monto", 110), ("descripcion", "Detalle", 320),
            ],
            on_delete=self._borrar_transferencia,
        )
        ttk.Button(
            fh, text="Eliminar selección (revierte saldos)", style="Danger.TButton", command=self._borrar_transferencia
        ).pack(anchor="e", pady=(6, 0))

    def _guardar_transferencia(self):
        try:
            orig_id = self._id_cuenta(self.cb_t_origen.get())
            dest_id = self._id_cuenta(self.cb_t_destino.get())
            monto = int(self.ent_t_monto.get().replace(".", "").replace("$", ""))
            eco.registrar_transferencia(
                orig_id, dest_id, monto, self.ent_t_desc.get(), fecha=self.ent_t_fecha.get()
            )
            self.ent_t_monto.delete(0, "end")
            self.ent_t_desc.delete(0, "end")
            self.ent_t_fecha.delete(0, "end")
            self.app.refrescar_todo()
        except ValueError as e:
            messagebox.showerror("Transferencia", str(e))

    def _borrar_transferencia(self):
        sel = self.tree_trans.selection()
        if not sel:
            return
        ids = [int(self.tree_trans.item(item_id)["values"][0]) for item_id in sel]
        if not messagebox.askyesno(
            "Eliminar transferencias",
            f"¿Eliminar {len(ids)} transferencia(s) y revertir los saldos entre las cuentas?",
        ):
            return
        eco.eliminar_transferencias(ids)
        self.app.refrescar_todo()

    def refrescar_transferencias(self):
        for i in self.tree_trans.get_children():
            self.tree_trans.delete(i)
        for t in eco.listar_transferencias():
            self.tree_trans.insert(
                "", "end",
                values=(t["id"], t["fecha"], t["cuenta_origen"], t["cuenta_destino"], f"${t['monto']:,}", t["descripcion"]),
            )

    # ------------------------------------------------------------------ ANÁLISIS (gráficos)
    def _construir_analisis(self):
        f = self.f_analisis
        caja = ttk.LabelFrame(f, text="Filtros (afectan a los dos primeros gráficos y al ritmo)", padding=8)
        caja.pack(fill="x", padx=4, pady=(6, 2))
        self.filtro_an = BarraFiltro(caja, self.refrescar_analisis)
        self.filtro_an.frame.pack(fill="x")

        malla = ttk.Frame(f)
        malla.pack(fill="both", expand=True, padx=4, pady=4)
        malla.columnconfigure(0, weight=1)
        malla.columnconfigure(1, weight=1)
        malla.rowconfigure(0, weight=1)
        malla.rowconfigure(1, weight=1)

        def lienzo(fila, col, titulo, span=1):
            marco = ttk.LabelFrame(malla, text=titulo, padding=4)
            marco.grid(row=fila, column=col, columnspan=span, sticky="nsew", padx=3, pady=3)
            c = tk.Canvas(marco, bg="#181818", highlightthickness=0, height=150)
            c.pack(fill="both", expand=True)
            c.bind("<Configure>", lambda e: self.refrescar_analisis())
            return c

        self.c_dist = lienzo(0, 0, "Distribución del gasto por categoría")
        self.c_evo = lienzo(0, 1, "Evolución mensual (últimos 6 meses)")
        self.c_ritmo = lienzo(1, 0, "Ritmo de gasto variable vs. días restantes del mes", span=2)
        self.lbl_ritmo = ttk.Label(f, text="", foreground="#fcd34d", wraplength=1050, justify="left")
        self.lbl_ritmo.pack(anchor="w", padx=8, pady=(0, 6))

    def refrescar_analisis(self):
        if self._cargando:
            return
        try:
            desde, hasta, cuenta_id = self.filtro_an.valores()
        except ValueError:
            return
        self._dibujar_distribucion(eco.gasto_por_categoria(desde, hasta, cuenta_id))
        self._dibujar_evolucion(eco.evolucion_mensual(6, None, cuenta_id))
        self._dibujar_ritmo(eco.ritmo_mes(None, cuenta_id), cuenta_id)

    @staticmethod
    def _lienzo_vacio(c: tk.Canvas, msg: str):
        c.create_text(max(200, c.winfo_width()) // 2, max(120, c.winfo_height()) // 2, text=msg, fill="#888888", font=("Sans", 10))

    def _dibujar_distribucion(self, filas: list[dict]):
        """Barras horizontales: una por categoría, con monto y porcentaje del total."""
        c = self.c_dist
        c.delete("all")
        if not filas:
            return self._lienzo_vacio(c, "Sin gastos en el período.")
        if len(filas) > 8:      # las categorías menores se agrupan para que el gráfico siga legible
            resto = filas[7:]
            filas = filas[:7] + [{"categoria": "otras", "monto": sum(x["monto"] for x in resto), "pct": sum(x["pct"] for x in resto)}]
        w, h = max(300, c.winfo_width()), max(140, c.winfo_height())
        alto = min(30, (h - 10) / len(filas))
        ancho_max = w - 250
        mayor = max(x["monto"] for x in filas)
        for i, x in enumerate(filas):
            y = 6 + i * alto
            c.create_text(8, y + alto / 2, text=x["categoria"][:14], anchor="w", fill="#e5e5e5", font=("Sans", 9))
            largo = max(2, ancho_max * x["monto"] / mayor)
            color = self._color_cat.setdefault(x["categoria"], COLORES[len(self._color_cat) % len(COLORES)])
            c.create_rectangle(110, y + 3, 110 + largo, y + alto - 3, fill=color, outline="")
            c.create_text(116 + largo, y + alto / 2, text=f"{eco.fmt_clp(x['monto'])}  ({x['pct']:.0f}%)", anchor="w", fill="#cbd5e1", font=("Sans", 9))

    def _dibujar_evolucion(self, serie: list[dict]):
        """Barras agrupadas ingresos/gastos por mes, de los últimos 6 meses."""
        c = self.c_evo
        c.delete("all")
        if not any(s["ingresos"] or s["gastos"] for s in serie):
            return self._lienzo_vacio(c, "Aún no hay movimientos en los últimos 6 meses.")
        w, h = max(300, c.winfo_width()), max(140, c.winfo_height())
        pl, pr, pt, pb = 40, 10, 22, 26
        pw, ph = w - pl - pr, h - pt - pb
        tope = max(max(s["ingresos"], s["gastos"]) for s in serie) or 1
        c.create_line(pl, pt, pl, pt + ph, fill="#444444")
        c.create_line(pl, pt + ph, pl + pw, pt + ph, fill="#444444")
        c.create_rectangle(pl, 4, pl + 10, 14, fill=COL_INGRESO, outline="")
        c.create_text(pl + 14, 9, text="Ingresos", anchor="w", fill="#cbd5e1", font=("Sans", 8))
        c.create_rectangle(pl + 70, 4, pl + 80, 14, fill=COL_GASTO, outline="")
        c.create_text(pl + 84, 9, text="Gastos", anchor="w", fill="#cbd5e1", font=("Sans", 8))
        grupo = pw / len(serie)
        bw = max(6, min(26, (grupo - 8) / 2))
        for i, s in enumerate(serie):
            cx = pl + i * grupo + grupo / 2
            for j, (val, col) in enumerate(((s["ingresos"], COL_INGRESO), (s["gastos"], COL_GASTO))):
                x0 = cx - bw + j * bw
                alto = ph * val / tope
                c.create_rectangle(x0, pt + ph - alto, x0 + bw - 1, pt + ph, fill=col, outline="")
                if val:
                    c.create_text(x0 + bw / 2, pt + ph - alto - 7, text=_corto(val), fill="#cbd5e1", font=("Sans", 7))
            c.create_text(cx, pt + ph + 12, text=_etq_mes(s["periodo"]), fill="#e5e5e5", font=("Sans", 8))

    def _dibujar_ritmo(self, r: dict, cuenta_id: int | None):
        """Línea del gasto variable acumulado + proyección a fin de mes + límite que permite tu saldo."""
        c = self.c_ritmo
        c.delete("all")
        if r["gasto_variable"] <= 0:       # sin datos el gráfico sería una línea plana con ejes sin sentido
            self._lienzo_vacio(c, "Aún no hay gasto variable este mes: el ritmo se dibuja con el primer gasto.")
            self.lbl_ritmo.config(text="")
            return
        w, h = max(400, c.winfo_width()), max(140, c.winfo_height())
        pl, pr, pt, pb = 60, 20, 24, 26
        pw, ph = w - pl - pr, h - pt - pb
        limite = r["gasto_variable"] + max(0, r["disponible_tras_fijos"])      # cuánto podrías gastar en total este mes
        tope = max(r["proyeccion_variable_mes"], limite, 1) * 1.08
        x = lambda dia: pl + pw * (dia - 1) / max(1, r["dias_mes"] - 1)
        y = lambda v: pt + ph - ph * v / tope
        c.create_line(pl, pt, pl, pt + ph, fill="#444444")
        c.create_line(pl, pt + ph, pl + pw, pt + ph, fill="#444444")
        for paso in (0.25, 0.5, 0.75, 1.0):
            yy = pt + ph - ph * paso
            c.create_line(pl, yy, pl + pw, yy, fill="#262626", dash=(2, 4))
            c.create_text(pl - 6, yy, text=_corto(tope * paso), anchor="e", fill="#888888", font=("Sans", 8))
        for dia in range(1, r["dias_mes"] + 1, 5):
            c.create_text(x(dia), pt + ph + 12, text=str(dia), fill="#888888", font=("Sans", 8))
        # límite
        c.create_line(pl, y(limite), pl + pw, y(limite), fill=COL_LIMITE, dash=(6, 3))
        c.create_text(pl + 6, y(limite) - 8, text=f"Límite con tu saldo: {eco.fmt_clp(limite)}", anchor="w", fill=COL_LIMITE, font=("Sans", 8))
        # acumulado real
        pts = []
        for i, v in enumerate(r["acumulado"], start=1):
            pts += [x(i), y(v)]
        if len(pts) >= 4:
            c.create_line(*pts, fill=COL_GASTO, width=2)
        elif len(pts) == 2:
            c.create_oval(pts[0] - 3, pts[1] - 3, pts[0] + 3, pts[1] + 3, fill=COL_GASTO, outline="")
        # proyección
        if r["acumulado"]:
            c.create_line(x(r["dia_actual"]), y(r["acumulado"][-1]), x(r["dias_mes"]), y(r["proyeccion_variable_mes"]),
                          fill=COL_PROY, dash=(4, 3), width=2)
            c.create_text(x(r["dias_mes"]), y(r["proyeccion_variable_mes"]) - 8, text=f"Proyección: {eco.fmt_clp(r['proyeccion_variable_mes'])}",
                          anchor="e", fill=COL_PROY, font=("Sans", 8))
        c.create_text(pl + 4, 10, text="Gasto variable acumulado (sin pagos fijos)", anchor="w", fill="#cbd5e1", font=("Sans", 9, "bold"))
        # texto resumen
        if r["dias_alcanza"] is None:
            txt = "Aún no hay gasto variable este mes: no se puede calcular el ritmo."
        else:
            vs = "ALCANZA hasta fin de mes" if r["dias_alcanza"] >= r["dias_restantes"] else "NO ALCANZA hasta fin de mes"
            txt = (f"Ritmo: {eco.fmt_clp(r['ritmo_diario'])}/día  |  Disponible tras pagos fijos: {eco.fmt_clp(r['disponible_tras_fijos'])}  |  "
                   f"Al ritmo actual dura {r['dias_alcanza']:.0f} día(s) y quedan {r['dias_restantes']}: {vs}.")
        self.lbl_ritmo.config(text=txt)

    # ------------------------------------------------------------------ AUDITOR
    def _construir_auditor(self):
        f = self.f_auditor
        barra = ttk.LabelFrame(f, text="Auditoría del mes en curso (los números los calcula Python, no el modelo)", padding=8)
        barra.pack(fill="x", padx=4, pady=(6, 2))
        ttk.Button(barra, text="Recalcular auditoría", command=self.refrescar_auditor).pack(side="left")
        self.btn_ollama = ttk.Button(barra, text="Pedir comentario crítico a Ollama", style="Success.TButton", command=self._pedir_comentario)
        self.btn_ollama.pack(side="left", padx=8)
        ttk.Label(barra, text="Umbral gasto hormiga ($):").pack(side="left", padx=(12, 4))
        self.ent_umbral = ttk.Entry(barra, width=8)
        self.ent_umbral.pack(side="left")
        ttk.Button(barra, text="Guardar", command=self._guardar_umbral).pack(side="left", padx=4)
        self.lbl_aud_estado = ttk.Label(barra, text="", foreground="#fcd34d")
        self.lbl_aud_estado.pack(side="left", padx=10)

        panel = ttk.Frame(f)
        panel.pack(fill="both", expand=True, padx=4, pady=4)
        panel.columnconfigure(0, weight=1)
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(0, weight=1)
        izq = ttk.LabelFrame(panel, text="Resumen calculado (es lo único que ve el modelo)", padding=4)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        self.txt_aud = scrolledtext.ScrolledText(izq, wrap="word", bg="#181818", fg="#e5e5e5", insertbackground="#ffffff", height=18)
        self.txt_aud.pack(fill="both", expand=True)
        der = ttk.LabelFrame(panel, text="Comentario de Ollama (sus cifras se contrastan con el resumen; no se comprueba a qué se refieren)", padding=4)
        der.grid(row=0, column=1, sticky="nsew", padx=(3, 0))
        self.txt_llm = scrolledtext.ScrolledText(der, wrap="word", bg="#181818", fg="#e5e5e5", insertbackground="#ffffff", height=18)
        self.txt_llm.pack(fill="both", expand=True)

    def _guardar_umbral(self):
        try:
            eco.fijar_umbral_hormiga(int(self.ent_umbral.get().replace(".", "")))
            self.refrescar_auditor()
        except ValueError as e:
            messagebox.showerror("Umbral", str(e))

    def refrescar_auditor(self):
        if self._cargando:
            return
        self.ent_umbral.delete(0, "end")
        self.ent_umbral.insert(0, str(eco.obtener_umbral_hormiga()))
        self._aud = eco.auditar()
        self._resumen_llm = eco.resumen_para_llm(self._aud)
        self.txt_aud.config(state="normal")
        self.txt_aud.delete("1.0", "end")
        self.txt_aud.insert("1.0", self._resumen_llm)
        if self._aud["alertas"] and not self._aud["sin_datos"]:
            self.txt_aud.insert("end", "\n\nALERTAS (reglas fijas):\n" + "\n".join(f"• {a}" for a in self._aud["alertas"]))
        self.txt_aud.config(state="disabled")

    def _pedir_comentario(self):
        if self._aud is None or self._aud["sin_datos"]:
            messagebox.showinfo("Auditor", "No hay movimientos este mes para comentar.")
            return
        modelo = self.app.var_modelo.get().strip()
        resumen = self._resumen_llm
        self.btn_ollama.config(state="disabled")
        self.lbl_aud_estado.config(text=f"Consultando a {modelo}... (puede tardar)")

        def trabajo():
            try:
                res = eco.comentar_con_ollama(resumen, modelo)
                self.app.after(0, lambda: self._mostrar_comentario(res, None))
            except Exception as e:
                msg = str(e)
                self.app.after(0, lambda: self._mostrar_comentario(None, msg))

        threading.Thread(target=trabajo, daemon=True).start()

    def _mostrar_comentario(self, res: dict | None, error: str | None):
        self.btn_ollama.config(state="normal")
        self.lbl_aud_estado.config(text="")
        self.txt_llm.config(state="normal")
        self.txt_llm.delete("1.0", "end")
        if error:
            self.txt_llm.insert("1.0", f"No se pudo obtener el comentario:\n{error}")
        else:
            partes = [res["diagnostico"], "", "Recorte de mayor impacto:", res["recorte"]]
            if res["alertas"]:
                partes += ["", "Alertas:"] + [f"• {a}" for a in res["alertas"]]
            if res["cifras_no_verificadas"]:
                partes += ["", "⚠ El modelo escribió cifras que NO están en el resumen calculado (o con otro signo): "
                           + ", ".join(res["cifras_no_verificadas"]) + ". Tómalas con cautela."]
            if res.get("cifras_dudosas"):
                partes += ["", "ℹ Cifras que existen en el resumen pero junto a otras palabras (pueden referirse a otra cosa): "
                           + ", ".join(res["cifras_dudosas"]) + "."]
            partes += ["", "Nota: que una cifra exista en el resumen no garantiza que el modelo la atribuya a lo correcto."]
            self.txt_llm.insert("1.0", "\n".join(partes))
        self.txt_llm.config(state="disabled")

    # ------------------------------------------------------------------ CIERRES
    def _construir_cierres(self):
        f = self.f_cierres
        barra = ttk.Frame(f)
        barra.pack(fill="x", padx=4, pady=(6, 2))
        ttk.Button(barra, text="Cerrar meses pendientes", command=self._cerrar_pendientes).pack(side="left")
        ttk.Button(barra, text="Recalcular el mes seleccionado", command=self._recalcular_cierre).pack(side="left", padx=6)
        ttk.Label(barra, text="(El mes en curso se cierra solo cuando termina.)", foreground="#9ca3af").pack(side="left", padx=8)

        marco = ttk.LabelFrame(f, text="Meses cerrados", padding=6)
        marco.pack(fill="both", expand=True, padx=4, pady=2)
        self.tree_cierres = self.app._crear_tree_con_scroll(
            marco, ("periodo", "ingresos", "gastos", "balance", "n", "var", "hormiga"),
            [("periodo", "Mes", 80), ("ingresos", "Ingresos", 110), ("gastos", "Gastos", 110), ("balance", "Balance", 110),
             ("n", "Mov.", 50), ("var", "Gasto vs. mes ant.", 130), ("hormiga", "Hormiga", 100)],
        )
        self.tree_cierres.bind("<<TreeviewSelect>>", lambda e: self._detalle_cierre())
        det = ttk.LabelFrame(f, text="Detalle del mes seleccionado", padding=4)
        det.pack(fill="both", expand=True, padx=4, pady=(2, 6))
        self.txt_cierre = scrolledtext.ScrolledText(det, wrap="word", bg="#181818", fg="#e5e5e5", height=9)
        self.txt_cierre.pack(fill="both", expand=True)
        self._cierres_cache: dict[str, dict] = {}

    def _cerrar_pendientes(self):
        cerrados = eco.cerrar_meses_pendientes()
        self.refrescar_cierres()
        messagebox.showinfo("Cierres", "Meses cerrados: " + ", ".join(cerrados) if cerrados else "No había meses pendientes de cerrar.")

    def _recalcular_cierre(self):
        sel = self.tree_cierres.selection()
        if not sel:
            return
        eco.guardar_cierre(self.tree_cierres.item(sel[0])["values"][0])
        self.refrescar_cierres()

    def refrescar_cierres(self):
        previo = self.tree_cierres.selection()
        for i in self.tree_cierres.get_children():
            self.tree_cierres.delete(i)
        self._cierres_cache = {}
        for z in eco.listar_cierres():
            self._cierres_cache[z["periodo"]] = z
            var = f"{z['var_gastos_pct']:+.0f}%" if z.get("var_gastos_pct") is not None else "—"
            self.tree_cierres.insert("", "end", iid=z["periodo"], values=(
                z["periodo"], eco.fmt_clp(z["ingresos"]), eco.fmt_clp(z["gastos"]), eco.fmt_clp(z["balance"]),
                z["n_movimientos"], var, eco.fmt_clp(z.get("hormiga_total", 0))))
        if previo and self.tree_cierres.exists(previo[0]):
            self.tree_cierres.selection_set(previo[0])

    def _detalle_cierre(self):
        sel = self.tree_cierres.selection()
        z = self._cierres_cache.get(sel[0]) if sel else None
        self.txt_cierre.config(state="normal")
        self.txt_cierre.delete("1.0", "end")
        if z:
            lin = [f"Cierre {z['periodo']}  (guardado {z['creado_en']})", "", "Gasto por categoría:"]
            lin += [f"  {c['nombre']}: {eco.fmt_clp(c['monto'])}" for c in z["por_categoria"]] or ["  (sin gastos)"]
            if z["por_subcategoria"]:
                lin += ["", "Por subcategoría:"] + [f"  {c['nombre']}: {eco.fmt_clp(c['monto'])}" for c in z["por_subcategoria"]]
            if z["ingresos_por_categoria"]:
                lin += ["", "Ingresos:"] + [f"  {c['nombre']}: {eco.fmt_clp(c['monto'])}" for c in z["ingresos_por_categoria"]]
            lin += ["", "Por cuenta (saldo inicial → final):"]
            lin += [f"  {c['cuenta']}: {eco.fmt_clp(c['saldo_inicial'])} → {eco.fmt_clp(c['saldo_final'])}  (+{eco.fmt_clp(c['ingresos'])} / -{eco.fmt_clp(c['gastos'])})"
                    for c in z["por_cuenta"]]
            self.txt_cierre.insert("1.0", "\n".join(lin))
        self.txt_cierre.config(state="disabled")

    # ------------------------------------------------------------------ REFRESCO GLOBAL
    def refrescar(self):
        """Lo llama OrganizadorApp.refrescar_todo(): actualiza desplegables, tablas y gráficos."""
        self._cargando = True
        try:
            opciones = self._opciones_cuentas()
            for cb in (self.cb_i_cuenta, self.cb_a_cuenta, self.cb_t_origen, self.cb_t_destino):
                cb["values"] = opciones
                if opciones and cb.get() not in opciones:
                    # el saldo cambia el texto de la opción; se conserva la cuenta por su id
                    previo = cb.get().split(" - ")[0] if cb.get() else ""
                    cb.set(next((o for o in opciones if o.split(" - ")[0] == previo), opciones[0]))
            for barra in (self.filtro_libro, self.filtro_an):
                barra.fijar_cuentas(opciones)
            self.cb_l_cat["values"] = [""] + eco.categorias_conocidas()
        finally:
            self._cargando = False
        self.refrescar_libro()
        self.refrescar_abonos()
        self.refrescar_transferencias()
        self.refrescar_analisis()
        self.refrescar_auditor()
        self.refrescar_cierres()
