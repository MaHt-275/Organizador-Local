import json
import os
import re
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext, filedialog

import db
import dieta_logica
import economia
import economia_ui
import mods_loader
import qr_render
import sync_server

DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")


class OrganizadorApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Organizador Local Modular")
        self.geometry("1150x740")
        self.configure(bg="#121212")

        db.init_db()
        # Economía v2: migración idempotente + abonos que ya llegaron + cierre de meses terminados
        self._abonos_aplicados_inicio: list[dict] = []
        try:
            economia.asegurar_esquema()
            self._abonos_aplicados_inicio = economia.aplicar_abonos_pendientes()
            economia.cerrar_meses_pendientes()
        except Exception as e:
            print(f"Aviso: no se pudo inicializar Economía v2: {e}")
        self.mod_ctx = mods_loader.cargar_mods()
        self._configurar_estilo()

        self.notebook = ttk.Notebook(self, style="Main.TNotebook")
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)

        self.tab_plan = ttk.Frame(self.notebook)
        self.tab_eco = ttk.Frame(self.notebook)
        self.tab_desp = ttk.Frame(self.notebook)
        self.tab_mods = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_plan, text="  1. Planificación  ")
        self.notebook.add(self.tab_eco, text="  2. Economía  ")
        self.notebook.add(self.tab_desp, text="  3. Despensa y Dieta  ")
        self.notebook.add(self.tab_mods, text="  4. Mods  ")

        self._construir_tab_planificacion()
        self._construir_tab_economia()
        self._construir_tab_despensa()
        self._construir_tab_mods()

        mapa_secciones = {
            "planificacion": self.sub_plan,
            "economia": self.sub_eco,
            "despensa": self.sub_desp,
            "principal": self.notebook,
        }
        for item in self.mod_ctx.pestanas_extra:
            titulo_mod, builder_fn = item[0], item[1]
            seccion = item[2] if len(item) > 2 else "principal"
            try:
                nb_destino = mapa_secciones.get(seccion, self.notebook)
                frame_mod = ttk.Frame(nb_destino)
                nb_destino.add(frame_mod, text=f"  {titulo_mod}  ")
                builder_fn(frame_mod, self)
            except Exception as e:
                print(f"Error cargando pestaña de mod '{titulo_mod}': {e}")

        self._cargar_campos_config()
        self.refrescar_todo()

    def _configurar_estilo(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        bg = "#121212"
        card = "#1c1c1c"
        fg = "#e5e5e5"
        accent = "#2563eb"

        style.configure(".", background=bg, foreground=fg, font=("Sans", 10))
        style.configure("TFrame", background=bg)
        style.configure("Card.TFrame", background=card)
        style.configure("TLabelframe", background=card, foreground=fg, bordercolor="#333333")
        style.configure("TLabelframe.Label", background=card, foreground="#93c5fd", font=("Sans", 10, "bold"))
        style.configure("TLabel", background=card, foreground=fg)
        style.configure("Bg.TLabel", background=bg, foreground=fg)
        style.configure("TButton", background=accent, foreground="#ffffff", padding=(10, 5), borderwidth=0)
        style.map("TButton", background=[("active", "#1d4ed8"), ("disabled", "#374151")])
        style.configure("Success.TButton", background="#15803d", foreground="#ffffff", padding=(8, 5))
        style.map("Success.TButton", background=[("active", "#166534")])
        style.configure("Danger.TButton", background="#991b1b", foreground="#ffffff", padding=(8, 5))
        style.map("Danger.TButton", background=[("active", "#7f1d1d")])
        style.configure("TCheckbutton", background=card, foreground=fg)
        style.configure(
            "IA.Horizontal.TProgressbar",
            troughcolor="#262626",
            background="#2563eb",
            bordercolor="#334155",
            lightcolor="#3b82f6",
            darkcolor="#1d4ed8",
            thickness=14,
        )

        style.configure("Main.TNotebook", background=bg, borderwidth=0)
        style.configure("Main.TNotebook.Tab", background="#1e1e1e", foreground="#bbbbbb", padding=(16, 8), font=("Sans", 10, "bold"))
        style.map("Main.TNotebook.Tab", background=[("selected", accent)], foreground=[("selected", "#ffffff")])

        style.configure("Sub.TNotebook", background=bg, borderwidth=0)
        style.configure("Sub.TNotebook.Tab", background="#1a1a1a", foreground="#9ca3af", padding=(12, 6), font=("Sans", 9, "bold"))
        style.map("Sub.TNotebook.Tab", background=[("selected", "#334155")], foreground=[("selected", "#ffffff")])

        style.configure("Treeview", background="#181818", fieldbackground="#181818", foreground=fg, rowheight=26, borderwidth=0)
        style.configure("Treeview.Heading", background="#262626", foreground="#ffffff", font=("Sans", 9, "bold"))
        style.map("Treeview", background=[("selected", "#1e3a8a")])

        style.configure("TEntry", fieldbackground="#262626", foreground="#ffffff", insertcolor="#ffffff")
        style.configure("TCombobox", fieldbackground="#262626", foreground="#ffffff", background="#262626", arrowcolor="#ffffff")
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", "#262626"), ("disabled", "#1a1a1a")],
            foreground=[("readonly", "#ffffff"), ("disabled", "#777777")],
            selectbackground=[("readonly", "#262626")],
            selectforeground=[("readonly", "#ffffff")],
        )
        self.option_add("*TCombobox*Listbox*Background", "#262626")
        self.option_add("*TCombobox*Listbox*Foreground", "#ffffff")
        self.option_add("*TCombobox*Listbox*selectBackground", "#2563eb")
        self.option_add("*TCombobox*Listbox*selectForeground", "#ffffff")

    def _habilitar_multiseleccion(self, tree: ttk.Treeview, on_delete=None):
        """Habilita Shift+Click, Ctrl+Click, Shift+Flechas, Ctrl+A, Esc y tecla Supr en un Treeview."""
        tree.configure(selectmode="extended")

        def _seleccionar_todo(_event=None):
            hijos = tree.get_children()
            if hijos:
                tree.selection_set(hijos)
                tree.focus(hijos[-1])
            return "break"

        def _limpiar_seleccion(_event=None):
            sel = tree.selection()
            if sel:
                tree.selection_remove(sel)
            return "break"

        def _enfocar_click(_event=None):
            tree.focus_set()

        tree.bind("<Button-1>", _enfocar_click, add="+")
        tree.bind("<Control-a>", _seleccionar_todo)
        tree.bind("<Control-A>", _seleccionar_todo)
        tree.bind("<Escape>", _limpiar_seleccion)
        if on_delete is not None:
            tree.bind("<Delete>", lambda _e: (on_delete(), "break")[1])

    def _crear_tree_con_scroll(self, parent, columns, headings_widths, on_delete=None):
        cont = ttk.Frame(parent, style="Card.TFrame")
        cont.pack(fill="both", expand=True)
        tree = ttk.Treeview(cont, columns=columns, show="headings", selectmode="extended")
        scroll_y = ttk.Scrollbar(cont, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll_y.set)
        for col, txt, w in headings_widths:
            tree.heading(col, text=txt)
            tree.column(col, width=w, anchor="w")
        tree.pack(side="left", fill="both", expand=True)
        scroll_y.pack(side="right", fill="y")
        self._habilitar_multiseleccion(tree, on_delete=on_delete)
        return tree

    # =========================================================================
    # PESTAÑA 1: PLANIFICACIÓN (Generación | Menú Semanal | Compras | Calendario)
    # =========================================================================
    def _construir_tab_planificacion(self):
        sub_plan = ttk.Notebook(self.tab_plan, style="Sub.TNotebook")
        self.sub_plan = sub_plan
        sub_plan.pack(fill="both", expand=True, padx=8, pady=8)

        sp_gen = ttk.Frame(sub_plan)
        sp_menu = ttk.Frame(sub_plan)
        sp_compras = ttk.Frame(sub_plan)
        sub_plan.add(sp_gen, text="  Generación y Resumen  ")
        sub_plan.add(sp_menu, text="  Menú Semanal  ")
        sub_plan.add(sp_compras, text="  Lista de Compras  ")

        # --- Sub 1.1: Generación y Resumen (pantalla completa, sin aplastar el plan) ---
        resumen_grid = ttk.Frame(sp_gen)
        resumen_grid.pack(fill="x", padx=4, pady=(6, 4))
        resumen_grid.columnconfigure(0, weight=1)
        resumen_grid.columnconfigure(1, weight=1)

        f_ppto = ttk.LabelFrame(resumen_grid, text="Presupuesto y Cupos Semanales", padding=10)
        f_ppto.grid(row=0, column=0, sticky="nsew", padx=(0, 4))

        self.lbl_presupuesto = ttk.Label(f_ppto, text="", font=("Sans", 11, "bold"))
        self.lbl_presupuesto.pack(anchor="w")

        self.lbl_detalle_presupuesto = ttk.Label(f_ppto, text="", foreground="#cccccc", wraplength=510, justify="left")
        self.lbl_detalle_presupuesto.pack(anchor="w", pady=(4, 2))

        self.lbl_cupos_canal = ttk.Label(f_ppto, text="", foreground="#93c5fd", wraplength=510, justify="left")
        self.lbl_cupos_canal.pack(anchor="w", pady=(2, 0))

        f_perf_res = ttk.LabelFrame(resumen_grid, text="Perfil Nutricional y Contexto", padding=10)
        f_perf_res.grid(row=0, column=1, sticky="nsew", padx=(4, 0))

        self.lbl_estructura_dieta = ttk.Label(f_perf_res, text="", foreground="#86efac", wraplength=510, justify="left")
        self.lbl_estructura_dieta.pack(anchor="w", pady=(0, 4))

        self.lbl_objetivo_fisico = ttk.Label(f_perf_res, text="", foreground="#fcd34d", wraplength=510, justify="left")
        self.lbl_objetivo_fisico.pack(anchor="w", pady=(0, 4))

        self.lbl_ultimo_plan_info = ttk.Label(f_perf_res, text="", foreground="#cbd5e1", wraplength=510, justify="left")
        self.lbl_ultimo_plan_info.pack(anchor="w")

        f_ctrl = ttk.LabelFrame(sp_gen, text="Control de Generación y Sincronización", padding=10)
        f_ctrl.pack(fill="x", padx=4, pady=4)

        ctrl = ttk.Frame(f_ctrl, style="Card.TFrame")
        ctrl.pack(fill="x")

        ttk.Label(ctrl, text="Modelo Ollama:").pack(side="left", padx=(0, 6))
        self.var_modelo = tk.StringVar(value=DEFAULT_MODEL)
        ttk.Combobox(
            ctrl,
            textvariable=self.var_modelo,
            values=["qwen2.5:7b", "qwen2.5:3b", "qwen2.5:14b"],
            width=16,
        ).pack(side="left", padx=(0, 12))

        self.btn_generar = ttk.Button(ctrl, text="Generar Semana desde Recetario", command=self._iniciar_generacion)
        self.btn_generar.pack(side="left")

        self.btn_abortar = ttk.Button(
            ctrl, text="Abortar IA", style="Danger.TButton", command=self._abortar_generacion, state="disabled"
        )
        self.btn_abortar.pack(side="left", padx=(6, 0))

        self.btn_sync_movil = ttk.Button(
            ctrl, text="Sincronizar con celular", style="Success.TButton", command=self._abrir_sync_movil
        )
        self.btn_sync_movil.pack(side="right")

        f_prog = ttk.LabelFrame(sp_gen, text="Progreso de Generación y Diagnóstico del Plan", padding=10)
        f_prog.pack(fill="both", expand=True, padx=4, pady=(4, 6))

        row_status = ttk.Frame(f_prog, style="Card.TFrame")
        row_status.pack(fill="x", pady=(0, 6))
        self.lbl_estado_gen = ttk.Label(row_status, text="Listo para generar un nuevo plan semanal.", foreground="#93c5fd", font=("Sans", 10, "bold"))
        self.lbl_estado_gen.pack(side="left")
        self.lbl_tiempo_ia = ttk.Label(row_status, text="", foreground="#fcd34d")
        self.lbl_tiempo_ia.pack(side="right")

        row_pb = ttk.Frame(f_prog, style="Card.TFrame")
        row_pb.pack(fill="x", pady=(0, 8))
        self.pb_ia = ttk.Progressbar(
            row_pb, style="IA.Horizontal.TProgressbar", mode="determinate", maximum=100, value=0
        )
        self.pb_ia.pack(side="left", fill="x", expand=True)
        self.lbl_pct_ia = ttk.Label(row_pb, text="0%", width=6, anchor="e", foreground="#93c5fd", font=("Sans", 10, "bold"))
        self.lbl_pct_ia.pack(side="left", padx=(8, 0))

        self.txt_log_gen = scrolledtext.ScrolledText(
            f_prog, wrap="word", bg="#181818", fg="#e5e5e5",
            font=("Monospace", 9), insertbackground="#ffffff", borderwidth=0, padx=10, pady=8
        )
        self.txt_log_gen.pack(fill="both", expand=True)
        self.txt_log_gen.config(state="disabled")

        self._cancel_ia_event = threading.Event()
        self._generando_ia = False
        self._inicio_gen_ts: float | None = None
        self._ultimo_log_fase: str = ""
        self._ultimo_log_pct: int = -1

        # --- Sub 1.2: Menú Semanal (100% de altura dedicada al plan) ---
        self._menu_items_cache: dict[str, tuple[dict, str, dict]] = {}

        self.lbl_resumen_plan = ttk.Label(
            sp_menu, text="", foreground="#93c5fd", wraplength=1080, justify="left"
        )
        self.lbl_resumen_plan.pack(anchor="w", padx=8, pady=(6, 2))

        paned_menu = ttk.PanedWindow(sp_menu, orient="horizontal")
        paned_menu.pack(fill="both", expand=True, padx=4, pady=(2, 6))

        frame_menu_izq = ttk.LabelFrame(paned_menu, text="Plan de la Semana (clic en un plato para ver receta)", padding=6)
        frame_menu_der = ttk.LabelFrame(paned_menu, text="Detalle de Receta y Paso a Paso", padding=6)
        paned_menu.add(frame_menu_izq, weight=3)
        paned_menu.add(frame_menu_der, weight=2)

        self.tree_menu = self._crear_tree_con_scroll(
            frame_menu_izq,
            ("dia", "comida", "plato", "kcal", "prot"),
            [
                ("dia", "Día", 90),
                ("comida", "Comida", 85),
                ("plato", "Plato", 310),
                ("kcal", "Kcal", 60),
                ("prot", "Prot(g)", 60),
            ],
        )
        self.tree_menu.bind("<<TreeviewSelect>>", lambda _e: self._mostrar_detalle_menu())

        self.txt_menu_detalle = scrolledtext.ScrolledText(
            frame_menu_der, wrap="word", bg="#181818", fg="#e5e5e5",
            font=("Sans", 10), insertbackground="#ffffff", borderwidth=0, padx=10, pady=10
        )
        self.txt_menu_detalle.pack(fill="both", expand=True)
        self.txt_menu_detalle.config(state="disabled")

        # --- Sub 1.3: Lista de Compras (100% de altura) ---
        frame_compras = ttk.LabelFrame(sp_compras, text="Faltantes a Comprar (ya descontada tu despensa)", padding=8)
        frame_compras.pack(fill="both", expand=True, padx=4, pady=6)

        self.lbl_costo_compras = ttk.Label(frame_compras, text="Costo estimado conocido: $0", font=("Sans", 10, "bold"))
        self.lbl_costo_compras.pack(anchor="w", pady=(0, 8))

        self.tree_compras = self._crear_tree_con_scroll(
            frame_compras,
            ("ingrediente", "faltante", "compra_caja", "canal", "costo_caja", "costo_super", "costo_prop", "fuente"),
            [
                ("ingrediente", "Ingrediente", 190),
                ("faltante", "Faltante neto", 105),
                ("compra_caja", "Envase / Compra caja", 170),
                ("canal", "Canal (más barato)", 110),
                ("costo_caja", "Desembolso caja", 110),
                ("costo_super", "Si todo en super", 115),
                ("costo_prop", "Costo consumido", 110),
                ("fuente", "Origen precio", 190),
            ],
        )

    def _escribir_log_gen(self, linea: str, limpiar: bool = False):
        self.txt_log_gen.config(state="normal")
        if limpiar:
            self.txt_log_gen.delete("1.0", "end")
        ts = datetime.now().strftime("%H:%M:%S")
        self.txt_log_gen.insert("end", f"[{ts}] {linea}\n")
        self.txt_log_gen.see("end")
        self.txt_log_gen.config(state="disabled")

    def _tick_tiempo_ia(self):
        if not self._generando_ia or self._inicio_gen_ts is None:
            return
        trans = int(time.monotonic() - self._inicio_gen_ts)
        mins, segs = divmod(trans, 60)
        self.lbl_tiempo_ia.config(text=f"Tiempo: {mins:02d}:{segs:02d}")
        self.after(1000, self._tick_tiempo_ia)

    def _iniciar_generacion(self):
        modelo = self.var_modelo.get().strip() or DEFAULT_MODEL
        self._cancel_ia_event.clear()
        self._generando_ia = True
        self._inicio_gen_ts = time.monotonic()
        self._ultimo_log_fase = ""
        self._ultimo_log_pct = -1

        self.btn_generar.config(state="disabled")
        self.btn_abortar.config(state="normal")
        self.pb_ia.stop()
        self.pb_ia.config(mode="indeterminate")
        self.pb_ia.start(12)
        self.lbl_pct_ia.config(text="...")
        self.lbl_estado_gen.config(text=f"Iniciando generación con {modelo}...")
        self.lbl_tiempo_ia.config(text="Tiempo: 00:00")
        self._escribir_log_gen(f"=== Nueva generación iniciada (modelo: {modelo}) ===", limpiar=True)
        self._tick_tiempo_ia()
        threading.Thread(target=self._hilo_ollama, args=(modelo,), daemon=True).start()

    def _abortar_generacion(self):
        if not self._cancel_ia_event.is_set():
            self._cancel_ia_event.set()
            self.btn_abortar.config(state="disabled")
            self.lbl_estado_gen.config(text="Abortando generación de IA (cerrando conexión con Ollama)...")
            self._escribir_log_gen("Solicitud de aborto enviada; cerrando conexión con Ollama...")

    def _actualizar_progreso_ia(self, pct: int, msg: str):
        p = max(0, min(100, int(pct)))
        if p <= 22:
            if str(self.pb_ia.cget("mode")) != "indeterminate":
                self.pb_ia.config(mode="indeterminate")
                self.pb_ia.start(12)
            self.lbl_pct_ia.config(text="...")
        else:
            if str(self.pb_ia.cget("mode")) != "determinate":
                self.pb_ia.stop()
                self.pb_ia.config(mode="determinate")
            self.pb_ia["value"] = p
            self.lbl_pct_ia.config(text=f"{p}%")
        self.lbl_estado_gen.config(text=msg)

        # Evitar saturar el log con cada token: registrar al cambiar de fase o cada 10%
        fase = msg.split("(")[0].strip()
        if fase != self._ultimo_log_fase or (p - self._ultimo_log_pct) >= 10:
            self._ultimo_log_fase = fase
            self._ultimo_log_pct = p
            self._escribir_log_gen(f"[{p:3d}%] {msg}")

    def _hilo_ollama(self, modelo: str):
        def _on_prog(pct: int, msg: str):
            self.after(0, lambda p=pct, m=msg: self._actualizar_progreso_ia(p, m))

        try:
            dieta_logica.generar_plan_con_ia(
                modelo,
                self.mod_ctx.reglas_ia,
                cancel_event=self._cancel_ia_event,
                on_progress=_on_prog,
            )
            self.after(0, lambda: self._fin_generacion(None, abortado=False))
        except dieta_logica.CanceladoError:
            self.after(0, lambda: self._fin_generacion(None, abortado=True))
        except Exception as e:
            msg = str(e)
            self.after(0, lambda: self._fin_generacion(msg, abortado=False))

    def _fin_generacion(self, error: str | None, abortado: bool = False):
        trans = int(time.monotonic() - self._inicio_gen_ts) if self._inicio_gen_ts else 0
        mins, segs = divmod(trans, 60)
        self._generando_ia = False
        self._inicio_gen_ts = None

        self.btn_generar.config(state="normal")
        self.btn_abortar.config(state="disabled")
        self.pb_ia.stop()
        self.pb_ia.config(mode="determinate")
        if abortado:
            self.pb_ia["value"] = 0
            self.lbl_pct_ia.config(text="0%")
            self.lbl_estado_gen.config(text="Generación abortada por el usuario.")
            self._escribir_log_gen(f"Generación abortada tras {mins:02d}:{segs:02d}.")
        elif error:
            self.pb_ia["value"] = 0
            self.lbl_pct_ia.config(text="0%")
            self.lbl_estado_gen.config(text="Error al generar plan.")
            self._escribir_log_gen(f"ERROR tras {mins:02d}:{segs:02d}: {error}")
            messagebox.showerror("Error al generar plan", error)
        else:
            self.pb_ia["value"] = 100
            self.lbl_pct_ia.config(text="100%")
            self.lbl_estado_gen.config(text=f"Plan semanal generado en {mins:02d}:{segs:02d}.")
            self._escribir_log_gen(f"[100%] Plan completado y guardado en {mins:02d}:{segs:02d}.")
            self.refrescar_todo()

    def _abrir_sync_movil(self):
        SyncDialog(self, on_sync_done=self.refrescar_todo)

    @staticmethod
    def _parsear_pasos(raw: str) -> list[str]:
        limpio = str(raw or "").strip()
        if not limpio:
            return []
        partes = limpio.splitlines() if "\n" in limpio else re.split(r"(?<=[.;])\s+", limpio)
        pasos = []
        for p in partes:
            s = re.sub(r"^(\d+[\.\)\-]\s*|[-•*]\s*)", "", p.strip()).strip()
            if s:
                pasos.append(s)
        return pasos

    def _mostrar_detalle_menu(self):
        sel = self.tree_menu.selection()
        self.txt_menu_detalle.config(state="normal")
        self.txt_menu_detalle.delete("1.0", "end")
        if not sel or sel[0] not in self._menu_items_cache:
            self.txt_menu_detalle.insert("1.0", "Selecciona una comida a la izquierda para ver ingredientes y paso a paso.")
            self.txt_menu_detalle.config(state="disabled")
            return

        dia_obj, tipo_c, rec = self._menu_items_cache[sel[0]]
        fac = dia_obj.get("factor_porcion", 1.0)
        fac_txt = f"  [Porción x{fac}]" if fac != 1.0 else ""
        tag = "  [Baja energía <15m]" if rec.get("energia") == "baja" else ""

        lineas = [
            f"{dia_obj.get('dia', '').upper()} — {tipo_c.upper()}{tag}{fac_txt}",
            rec.get("nombre", ""),
            f"{rec.get('kcal', 0)} kcal  |  P:{rec.get('proteina_g', 0)}g  C:{rec.get('carbo_g', 0)}g  G:{rec.get('grasa_g', 0)}g",
            "",
            "INGREDIENTES:",
        ]
        for i in rec.get("ingredientes", []):
            lineas.append(f"  • {i['ingrediente']}: {i['cantidad']} {i['unidad']}")

        lineas.append("")
        lineas.append("PREPARACIÓN PASO A PASO:")
        pasos = self._parsear_pasos(rec.get("pasos", ""))
        if pasos:
            for idx, paso in enumerate(pasos, start=1):
                lineas.append(f"  {idx}. {paso}")
        else:
            lineas.append("  (Sin pasos detallados aún)")

        self.txt_menu_detalle.insert("1.0", "\n".join(lineas))
        self.txt_menu_detalle.config(state="disabled")

    # =========================================================================
    # PESTAÑA 2: ECONOMÍA (Movimientos | Cuentas y Pagos Fijos | Gráfico)
    # =========================================================================
    def _construir_tab_economia(self):
        sub_eco = ttk.Notebook(self.tab_eco, style="Sub.TNotebook")
        self.sub_eco = sub_eco
        sub_eco.pack(fill="both", expand=True, padx=8, pady=8)

        se_mov = ttk.Frame(sub_eco)
        se_cuentas = ttk.Frame(sub_eco)
        se_graf = ttk.Frame(sub_eco)
        se_aud = ttk.Frame(sub_eco)

        sub_eco.add(se_mov, text="  Movimientos  ")
        sub_eco.add(se_cuentas, text="  Cuentas y Pagos Fijos  ")
        sub_eco.add(se_graf, text="  Gráficos y Análisis  ")
        sub_eco.add(se_aud, text="  Auditor y Cierres  ")

        # -----------------------------------------------------------------
        # Sub 2.1: Movimientos (Arriba: Registro rápido | Abajo: Historial)
        # -----------------------------------------------------------------
        nb_reg = ttk.Notebook(se_mov, style="Sub.TNotebook")
        nb_reg.pack(fill="x", padx=4, pady=(6, 4))

        f_reg_gasto = ttk.Frame(nb_reg, style="Card.TFrame", padding=8)
        f_reg_ingreso = ttk.Frame(nb_reg, style="Card.TFrame", padding=8)
        f_reg_abono = ttk.Frame(nb_reg, style="Card.TFrame", padding=8)
        f_reg_trans = ttk.Frame(nb_reg, style="Card.TFrame", padding=8)

        nb_reg.add(f_reg_gasto, text="  + Gasto  ")
        nb_reg.add(f_reg_ingreso, text="  + Ingreso  ")
        nb_reg.add(f_reg_abono, text="  + Abono mensual  ")
        nb_reg.add(f_reg_trans, text="  ⇄ Transferencia  ")

        # Formulario de Gasto
        ttk.Label(f_reg_gasto, text="Cuenta:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.cb_gasto_cuenta = ttk.Combobox(f_reg_gasto, state="readonly", width=24)
        self.cb_gasto_cuenta.grid(row=0, column=1, padx=4, pady=3, sticky="ew")

        ttk.Label(f_reg_gasto, text="Categoría:").grid(row=0, column=2, sticky="w", padx=(10, 4), pady=3)
        self.cb_gasto_cat = ttk.Combobox(f_reg_gasto, width=16)
        self.cb_gasto_cat.grid(row=0, column=3, padx=4, pady=3, sticky="ew")

        ttk.Label(f_reg_gasto, text="Monto:").grid(row=0, column=4, sticky="w", padx=(10, 4), pady=3)
        self.ent_gasto_monto = ttk.Entry(f_reg_gasto, width=13)
        self.ent_gasto_monto.grid(row=0, column=5, padx=4, pady=3, sticky="ew")

        ttk.Label(f_reg_gasto, text="Canal:").grid(row=0, column=6, sticky="w", padx=(10, 4), pady=3)
        self.cb_gasto_canal = ttk.Combobox(f_reg_gasto, state="readonly", width=16, values=economia_ui.CANALES)
        self.cb_gasto_canal.set(economia_ui.CANALES[0])
        self.cb_gasto_canal.grid(row=0, column=7, padx=4, pady=3, sticky="ew")

        ttk.Label(f_reg_gasto, text="Detalle:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.ent_gasto_desc = ttk.Entry(f_reg_gasto, width=32)
        self.ent_gasto_desc.grid(row=1, column=1, columnspan=3, sticky="ew", padx=4, pady=3)

        ttk.Label(f_reg_gasto, text="Fecha:").grid(row=1, column=4, sticky="w", padx=(10, 4), pady=3)
        self.ent_gasto_fecha = ttk.Entry(f_reg_gasto, width=13)
        self.ent_gasto_fecha.grid(row=1, column=5, sticky="ew", padx=4, pady=3)

        ttk.Button(f_reg_gasto, text="Guardar Gasto", style="Success.TButton", command=self._guardar_gasto).grid(
            row=1, column=6, columnspan=2, sticky="ew", padx=(10, 4), pady=3
        )

        ttk.Label(f_reg_gasto, text="Subcat.:").grid(row=2, column=0, sticky="w", padx=4, pady=3)
        self.cb_gasto_sub = ttk.Combobox(f_reg_gasto, width=18)
        self.cb_gasto_sub.grid(row=2, column=1, padx=4, pady=3, sticky="ew")

        ttk.Label(f_reg_gasto, text="Etiquetas:").grid(row=2, column=2, sticky="w", padx=(10, 4), pady=3)
        self.ent_gasto_tags = ttk.Entry(f_reg_gasto, width=22)
        self.ent_gasto_tags.grid(row=2, column=3, columnspan=3, padx=4, pady=3, sticky="ew")

        ttk.Label(f_reg_gasto, text="(Fecha vacía = hoy)", foreground="#9ca3af").grid(
            row=2, column=6, columnspan=2, sticky="w", padx=(10, 4), pady=3
        )
        f_reg_gasto.columnconfigure(1, weight=1)
        f_reg_gasto.columnconfigure(3, weight=1)

        # Panel inferior de Movimientos: Libro | Transferencias | Abonos definidos
        nb_hist = ttk.Notebook(se_mov, style="Sub.TNotebook")
        nb_hist.pack(fill="both", expand=True, padx=4, pady=(2, 6))

        f_hist_libro = ttk.Frame(nb_hist)
        f_hist_trans = ttk.Frame(nb_hist)
        f_hist_abonos = ttk.Frame(nb_hist)
        nb_hist.add(f_hist_libro, text="  Libro (Gastos e Ingresos)  ")
        nb_hist.add(f_hist_trans, text="  Historial Transferencias  ")
        nb_hist.add(f_hist_abonos, text="  Abonos Definidos  ")

        # -----------------------------------------------------------------
        # Sub 2.2: Cuentas y Pagos Fijos
        # -----------------------------------------------------------------
        col_izq = ttk.Frame(se_cuentas)
        col_izq.pack(side="left", fill="both", expand=True, padx=(4, 6), pady=6)

        col_der = ttk.Frame(se_cuentas)
        col_der.pack(side="left", fill="both", expand=True, padx=(6, 4), pady=6)

        f_cuenta = ttk.LabelFrame(col_izq, text="Nueva Cuenta", padding=10)
        f_cuenta.pack(fill="x", pady=(0, 8))

        ttk.Label(f_cuenta, text="Nombre:").grid(row=0, column=0, sticky="w", pady=3)
        self.ent_cuenta_nom = ttk.Entry(f_cuenta, width=24)
        self.ent_cuenta_nom.grid(row=0, column=1, pady=3, padx=6, sticky="ew")

        ttk.Label(f_cuenta, text="Condición:").grid(row=1, column=0, sticky="w", pady=3)
        self._map_cond_cuentas = {
            k: v.get("etiqueta", k)
            for k, v in db.cargar_catalogo_condiciones().get("condiciones", {}).items()
        }
        self.cb_cuenta_tipo = ttk.Combobox(
            f_cuenta,
            values=list(self._map_cond_cuentas.values()) or ["Libre (sin restricciones)", "Solo comida (cualquier canal)"],
            state="readonly",
            width=26,
        )
        self.cb_cuenta_tipo.set(self.cb_cuenta_tipo["values"][0])
        self.cb_cuenta_tipo.grid(row=1, column=1, pady=3, padx=6, sticky="ew")

        ttk.Label(f_cuenta, text="Saldo Inicial:").grid(row=2, column=0, sticky="w", pady=3)
        self.ent_cuenta_saldo = ttk.Entry(f_cuenta, width=24)
        self.ent_cuenta_saldo.grid(row=2, column=1, pady=3, padx=6, sticky="ew")

        ttk.Button(f_cuenta, text="Crear Cuenta", command=self._guardar_cuenta).grid(row=3, column=0, columnspan=2, pady=(8, 0), sticky="ew")
        f_cuenta.columnconfigure(1, weight=1)

        f_tcuentas = ttk.LabelFrame(col_izq, text="Saldos Actuales", padding=8)
        f_tcuentas.pack(fill="both", expand=True)
        self.tree_cuentas = self._crear_tree_con_scroll(
            f_tcuentas,
            ("nombre", "tipo", "saldo"),
            [("nombre", "Cuenta", 180), ("tipo", "Tipo", 110), ("saldo", "Saldo", 130)],
            on_delete=self._borrar_cuenta,
        )
        ttk.Button(
            f_tcuentas, text="Eliminar cuenta", style="Danger.TButton", command=self._borrar_cuenta
        ).pack(anchor="e", pady=(8, 0))

        f_res = ttk.LabelFrame(col_der, text="Nuevo Pago Fijo Mensual (Se renueva cada mes)", padding=10)
        f_res.pack(fill="x", pady=(0, 8))

        ttk.Label(f_res, text="Concepto / Cat.:").grid(row=0, column=0, sticky="w", pady=3)
        self.ent_res_cat = ttk.Entry(f_res, width=24)
        self.ent_res_cat.grid(row=0, column=1, pady=3, padx=6, sticky="ew")

        ttk.Label(f_res, text="Monto Mensual:").grid(row=1, column=0, sticky="w", pady=3)
        self.ent_res_monto = ttk.Entry(f_res, width=24)
        self.ent_res_monto.grid(row=1, column=1, pady=3, padx=6, sticky="ew")

        ttk.Button(f_res, text="Guardar Pago Fijo", command=self._guardar_reserva).grid(row=2, column=0, columnspan=2, pady=(8, 0), sticky="ew")
        f_res.columnconfigure(1, weight=1)

        f_tres = ttk.LabelFrame(col_der, text="Estado de Pagos Fijos Este Mes", padding=8)
        f_tres.pack(fill="both", expand=True)
        self.tree_reservas = self._crear_tree_con_scroll(
            f_tres,
            ("categoria", "monto", "pagado", "pendiente", "estado"),
            [
                ("categoria", "Concepto", 130), ("monto", "Mensual", 90),
                ("pagado", "Pagado", 90), ("pendiente", "Pendiente", 90), ("estado", "Estado", 95),
            ],
            on_delete=self._borrar_reserva,
        )

        bar_pago = ttk.Frame(f_tres, style="Card.TFrame")
        bar_pago.pack(fill="x", pady=(8, 0))
        ttk.Label(bar_pago, text="Pagar con:").pack(side="left", padx=(0, 6))
        self.cb_pago_cuenta = ttk.Combobox(bar_pago, state="readonly", width=22)
        self.cb_pago_cuenta.pack(side="left", padx=(0, 8))
        ttk.Button(bar_pago, text="Marcar Pagado", style="Success.TButton", command=self._pagar_compromiso).pack(side="left")
        ttk.Button(bar_pago, text="Pagado sin descontar", command=self._marcar_pagado_sin_descontar).pack(side="left", padx=(6, 0))
        ttk.Button(bar_pago, text="Eliminar", style="Danger.TButton", command=self._borrar_reserva).pack(side="right")

        # -----------------------------------------------------------------
        # Sub 2.3: Gráficos y Análisis (Análisis completo + Comparativa)
        # -----------------------------------------------------------------
        nb_graf = ttk.Notebook(se_graf, style="Sub.TNotebook")
        nb_graf.pack(fill="both", expand=True, padx=4, pady=6)

        f_analisis = ttk.Frame(nb_graf)
        f_comp = ttk.Frame(nb_graf)
        nb_graf.add(f_analisis, text="  Distribución, Evolución y Ritmo  ")
        nb_graf.add(f_comp, text="  Comparativa Mes Anterior vs. Actual  ")

        f_graf = ttk.LabelFrame(f_comp, text="Comparativa de Gastos: Mes Anterior vs. Mes Actual", padding=10)
        f_graf.pack(fill="both", expand=True, padx=4, pady=6)
        self.canvas_graf = tk.Canvas(f_graf, bg="#181818", highlightthickness=0)
        self.canvas_graf.pack(fill="both", expand=True)
        self.canvas_graf.bind("<Configure>", lambda e: self._dibujar_grafico_comparativo())

        # -----------------------------------------------------------------
        # Sub 2.4: Auditor y Cierres
        # -----------------------------------------------------------------
        nb_aud = ttk.Notebook(se_aud, style="Sub.TNotebook")
        nb_aud.pack(fill="both", expand=True, padx=4, pady=6)

        f_auditor = ttk.Frame(nb_aud)
        f_cierres = ttk.Frame(nb_aud)
        nb_aud.add(f_auditor, text="  Auditoría del Mes  ")
        nb_aud.add(f_cierres, text="  Cierres Mensuales  ")

        # Montar Economía v2 en los contenedores reorganizados
        self.panel_eco = economia_ui.PanelEconomia(
            self,
            contenedores={
                "reg_ingreso": f_reg_ingreso,
                "reg_abono": f_reg_abono,
                "reg_trans": f_reg_trans,
                "hist_libro": f_hist_libro,
                "hist_trans": f_hist_trans,
                "hist_abonos": f_hist_abonos,
                "analisis": f_analisis,
                "auditor": f_auditor,
                "cierres": f_cierres,
            },
        )
        if self._abonos_aplicados_inicio:
            self.panel_eco.lbl_abonos_inicio.config(
                text="Abonos aplicados al abrir: " + "; ".join(
                    f"{a['cuenta']} {economia.fmt_clp(a['monto'])} ({a['fecha']})" for a in self._abonos_aplicados_inicio))

    def _dibujar_grafico_comparativo(self):
        c = self.canvas_graf
        c.delete("all")
        w = max(400, c.winfo_width())
        h = max(260, c.winfo_height())

        comp = db.obtener_comparativa_mensual()
        cats = comp["categorias"]
        act = comp["actual"]
        ant = comp["anterior"]

        c.create_rectangle(20, 14, 34, 28, fill="#64748b", outline="")
        c.create_text(42, 21, text=f"Mes Anterior ({comp['mes_anterior_label']}): ${comp['total_anterior']:,}", anchor="w", fill="#cbd5e1", font=("Sans", 10))
        c.create_rectangle(330, 14, 344, 28, fill="#3b82f6", outline="")
        c.create_text(352, 21, text=f"Mes Actual ({comp['mes_actual_label']}): ${comp['total_actual']:,}", anchor="w", fill="#93c5fd", font=("Sans", 10, "bold"))

        if not cats:
            c.create_text(w // 2, h // 2, text="Sin gastos registrados aún para comparar.", fill="#888888", font=("Sans", 11))
            return

        max_val = max(max(act), max(ant), 1)
        pad_l, pad_r, pad_t, pad_b = 70, 24, 54, 48
        plot_w = w - pad_l - pad_r
        plot_h = h - pad_t - pad_b

        c.create_line(pad_l, pad_t, pad_l, pad_t + plot_h, fill="#444444")
        c.create_line(pad_l, pad_t + plot_h, pad_l + plot_w, pad_t + plot_h, fill="#444444")

        for step in (0.25, 0.5, 0.75, 1.0):
            y = pad_t + plot_h - step * plot_h
            val = int(max_val * step)
            c.create_line(pad_l, y, pad_l + plot_w, y, fill="#262626", dash=(2, 4))
            c.create_text(pad_l - 8, y, text=f"${val:,}", anchor="e", fill="#888888", font=("Sans", 8))

        n = len(cats)
        group_w = plot_w / n
        bar_w = min(40, max(12, (group_w - 20) / 2))

        for i, cat in enumerate(cats):
            cx = pad_l + i * group_w + group_w / 2
            h_ant = (ant[i] / max_val) * plot_h
            h_act = (act[i] / max_val) * plot_h

            c.create_rectangle(cx - bar_w - 3, pad_t + plot_h - h_ant, cx - 3, pad_t + plot_h, fill="#64748b", outline="")
            c.create_rectangle(cx + 3, pad_t + plot_h - h_act, cx + bar_w + 3, pad_t + plot_h, fill="#3b82f6", outline="")

            if ant[i] > 0:
                c.create_text(cx - bar_w / 2 - 3, pad_t + plot_h - h_ant - 10, text=f"${ant[i]:,}", fill="#cbd5e1", font=("Sans", 8))
            if act[i] > 0:
                c.create_text(cx + bar_w / 2 + 3, pad_t + plot_h - h_act - 10, text=f"${act[i]:,}", fill="#93c5fd", font=("Sans", 8, "bold"))

            c.create_text(cx, pad_t + plot_h + 18, text=cat[:14], fill="#e5e5e5", font=("Sans", 9))

    # =========================================================================
    # PESTAÑA 3: DESPENSA Y DIETA (4 subsecciones limpias)
    # =========================================================================
    def _construir_tab_despensa(self):
        sub_desp = ttk.Notebook(self.tab_desp, style="Sub.TNotebook")
        self.sub_desp = sub_desp
        sub_desp.pack(fill="both", expand=True, padx=8, pady=8)

        sd_stock = ttk.Frame(sub_desp)
        sd_precios = ttk.Frame(sub_desp)
        sd_recetas = ttk.Frame(sub_desp)
        sd_dieta = ttk.Frame(sub_desp)

        sub_desp.add(sd_stock, text="  Despensa  ")
        sub_desp.add(sd_precios, text="  Precios y Zona  ")
        sub_desp.add(sd_recetas, text="  Recetario y Nutrición Web  ")
        sub_desp.add(sd_dieta, text="  Perfil, Horario y Exclusiones  ")

        # --- Sub 3.1: Despensa ---
        f_st = ttk.LabelFrame(sd_stock, text="Agregar / Actualizar Stock Real", padding=10)
        f_st.pack(fill="x", padx=4, pady=6)

        ttk.Label(f_st, text="Ingrediente:").grid(row=0, column=0, sticky="w", padx=4)
        self.ent_desp_ing = ttk.Entry(f_st, width=26)
        self.ent_desp_ing.grid(row=0, column=1, padx=4)

        ttk.Label(f_st, text="Cantidad:").grid(row=0, column=2, sticky="w", padx=(12, 4))
        self.ent_desp_cant = ttk.Entry(f_st, width=12)
        self.ent_desp_cant.grid(row=0, column=3, padx=4)

        ttk.Label(f_st, text="Unidad:").grid(row=0, column=4, sticky="w", padx=(12, 4))
        self.cb_desp_u = ttk.Combobox(f_st, values=db.UNIDADES_VALIDAS, width=12)
        self.cb_desp_u.set("kg")
        self.cb_desp_u.grid(row=0, column=5, padx=4)

        ttk.Button(f_st, text="Fijar Stock", command=self._guardar_despensa).grid(row=0, column=6, padx=(12, 4))

        f_tdesp = ttk.LabelFrame(sd_stock, text="Despensa Actual", padding=8)
        f_tdesp.pack(fill="both", expand=True, padx=4, pady=(2, 6))
        self.tree_despensa = self._crear_tree_con_scroll(
            f_tdesp,
            ("ingrediente", "cantidad", "unidad", "actualizado"),
            [
                ("ingrediente", "Ingrediente", 300), ("cantidad", "Cantidad", 140),
                ("unidad", "Unidad", 140), ("actualizado", "Última actualización", 180),
            ],
            on_delete=self._borrar_despensa,
        )
        ttk.Button(f_tdesp, text="Eliminar selección", style="Danger.TButton", command=self._borrar_despensa).pack(anchor="e", pady=(8, 0))

        # --- Sub 3.2: Precios y Zona (derivado directamente del recetario activo) ---
        f_zona = ttk.LabelFrame(sd_precios, text="Contexto Geográfico y Precios del Recetario", padding=10)
        f_zona.pack(fill="x", padx=4, pady=6)

        ttk.Label(f_zona, text="País:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.ent_pais = ttk.Entry(f_zona, width=16)
        self.ent_pais.grid(row=0, column=1, padx=4, pady=3)

        ttk.Label(f_zona, text="Ciudad:").grid(row=0, column=2, sticky="w", padx=(10, 4), pady=3)
        self.ent_ciudad = ttk.Entry(f_zona, width=18)
        self.ent_ciudad.grid(row=0, column=3, padx=4, pady=3)

        ttk.Label(f_zona, text="Época:").grid(row=0, column=4, sticky="w", padx=(10, 4), pady=3)
        self.cb_epoca = ttk.Combobox(f_zona, values=db.EPOCAS_VALIDAS, state="readonly", width=11)
        self.cb_epoca.grid(row=0, column=5, padx=4, pady=3)

        ttk.Label(f_zona, text="Moneda:").grid(row=0, column=6, sticky="w", padx=(10, 4), pady=3)
        self.ent_moneda = ttk.Entry(f_zona, width=7)
        self.ent_moneda.grid(row=0, column=7, padx=4, pady=3)

        ttk.Button(f_zona, text="Guardar Zona", command=self._guardar_zona).grid(row=0, column=8, padx=(10, 4), pady=3)

        bar_est = ttk.Frame(f_zona, style="Card.TFrame")
        bar_est.grid(row=1, column=0, columnspan=9, sticky="ew", pady=(8, 0))

        self.btn_odepa = ttk.Button(
            bar_est, text="Consultar ODEPA (recetario)", style="Success.TButton",
            command=self._consultar_mods_recetario
        )
        self.btn_odepa.pack(side="left", padx=(0, 6))

        self.btn_est_uno = ttk.Button(
            bar_est, text="Buscar ingrediente abajo", command=self._estimar_ingrediente_actual
        )
        self.btn_est_uno.pack(side="left", padx=(0, 6))

        self.btn_est_todos = ttk.Button(
            bar_est, text="Estimar faltantes con IA", command=self._estimar_faltantes_recetario
        )
        self.btn_est_todos.pack(side="left", padx=(0, 6))

        ttk.Button(
            bar_est, text="Limpiar no usados", command=self._limpiar_precios_huerfanos
        ).pack(side="left", padx=(0, 6))

        ttk.Button(
            bar_est, text="Borrar no reales", style="Danger.TButton",
            command=self._borrar_precios_estimados
        ).pack(side="left", padx=(0, 6))

        self.lbl_estado_precios = ttk.Label(f_zona, text="", foreground="#93c5fd")
        self.lbl_estado_precios.grid(row=2, column=0, columnspan=9, sticky="w", pady=(6, 0))

        f_pr = ttk.LabelFrame(sd_precios, text="Registrar Precio Real de Boleta (siempre tiene prioridad)", padding=10)
        f_pr.pack(fill="x", padx=4, pady=(2, 6))

        ttk.Label(f_pr, text="Ingrediente:").grid(row=0, column=0, sticky="w", padx=4)
        self.ent_pr_ing = ttk.Combobox(f_pr, width=24)
        self.ent_pr_ing.grid(row=0, column=1, padx=4)

        ttk.Label(f_pr, text="Precio:").grid(row=0, column=2, sticky="w", padx=(10, 4))
        self.ent_pr_precio = ttk.Entry(f_pr, width=12)
        self.ent_pr_precio.grid(row=0, column=3, padx=4)

        ttk.Label(f_pr, text="Envase:").grid(row=0, column=4, sticky="w", padx=(10, 4))
        self.ent_pr_cant = ttk.Entry(f_pr, width=10)
        self.ent_pr_cant.grid(row=0, column=5, padx=4)
        self.cb_pr_u = ttk.Combobox(f_pr, values=db.UNIDADES_VALIDAS, width=10)
        self.cb_pr_u.set("kg")
        self.cb_pr_u.grid(row=0, column=6, padx=4)

        ttk.Button(f_pr, text="Guardar Precio Real", command=self._guardar_precio).grid(row=0, column=7, padx=(10, 4))

        f_tprecios = ttk.LabelFrame(sd_precios, text="Ingredientes del Recetario y Precios (doble clic para editar o asignar precio real)", padding=8)
        f_tprecios.pack(fill="both", expand=True, padx=4, pady=(2, 6))

        bar_filt_pr = ttk.Frame(f_tprecios, style="Card.TFrame")
        bar_filt_pr.pack(fill="x", pady=(0, 6))
        ttk.Label(bar_filt_pr, text="Mostrar:").pack(side="left", padx=(0, 6))
        self._map_filtro_precios = {
            "Recetario (todos)": "recetario",
            "Solo sin precio": "sin_precio",
            "Con precio": "con_precio",
            "Todos en DB (incluye no usados)": "todos_db",
        }
        self.cb_filtro_precios = ttk.Combobox(
            bar_filt_pr, values=list(self._map_filtro_precios.keys()), state="readonly", width=30
        )
        self.cb_filtro_precios.set("Recetario (todos)")
        self.cb_filtro_precios.pack(side="left", padx=(0, 12))
        self.cb_filtro_precios.bind("<<ComboboxSelected>>", lambda _e: self._refrescar_tabla_precios())

        self.lbl_resumen_precios = ttk.Label(bar_filt_pr, text="", foreground="#fcd34d")
        self.lbl_resumen_precios.pack(side="left")

        self.tree_precios = self._crear_tree_con_scroll(
            f_tprecios,
            ("ingrediente", "uso", "precio", "envase", "fuente", "fecha"),
            [
                ("ingrediente", "Ingrediente", 230),
                ("uso", "En recetas", 90),
                ("precio", "Precio", 115),
                ("envase", "Por Envase", 130),
                ("fuente", "Origen", 215),
                ("fecha", "Fecha", 105),
            ],
            on_delete=self._borrar_precio,
        )
        self.tree_precios.bind("<Double-1>", self._cargar_precio_para_editar)
        ttk.Button(f_tprecios, text="Eliminar precio seleccionado", style="Danger.TButton", command=self._borrar_precio).pack(anchor="e", pady=(8, 0))

        # --- Sub 3.3: Recetario y Consulta Nutricional Web ---
        f_web = ttk.LabelFrame(sd_recetas, text="Consultar Valor Nutricional Web (Open Food Facts)", padding=10)
        f_web.pack(fill="x", padx=4, pady=6)

        ttk.Label(f_web, text="Producto o ingrediente:").pack(side="left", padx=(0, 8))
        self.ent_off = ttk.Entry(f_web, width=34)
        self.ent_off.pack(side="left", padx=(0, 8))
        self.btn_off = ttk.Button(f_web, text="Consultar Nutrición (Local + Web)", command=self._buscar_off)
        self.btn_off.pack(side="left")
        self.lbl_estado_off = ttk.Label(f_web, text="", foreground="#93c5fd")
        self.lbl_estado_off.pack(side="left", padx=10)

        f_rec = ttk.LabelFrame(sd_recetas, text="Base de Datos de Recetas Reales (doble clic: pasos | Ctrl/Shift+Clic, Ctrl+A, Supr)", padding=8)
        f_rec.pack(fill="both", expand=True, padx=4, pady=(2, 6))
        self.tree_recetas = self._crear_tree_con_scroll(
            f_rec,
            ("id", "tipo", "nombre", "energia", "kcal", "prot", "ingredientes"),
            [
                ("id", "ID", 40), ("tipo", "Comida", 90), ("nombre", "Receta", 280),
                ("energia", "Energía", 75), ("kcal", "Kcal", 65), ("prot", "Prot(g)", 65), ("ingredientes", "Ingredientes", 410),
            ],
            on_delete=self._eliminar_receta,
        )
        self.tree_recetas.bind("<Double-1>", self._ver_detalle_receta)
        self.tree_recetas.bind("<Return>", self._ver_detalle_receta)

        bar_rec_crud = ttk.Frame(f_rec, style="Card.TFrame")
        bar_rec_crud.pack(fill="x", pady=(8, 0))
        ttk.Button(bar_rec_crud, text="+ Nueva Receta", style="Success.TButton", command=self._abrir_nueva_receta).pack(side="left", padx=(0, 6))
        ttk.Button(bar_rec_crud, text="Ver receta", command=self._ver_detalle_receta).pack(side="left", padx=(0, 6))
        ttk.Button(bar_rec_crud, text="Editar seleccionada", command=self._abrir_editar_receta).pack(side="left", padx=(0, 6))
        ttk.Button(bar_rec_crud, text="Importar JSON", command=self._importar_recetas_json).pack(side="left", padx=(0, 6))
        ttk.Button(bar_rec_crud, text="Exportar JSON", command=self._exportar_recetas_json).pack(side="left", padx=(0, 6))
        ttk.Button(bar_rec_crud, text="Eliminar selección", style="Danger.TButton", command=self._eliminar_receta).pack(side="right")

        # --- Sub 3.4: Perfil Físico, Horario y Exclusiones ---
        col_d1 = ttk.Frame(sd_dieta)
        col_d1.pack(side="left", fill="both", expand=True, padx=(4, 6), pady=6)
        col_d2 = ttk.Frame(sd_dieta)
        col_d2.pack(side="left", fill="both", expand=True, padx=(6, 4), pady=6)

        # Izquierda arriba: Perfil Físico y Objetivo
        f_perf = ttk.LabelFrame(col_d1, text="Perfil Físico y Objetivo (Mifflin-St Jeor)", padding=10)
        f_perf.pack(fill="x", pady=(0, 8))

        ttk.Label(f_perf, text="Peso (kg):").grid(row=0, column=0, sticky="w", pady=3, padx=4)
        self.ent_peso = ttk.Entry(f_perf, width=10)
        self.ent_peso.grid(row=0, column=1, pady=3, padx=4, sticky="w")

        ttk.Label(f_perf, text="Estatura (cm):").grid(row=0, column=2, sticky="w", pady=3, padx=(10, 4))
        self.ent_estatura = ttk.Entry(f_perf, width=10)
        self.ent_estatura.grid(row=0, column=3, pady=3, padx=4, sticky="w")

        ttk.Label(f_perf, text="Edad:").grid(row=1, column=0, sticky="w", pady=3, padx=4)
        self.ent_edad = ttk.Entry(f_perf, width=10)
        self.ent_edad.grid(row=1, column=1, pady=3, padx=4, sticky="w")

        ttk.Label(f_perf, text="Sexo:").grid(row=1, column=2, sticky="w", pady=3, padx=(10, 4))
        self.cb_sexo = ttk.Combobox(f_perf, values=db.SEXOS_VALIDOS, state="readonly", width=12)
        self.cb_sexo.grid(row=1, column=3, pady=3, padx=4, sticky="w")

        ttk.Label(f_perf, text="Actividad:").grid(row=2, column=0, sticky="w", pady=3, padx=4)
        self.cb_actividad = ttk.Combobox(f_perf, values=db.ACTIVIDADES_VALIDAS, state="readonly", width=13)
        self.cb_actividad.grid(row=2, column=1, pady=3, padx=4, sticky="w")

        ttk.Label(f_perf, text="Objetivo:").grid(row=2, column=2, sticky="w", pady=3, padx=(10, 4))
        self.cb_objetivo = ttk.Combobox(f_perf, values=db.OBJETIVOS_VALIDOS, state="readonly", width=12)
        self.cb_objetivo.grid(row=2, column=3, pady=3, padx=4, sticky="w")

        ttk.Button(f_perf, text="Guardar Perfil y Recalcular Metas", command=self._guardar_perfil).grid(
            row=3, column=0, columnspan=4, sticky="ew", pady=(8, 4), padx=4
        )
        self.lbl_resumen_perfil = ttk.Label(f_perf, text="", foreground="#fcd34d", wraplength=440)
        self.lbl_resumen_perfil.grid(row=4, column=0, columnspan=4, sticky="w", padx=4, pady=(2, 0))

        # Izquierda abajo: Comidas Diarias y Ventana de Ayuno
        f_cfg = ttk.LabelFrame(col_d1, text="Comidas Diarias y Ventana de Ayuno", padding=10)
        f_cfg.pack(fill="both", expand=True)

        row_chk = ttk.Frame(f_cfg, style="Card.TFrame")
        row_chk.pack(fill="x", pady=(0, 8))
        self.vars_comidas = {}
        for c_nom in db.COMIDAS_POSIBLES:
            var = tk.BooleanVar(value=True)
            self.vars_comidas[c_nom] = var
            ttk.Checkbutton(row_chk, text=c_nom.capitalize(), variable=var).pack(side="left", padx=8)

        ttk.Label(f_cfg, text="Horario / Ventana de Ayuno:").pack(anchor="w", pady=(4, 4))
        self.ent_ayuno = ttk.Entry(f_cfg)
        self.ent_ayuno.pack(fill="x", pady=(0, 10))
        ttk.Button(f_cfg, text="Guardar Horario y Comidas", command=self._guardar_config_dieta).pack(anchor="w")

        # Derecha: Exclusiones
        f_ex = ttk.LabelFrame(col_d2, text="Exclusiones Alimentarias (Ingredientes y Grupos)", padding=12)
        f_ex.pack(fill="both", expand=True)

        ttk.Label(
            f_ex,
            text="Soporta ingredientes específicos y grupos: todo del mar, pescado, mariscos, algas, soya, lacteos, carnes, gluten.",
            foreground="#aaaaaa",
            wraplength=420,
        ).pack(anchor="w", pady=(0, 8))

        bar_ex = ttk.Frame(f_ex, style="Card.TFrame")
        bar_ex.pack(fill="x", pady=(0, 8))
        self.ent_excl = ttk.Entry(bar_ex)
        self.ent_excl.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ttk.Button(bar_ex, text="Bloquear", command=self._guardar_exclusion).pack(side="left")

        self.tree_exclusiones = self._crear_tree_con_scroll(
            f_ex,
            ("valor", "estado"),
            [
                ("valor", "Bloqueado", 160),
                ("estado", "Cobertura real", 260),
            ],
            on_delete=self._borrar_exclusion,
        )
        ttk.Button(f_ex, text="Quitar selección", style="Danger.TButton", command=self._borrar_exclusion).pack(anchor="e", pady=(8, 0))

    # =========================================================================
    # PESTAÑA 4: MODS
    # =========================================================================
    def _construir_tab_mods(self):
        frame = ttk.LabelFrame(self.tab_mods, text="Sistema Modular de Extensiones (carpeta mods/)", padding=12)
        frame.pack(fill="both", expand=True, padx=8, pady=8)

        ttk.Label(
            frame,
            text="Coloca archivos .py con register(ctx) dentro de mods/ para agregar recetas, reglas de IA, proveedores de precios o pestañas.",
        ).pack(anchor="w", pady=(0, 8))

        self.tree_mods = self._crear_tree_con_scroll(
            frame,
            ("archivo", "nombre", "estado", "descripcion"),
            [
                ("archivo", "Archivo", 180), ("nombre", "Nombre del Mod", 240),
                ("estado", "Estado", 90), ("descripcion", "Descripción", 500),
            ],
        )
        ttk.Button(frame, text="Recargar Mods", command=self._recargar_mods).pack(anchor="w", pady=(10, 0))

    def _recargar_mods(self):
        self.mod_ctx = mods_loader.cargar_mods()
        self.refrescar_todo()
        messagebox.showinfo("Mods", f"Se cargaron {len(self.mod_ctx.mods_cargados)} mod(s).")

    # =========================================================================
    # ACCIONES DE PERFIL, ZONA Y ESTIMACIÓN DE PRECIOS
    # =========================================================================
    def _guardar_perfil(self):
        try:
            req = db.guardar_perfil_fisico(
                float(self.ent_peso.get()),
                float(self.ent_estatura.get()),
                int(self.ent_edad.get()),
                self.cb_sexo.get(),
                self.cb_actividad.get(),
                self.cb_objetivo.get(),
            )
            self._cargar_campos_config()
            self.refrescar_todo()
            messagebox.showinfo(
                "Perfil actualizado",
                f"Objetivo: {req['objetivo'].upper()}\n"
                f"TMB: {req['tmb']} kcal | Mantención: {req['get_mantencion']} kcal\n"
                f"Meta diaria: {req['kcal_objetivo']} kcal | Prot: {req['proteina_objetivo_g']}g | "
                f"Carb: {req['carbo_objetivo_g']}g | Grasa: {req['grasa_objetivo_g']}g",
            )
        except Exception as e:
            messagebox.showerror("Error en perfil", str(e))

    def _guardar_zona(self):
        try:
            z = db.guardar_zona_precios(
                self.ent_pais.get(),
                self.ent_ciudad.get(),
                self.cb_epoca.get(),
                self.ent_moneda.get(),
            )
            self._cargar_campos_config()
            self.refrescar_todo()
            messagebox.showinfo(
                "Zona guardada",
                f"Ubicación: {z['ciudad'] + ', ' if z['ciudad'] else ''}{z['pais']}\n"
                f"Época activa: {z['epoca_resuelta']} | Moneda: {z['moneda']}",
            )
        except Exception as e:
            messagebox.showerror("Error en zona", str(e))

    def _consultar_mods_recetario(self):
        if not self.mod_ctx.proveedores_precios:
            messagebox.showwarning("Sin proveedor", "No hay ningún Mod de precios activo en la carpeta mods/.")
            return
        rec_map = db.obtener_ingredientes_recetario()
        if not rec_map:
            messagebox.showinfo("Recetario vacío", "No hay recetas cargadas para consultar ingredientes.")
            return
        for fn in self.mod_ctx.proveedores_precios:
            limpiar_fn = getattr(fn, "limpiar_cache", None)
            if callable(limpiar_fn):
                limpiar_fn()
        lista = [(nom, info["unidad_sugerida"]) for nom, info in rec_map.items()]
        self._lanzar_estimacion_precios(lista, respetar_real=True, usar_ia=False)

    def _estimar_ingrediente_actual(self):
        ing = self.ent_pr_ing.get().strip().lower()
        u = self.cb_pr_u.get().strip() or "kg"
        if not ing:
            messagebox.showwarning("Atención", "Escribe un ingrediente en el campo 'Ingrediente' abajo.")
            return
        self._lanzar_estimacion_precios([(ing, u)], respetar_real=False, usar_ia=True)

    def _estimar_faltantes_recetario(self):
        faltantes = db.obtener_ingredientes_sin_precio()
        if not faltantes:
            messagebox.showinfo("Precios", "Todos los ingredientes del recetario ya tienen un precio registrado.")
            return
        self._lanzar_estimacion_precios(faltantes, respetar_real=True, usar_ia=True)

    def _lanzar_estimacion_precios(self, lista_ing_u: list[tuple[str, str]], respetar_real: bool, usar_ia: bool = True):
        modelo = self.var_modelo.get().strip() or DEFAULT_MODEL
        self.btn_odepa.config(state="disabled")
        self.btn_est_uno.config(state="disabled")
        self.btn_est_todos.config(state="disabled")
        modo_txt = "ODEPA/Mods" if not usar_ia else f"ODEPA/Mods + {modelo}"
        self.lbl_estado_precios.config(text=f"Consultando {len(lista_ing_u)} ingrediente(s) vía {modo_txt}...")

        def _on_prog(msg: str):
            self.after(0, lambda m=msg: (self.lbl_estado_precios.config(text=m), self.refrescar_todo()))

        def _worker():
            try:
                res = dieta_logica.estimar_precios_por_zona(
                    lista_ing_u,
                    modelo=modelo,
                    proveedores_mods=self.mod_ctx.proveedores_precios,
                    respetar_real=respetar_real,
                    usar_ia=usar_ia,
                    tamano_lote=4,
                    on_progress=_on_prog,
                )
                self.after(0, lambda: self._fin_estimacion_precios(res, None))
            except Exception as e:
                err = str(e)
                self.after(0, lambda: self._fin_estimacion_precios(None, err))

        threading.Thread(target=_worker, daemon=True).start()

    def _fin_estimacion_precios(self, res: dict | None, error: str | None):
        self.btn_odepa.config(state="normal")
        self.btn_est_uno.config(state="normal")
        self.btn_est_todos.config(state="normal")
        if error:
            self.lbl_estado_precios.config(text="")
            messagebox.showerror("Error consultando precios", error)
        else:
            partes = [f"Guardados: {res['guardados']}", f"Reales intactos: {res['omitidos_reales']}"]
            sin_c = res.get("sin_coincidencia") or []
            if sin_c:
                muestra = ", ".join(sin_c[:6]) + ("..." if len(sin_c) > 6 else "")
                partes.append(f"No encontrados en ODEPA ({len(sin_c)}): {muestra}")
            if res.get("errores_lotes"):
                partes.append(f"Lotes IA fallidos: {res['errores_lotes']}")
            self.lbl_estado_precios.config(text=" | ".join(partes))
            self.refrescar_todo()

    # =========================================================================
    # ACCIONES GENERALES Y REFRESCO
    # =========================================================================
    def _ver_detalle_receta(self, _event=None):
        sel = self.tree_recetas.selection()
        if not sel:
            messagebox.showwarning("Atención", "Selecciona una receta de la tabla para ver.")
            return
        rec_id = int(self.tree_recetas.item(sel[0])["values"][0])
        with db.get_connection() as conn:
            r = conn.execute("SELECT * FROM recetas WHERE id = ?", (rec_id,)).fetchone()
        if not r:
            return
        datos = {
            "id": r["id"],
            "nombre": r["nombre"],
            "tipo_comida": r["tipo_comida"],
            "energia": r["energia"],
            "temporada": r["temporada"] if "temporada" in r.keys() else "",
            "kcal": r["kcal"],
            "proteina_g": r["proteina_g"],
            "carbo_g": r["carbo_g"],
            "grasa_g": r["grasa_g"],
            "ingredientes": json.loads(r["ingredientes_json"]),
            "pasos": r["pasos"],
        }
        RecetaViewerDialog(
            self,
            receta=datos,
            on_edit=lambda d=datos: RecetaDialog(
                self,
                modelo=self.var_modelo.get().strip() or DEFAULT_MODEL,
                receta=d,
                on_saved=self.refrescar_todo,
            ),
        )

    def _abrir_nueva_receta(self):
        RecetaDialog(self, modelo=self.var_modelo.get().strip() or DEFAULT_MODEL, on_saved=self.refrescar_todo)

    def _abrir_editar_receta(self):
        sel = self.tree_recetas.selection()
        if not sel:
            messagebox.showwarning("Atención", "Selecciona una receta de la tabla para editar.")
            return
        rec_id = int(self.tree_recetas.item(sel[0])["values"][0])
        with db.get_connection() as conn:
            r = conn.execute("SELECT * FROM recetas WHERE id = ?", (rec_id,)).fetchone()
        if not r:
            return
        datos = {
            "id": r["id"],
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
        RecetaDialog(self, modelo=self.var_modelo.get().strip() or DEFAULT_MODEL, receta=datos, on_saved=self.refrescar_todo)

    def _eliminar_receta(self):
        sel = self.tree_recetas.selection()
        if not sel:
            messagebox.showwarning("Atención", "Selecciona una o más recetas de la tabla para eliminar.")
            return
        ids = []
        nombres = []
        for item_id in sel:
            vals = self.tree_recetas.item(item_id)["values"]
            ids.append(int(vals[0]))
            nombres.append(str(vals[2]))

        if len(ids) == 1:
            msg = f"¿Eliminar '{nombres[0]}' del recetario?\n(No volverá a aparecer al reiniciar la app)."
        else:
            msg = (
                f"¿Eliminar las {len(ids)} recetas seleccionadas del recetario?\n"
                "(No volverán a aparecer al reiniciar la app; si luego las importas manualmente con 'Importar JSON', se reactivan)."
            )
        if not messagebox.askyesno("Eliminar recetas", msg):
            return
        db.eliminar_recetas(ids)
        self.refrescar_todo()

    def _importar_recetas_json(self):
        ruta = filedialog.askopenfilename(
            title="Importar recetas desde JSON",
            filetypes=[("Archivos JSON", "*.json"), ("Todos los archivos", "*.*")],
        )
        if not ruta:
            return
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                data = json.load(f)
            res = dieta_logica.importar_recetas_desde_datos(data)
            self.refrescar_todo()
            msg = f"Se importaron {res['guardadas']} receta(s) correctamente."
            if res["errores"]:
                muestra = "\n".join(res["errores"][:5])
                msg += f"\n\nCon observaciones ({len(res['errores'])}):\n{muestra}"
            messagebox.showinfo("Importar recetas", msg)
        except Exception as e:
            messagebox.showerror("Error importando JSON", str(e))

    def _exportar_recetas_json(self):
        ruta = filedialog.asksaveasfilename(
            title="Exportar recetario a JSON",
            defaultextension=".json",
            initialfile="mis_recetas.json",
            filetypes=[("Archivos JSON", "*.json")],
        )
        if not ruta:
            return
        try:
            datos = {"recetas": db.exportar_recetas_lista()}
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=2)
            messagebox.showinfo("Exportar recetas", f"Se exportaron {len(datos['recetas'])} receta(s) a:\n{ruta}")
        except Exception as e:
            messagebox.showerror("Error exportando JSON", str(e))

    def _guardar_config_dieta(self):
        try:
            activas = [k for k, v in self.vars_comidas.items() if v.get()]
            db.guardar_config_dieta(activas, self.ent_ayuno.get())
            self._cargar_campos_config()
            self.refrescar_todo()
            messagebox.showinfo("Dieta", "Horario y comidas actualizados.")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _buscar_off(self):
        termino = self.ent_off.get().strip()
        if not termino:
            return
        self.btn_off.config(state="disabled")
        self.lbl_estado_off.config(text="Consultando base local y Open Food Facts...")

        def _worker():
            try:
                res = dieta_logica.buscar_nutricion_openfoodfacts(termino, limite=5)
                self.after(0, lambda: self._fin_buscar_off(termino, res, None))
            except Exception as e:
                err = str(e)
                self.after(0, lambda: self._fin_buscar_off(termino, None, err))

        threading.Thread(target=_worker, daemon=True).start()

    def _fin_buscar_off(self, termino: str, res: list | None, error: str | None):
        self.btn_off.config(state="normal")
        self.lbl_estado_off.config(text="")
        if error:
            messagebox.showerror("Error consulta nutricional", error)
            return
        if not res:
            messagebox.showinfo("Nutrición", "No se encontraron resultados para ese término.")
            return
        lineas = [
            f"• {r['nombre']} ({r['marca']}): {r['kcal_100g']} kcal | Prot: {r['proteina_100g']}g | Carb: {r['carbo_100g']}g | Grasa: {r['grasa_100g']}g (por 100g)"
            for r in res
        ]
        messagebox.showinfo(f"Nutrición: {termino}", "\n\n".join(lineas))

    def _guardar_cuenta(self):
        try:
            cat_c = db.cargar_catalogo_condiciones().get("condiciones", {})
            etiqueta_sel = self.cb_cuenta_tipo.get()
            clave_cond = "libre"
            for k, v in cat_c.items():
                if v.get("etiqueta") == etiqueta_sel or k == etiqueta_sel:
                    clave_cond = k
                    break
            tipo_base = "solo_comida" if cat_c.get(clave_cond, {}).get("es_desembolso_alimentario") else "libre"
            db.crear_cuenta(
                self.ent_cuenta_nom.get(),
                tipo_base,
                int(self.ent_cuenta_saldo.get()),
                condicion=clave_cond,
            )
            self.ent_cuenta_nom.delete(0, "end")
            self.ent_cuenta_saldo.delete(0, "end")
            self.refrescar_todo()
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _borrar_cuenta(self):
        sel = self.tree_cuentas.selection()
        if not sel:
            return
        nombres = [str(self.tree_cuentas.item(item_id)["values"][0]) for item_id in sel]
        msg = (
            f"¿Eliminar la cuenta '{nombres[0]}'?"
            if len(nombres) == 1
            else f"¿Eliminar las {len(nombres)} cuentas seleccionadas?"
        )
        if not messagebox.askyesno("Eliminar cuentas", msg):
            return
        try:
            db.eliminar_cuentas(nombres)
            self.refrescar_todo()
        except Exception as e:
            messagebox.showerror("No se pudo eliminar", str(e))

    def _guardar_gasto(self):
        try:
            sel = self.cb_gasto_cuenta.get()
            if not sel:
                raise ValueError("Selecciona una cuenta.")
            cuenta_id = int(sel.split(" - ")[0])
            canal_sel = self.cb_gasto_canal.get()
            economia.registrar_gasto(
                cuenta_id,
                self.cb_gasto_cat.get(),
                int(self.ent_gasto_monto.get().replace(".", "").replace("$", "")),
                self.ent_gasto_desc.get(),
                fecha=self.ent_gasto_fecha.get(),                      # vacío = hoy
                subcategoria=self.cb_gasto_sub.get(),
                etiquetas=self.ent_gasto_tags.get(),
                canal="todos" if canal_sel == economia_ui.CANALES[0] else canal_sel,
            )
            self.ent_gasto_monto.delete(0, "end")
            self.ent_gasto_desc.delete(0, "end")
            self.ent_gasto_tags.delete(0, "end")
            self.ent_gasto_fecha.delete(0, "end")     # vacío = hoy: evita registrar con una fecha vieja por descuido
            self.cb_gasto_sub.set("")
            self.refrescar_todo()
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _borrar_gasto(self):
        sel = self.tree_gastos.selection()
        if not sel:
            return
        ids = [int(self.tree_gastos.item(item_id)["values"][0]) for item_id in sel]
        if len(ids) > 1:
            if not messagebox.askyesno(
                "Eliminar gastos",
                f"¿Eliminar los {len(ids)} gastos seleccionados y devolver sus montos a las cuentas correspondientes?",
            ):
                return
        db.eliminar_gastos(ids)
        self.refrescar_todo()

    def _guardar_reserva(self):
        try:
            db.definir_reserva(self.ent_res_cat.get(), int(self.ent_res_monto.get()))
            self.ent_res_cat.delete(0, "end")
            self.ent_res_monto.delete(0, "end")
            self.refrescar_todo()
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _pagar_compromiso(self):
        sel_res = self.tree_reservas.selection()
        if not sel_res:
            messagebox.showwarning("Atención", "Selecciona uno o más pagos fijos de la tabla.")
            return
        sel_cta = self.cb_pago_cuenta.get()
        if not sel_cta:
            messagebox.showwarning("Atención", "Selecciona la cuenta con la que vas a pagar.")
            return
        cats = [str(self.tree_reservas.item(item_id)["values"][0]) for item_id in sel_res]
        cuenta_id = int(sel_cta.split(" - ")[0])
        if len(cats) > 1:
            if not messagebox.askyesno("Marcar pagos fijos", f"¿Marcar como pagados los {len(cats)} compromisos seleccionados?"):
                return
        errores = []
        for cat in cats:
            try:
                db.pagar_compromiso_mensual(cat, cuenta_id)
            except Exception as e:
                errores.append(str(e))
        self.refrescar_todo()
        if errores:
            messagebox.showwarning("Aviso en pagos", "\n".join(errores))

    def _marcar_pagado_sin_descontar(self):
        sel_res = self.tree_reservas.selection()
        if not sel_res:
            messagebox.showwarning("Atención", "Selecciona uno o más pagos fijos de la tabla.")
            return
        cats = [str(self.tree_reservas.item(item_id)["values"][0]) for item_id in sel_res]
        if not messagebox.askyesno(
            "Marcar pagado sin descontar",
            f"¿Marcar {len(cats)} pago(s) fijo(s) como pagados este mes SIN descontar saldo de ninguna cuenta?",
        ):
            return
        errores = []
        for cat in cats:
            try:
                db.pagar_compromiso_mensual(cat, cuenta_id=None, descontar_saldo=False)
            except Exception as e:
                errores.append(str(e))
        self.refrescar_todo()
        if errores:
            messagebox.showwarning("Aviso en pagos", "\n".join(errores))

    def _borrar_reserva(self):
        sel = self.tree_reservas.selection()
        if not sel:
            return
        cats = [str(self.tree_reservas.item(item_id)["values"][0]) for item_id in sel]
        if len(cats) > 1:
            if not messagebox.askyesno("Eliminar pagos fijos", f"¿Eliminar los {len(cats)} pagos fijos seleccionados?"):
                return
        db.eliminar_reservas(cats)
        self.refrescar_todo()

    def _guardar_despensa(self):
        try:
            db.fijar_stock(self.ent_desp_ing.get(), float(self.ent_desp_cant.get()), self.cb_desp_u.get())
            self.ent_desp_ing.delete(0, "end")
            self.ent_desp_cant.delete(0, "end")
            self.refrescar_todo()
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _borrar_despensa(self):
        sel = self.tree_despensa.selection()
        if not sel:
            return
        ings = [str(self.tree_despensa.item(item_id)["values"][0]) for item_id in sel]
        if len(ings) > 1:
            if not messagebox.askyesno("Eliminar de despensa", f"¿Eliminar los {len(ings)} ingredientes seleccionados de tu despensa?"):
                return
        db.eliminar_stocks(ings)
        self.refrescar_todo()

    def _guardar_precio(self):
        try:
            db.registrar_precio(
                self.ent_pr_ing.get(),
                int(self.ent_pr_precio.get()),
                float(self.ent_pr_cant.get()),
                self.cb_pr_u.get(),
                fuente="real",
                respetar_real=False,
            )
            self.ent_pr_ing.set("")
            self.ent_pr_precio.delete(0, "end")
            self.ent_pr_cant.delete(0, "end")
            self.refrescar_todo()
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _cargar_precio_para_editar(self, _event=None):
        sel = self.tree_precios.selection()
        if not sel:
            return
        vals = self.tree_precios.item(sel[0])["values"]
        ing = str(vals[0])
        precio_raw = str(vals[2]).strip()
        env_raw = str(vals[3]).strip()

        if precio_raw == "Sin precio":
            precio_limpio = ""
            cant_env = "1"
            unidad = env_raw.replace("(sug:", "").replace(")", "").strip() or "kg"
        else:
            precio_limpio = precio_raw.replace("$", "").replace(",", "").strip()
            env_partes = env_raw.split(" ", 1)
            cant_env = env_partes[0] if env_partes else "1"
            unidad = env_partes[1] if len(env_partes) > 1 else "kg"

        self.ent_pr_ing.set(ing)
        for ent, val in [
            (self.ent_pr_precio, precio_limpio),
            (self.ent_pr_cant, cant_env),
        ]:
            ent.delete(0, "end")
            ent.insert(0, val)
        self.cb_pr_u.set(unidad if unidad in db.UNIDADES_VALIDAS else "kg")
        self.ent_pr_precio.focus_set()
        self.ent_pr_precio.select_range(0, "end")

    def _limpiar_precios_huerfanos(self):
        info = db.obtener_tabla_precios_recetario(filtro="recetario")
        n_h = info["huerfanos"]
        if n_h == 0:
            messagebox.showinfo("Precios", "No hay precios huérfanos: todos los precios guardados se usan en tus recetas activas.")
            return
        muestra = ", ".join(info["nombres_huerfanos"][:6]) + ("..." if n_h > 6 else "")
        if not messagebox.askyesno(
            "Limpiar precios no usados",
            f"Se encontraron {n_h} precio(s) que no usa ninguna receta activa ({muestra}).\n"
            "¿Eliminarlos de la base de datos? (Los ingredientes de tu recetario quedan intactos).",
        ):
            return
        borrados = db.limpiar_precios_huerfanos(respetar_real=False)
        self.refrescar_todo()
        self.lbl_estado_precios.config(text=f"Limpieza lista: se eliminaron {borrados} precio(s) no usados por el recetario.")

    def _borrar_precios_estimados(self):
        n = db.eliminar_precios_estimados()
        self.refrescar_todo()
        self.lbl_estado_precios.config(text=f"Se eliminaron {n} precio(s) estimado(s). Tus precios reales siguen intactos.")

    def _refrescar_tabla_precios(self):
        for i in self.tree_precios.get_children():
            self.tree_precios.delete(i)
        clave_f = self._map_filtro_precios.get(self.cb_filtro_precios.get(), "recetario")
        datos = db.obtener_tabla_precios_recetario(filtro=clave_f)

        # Actualizar sugerencias del Combobox de precio real con ingredientes del recetario
        rec_map = db.obtener_ingredientes_recetario()
        self.ent_pr_ing["values"] = sorted(rec_map.keys())

        huerf_txt = f"  |  No usados en DB: {datos['huerfanos']}" if datos["huerfanos"] > 0 else ""
        self.lbl_resumen_precios.config(
            text=f"Recetario: {datos['con_precio']}/{datos['total_recetario']} con precio  |  Sin precio: {datos['sin_precio']}{huerf_txt}"
        )

        for f in datos["filas"]:
            uso_txt = f"{f['recetas_count']} rec." if f["recetas_count"] > 0 else "No usado"
            if f["precio_total"] is None:
                pr_txt = "Sin precio"
                env_txt = f"(sug: {f['unidad_sugerida']})"
            else:
                pr_txt = f"${f['precio_total']:,}"
                env_txt = f"{round(float(f['cantidad_envase']), 2)} {f['unidad']}"
            self.tree_precios.insert(
                "", "end",
                values=(f["ingrediente"], uso_txt, pr_txt, env_txt, f["fuente"], f["fecha"]),
            )

    def _borrar_precio(self):
        sel = self.tree_precios.selection()
        if not sel:
            return
        ings = [str(self.tree_precios.item(item_id)["values"][0]) for item_id in sel]
        if len(ings) > 1:
            if not messagebox.askyesno("Eliminar precios", f"¿Eliminar los {len(ings)} precios seleccionados?"):
                return
        db.eliminar_precios(ings)
        self.refrescar_todo()

    def _guardar_exclusion(self):
        val = db.normalizar_ingrediente(self.ent_excl.get())
        if not val:
            return
        with db.get_connection() as conn:
            conn.execute("INSERT OR IGNORE INTO preferencias (tipo, valor) VALUES ('exclusion', ?)", (val,))
        self.ent_excl.delete(0, "end")
        self.refrescar_todo()

    def _borrar_exclusion(self):
        sel = self.tree_exclusiones.selection()
        if not sel:
            return
        vals = [str(self.tree_exclusiones.item(item_id)["values"][0]) for item_id in sel]
        if len(vals) > 1:
            if not messagebox.askyesno("Quitar exclusiones", f"¿Quitar las {len(vals)} exclusiones seleccionadas?"):
                return
        db.eliminar_exclusiones(vals)
        self.refrescar_todo()

    def _cargar_campos_config(self):
        """Carga los valores guardados en los Entry/Combobox de Perfil, Horario y Zona (sin pisar ediciones en vivo)."""
        cfg = db.obtener_config_dieta()
        req = db.calcular_requerimientos_nutricionales()
        zona = db.obtener_zona_precios()

        for ent, val in [
            (self.ent_peso, str(req["peso_kg"])),
            (self.ent_estatura, str(req["estatura_cm"])),
            (self.ent_edad, str(req["edad"])),
            (self.ent_ayuno, cfg.get("ventana_ayuno", "")),
            (self.ent_pais, zona["pais"]),
            (self.ent_ciudad, zona["ciudad"]),
            (self.ent_moneda, zona["moneda"]),
        ]:
            ent.delete(0, "end")
            ent.insert(0, val)

        self.cb_sexo.set(req["sexo"])
        self.cb_actividad.set(req["actividad"])
        self.cb_objetivo.set(req["objetivo"])
        self.cb_epoca.set(zona["epoca_cfg"])

        for c_nom, var in self.vars_comidas.items():
            var.set(c_nom in cfg["comidas_activas"])

    def refrescar_todo(self):
        resumen = db.calcular_presupuesto_semanal()
        cfg = db.obtener_config_dieta()
        req = db.calcular_requerimientos_nutricionales()
        zona = db.obtener_zona_precios()
        ubic = f"{zona['ciudad']}, {zona['pais']}" if zona["ciudad"] else zona["pais"]

        self.lbl_presupuesto.config(
            text=f"Presupuesto semanal para comida: ${resumen['presupuesto_semanal_comida']:,} {zona['moneda']}"
        )
        self.lbl_detalle_presupuesto.config(
            text=f"Saldo solo comida: ${resumen['saldo_solo_comida']:,}  |  Saldo libre: ${resumen['saldo_libre']:,}  |  Pagos fijos pendientes: ${resumen['reserva_no_comida_pendiente']:,}"
        )
        self.lbl_cupos_canal.config(
            text=(
                f"Restan {resumen['dias_restantes_mes']} días ({resumen['semanas_restantes']} sem.)  |  "
                f"Cupo supermercado: ${resumen.get('cupo_super_semanal', 0):,}/sem  |  "
                f"Feria/otros: ${resumen.get('cupo_no_super_semanal', 0):,}/sem"
            )
        )
        self.lbl_estructura_dieta.config(
            text=f"Horario: {cfg.get('ventana_ayuno', '')}  |  Comidas: {', '.join(c.capitalize() for c in cfg['comidas_activas'])}"
        )
        self.lbl_objetivo_fisico.config(
            text=(
                f"Objetivo: {req['objetivo'].upper()} ({req['kcal_objetivo']:,} kcal | P:{req['proteina_objetivo_g']}g "
                f"C:{req['carbo_objetivo_g']}g G:{req['grasa_objetivo_g']}g)  |  "
                f"Perfil: {req['peso_kg']} kg, {req['estatura_cm']} cm ({req['actividad']})  |  Zona: {ubic} ({zona['epoca_resuelta']})"
            )
        )

        self.lbl_resumen_perfil.config(
            text=(
                f"TMB: {req['tmb']} kcal  |  Mantención: {req['get_mantencion']} kcal  |  "
                f"Meta ({req['objetivo']}): {req['kcal_objetivo']} kcal | P:{req['proteina_objetivo_g']}g "
                f"C:{req['carbo_objetivo_g']}g G:{req['grasa_objetivo_g']}g"
            )
        )

        compromisos = db.obtener_estado_compromisos()

        with db.get_connection() as conn:
            cuentas = conn.execute("SELECT * FROM cuentas ORDER BY id").fetchall()
            gastos = conn.execute(
                """
                SELECT g.id, g.fecha, c.nombre AS cuenta, g.categoria, g.monto, g.descripcion
                FROM gastos g JOIN cuentas c ON g.cuenta_id = c.id
                ORDER BY g.fecha DESC, g.id DESC
                """
            ).fetchall()
            despensa = conn.execute("SELECT * FROM despensa ORDER BY ingrediente").fetchall()
            precios = conn.execute("SELECT * FROM precios ORDER BY ingrediente").fetchall()
            recetas = conn.execute("SELECT * FROM recetas ORDER BY tipo_comida, id").fetchall()
            exclusiones = [r["valor"] for r in conn.execute("SELECT valor FROM preferencias WHERE tipo='exclusion' ORDER BY valor").fetchall()]
            ultimo_plan = conn.execute("SELECT * FROM plan_semanal ORDER BY id DESC LIMIT 1").fetchone()

        opts_c = [f"{c['id']} - {c['nombre']} (${c['saldo']:,})" for c in cuentas]
        for cb in (self.cb_gasto_cuenta, self.cb_pago_cuenta):
            cb["values"] = opts_c
            if opts_c and cb.get() not in opts_c:
                cb.set(opts_c[0])

        cats_sugeridas = ["comida"] + [c["categoria"] for c in compromisos]
        cats_sugeridas += [x for x in economia.categorias_conocidas() if x not in cats_sugeridas]
        self.cb_gasto_sub["values"] = economia.subcategorias_conocidas()
        self.cb_gasto_cat["values"] = cats_sugeridas
        if not self.cb_gasto_cat.get():
            self.cb_gasto_cat.set("comida")

        for tree in (
            self.tree_cuentas, self.tree_reservas,
            self.tree_despensa, self.tree_precios, self.tree_compras,
            self.tree_recetas, self.tree_exclusiones, self.tree_mods,
        ):
            for i in tree.get_children():
                tree.delete(i)

        cat_cond_ref = db.cargar_catalogo_condiciones().get("condiciones", {})
        if cat_cond_ref:
            self._map_cond_cuentas = {k: v.get("etiqueta", k) for k, v in cat_cond_ref.items()}
            vals_cond = list(self._map_cond_cuentas.values())
            prev_c = self.cb_cuenta_tipo.get()
            self.cb_cuenta_tipo["values"] = vals_cond
            if prev_c in vals_cond:
                self.cb_cuenta_tipo.set(prev_c)
            elif vals_cond:
                self.cb_cuenta_tipo.set(vals_cond[0])

        for c in cuentas:
            cond_info = db.obtener_condicion_cuenta(c["nombre"], c["tipo"])
            cond_txt = cond_info.get("etiqueta") or c["tipo"]
            self.tree_cuentas.insert("", "end", values=(c["nombre"], cond_txt, f"${c['saldo']:,}"))
        for comp in compromisos:
            self.tree_reservas.insert(
                "", "end",
                values=(
                    comp["categoria"],
                    f"${comp['monto_mensual']:,}",
                    f"${comp['pagado_mes']:,}",
                    f"${comp['pendiente_mes']:,}",
                    comp["estado"],
                ),
            )
        for d in despensa:
            cant_limpia = round(float(d["cantidad"]), 2)
            self.tree_despensa.insert("", "end", values=(d["ingrediente"], cant_limpia, d["unidad"], d["ultima_actualizacion"][:10]))
        self._refrescar_tabla_precios()
        for r in recetas:
            ings = ", ".join(f"{x['ingrediente']} ({x['cantidad']}{x['unidad']})" for x in json.loads(r["ingredientes_json"]))
            self.tree_recetas.insert("", "end", values=(r["id"], r["tipo_comida"], r["nombre"], r["energia"], r["kcal"], r["proteina_g"], ings))
        for info_ex in dieta_logica.evaluar_exclusiones(exclusiones):
            self.tree_exclusiones.insert("", "end", values=(info_ex["valor"], info_ex["estado"]))
        for m in self.mod_ctx.mods_cargados:
            self.tree_mods.insert("", "end", values=(m["archivo"], m["nombre"], m["estado"], m["descripcion"]))

        self._dibujar_grafico_comparativo()

        for i in self.tree_menu.get_children():
            self.tree_menu.delete(i)
        self._menu_items_cache = {}
        if ultimo_plan:
            plan = json.loads(ultimo_plan["plan_json"])
            compras = json.loads(ultimo_plan["compras_json"])
            costo_caja = compras.get("costo_caja_total", compras.get("costo_total_estimado", 0))
            costo_prop = compras.get("costo_proporcional_total", costo_caja)
            sin_p = compras.get("items_sin_precio", 0)
            ppto_plan = ultimo_plan["presupuesto_asignado"]
            estado_ppto = "OK" if (ppto_plan <= 0 or costo_caja <= ppto_plan) else "SUPERA PRESUPUESTO"
            aviso_sp = f"  |  Sin precio: {sin_p} ítem(s)" if sin_p > 0 else ""
            dual_c = compras.get("dual")
            if dual_c:  # comparación de escenarios (puede no existir en planes antiguos)
                aviso_sp += (
                    f"  |  Todo en super: ${dual_c['costo_super']:,} "
                    f"(+${dual_c['diferencia']:,} vs más barato)"
                )

            self.lbl_costo_compras.config(
                text=(
                    f"Desembolso real en caja: ${costo_caja:,} {zona['moneda']} ({estado_ppto} vs ${ppto_plan:,})  |  "
                    f"Costo proporcional consumido: ${costo_prop:,}{aviso_sp}"
                )
            )
            for item in compras.get("items", []):
                c_caja = item.get("costo_caja", item.get("costo_estimado"))
                c_prop = item.get("costo_proporcional", c_caja)
                caja_txt = f"${c_caja:,}" if c_caja is not None else "Sin precio"
                prop_txt = f"${c_prop:,}" if c_prop is not None else "Sin precio"
                env_txt = item.get("compra_caja", f"{item['faltante']} {item['unidad']}")
                fuente_txt = item.get("fuente", "real" if c_caja is not None else "sin_precio")
                c_sup = item.get("costo_super")
                sup_txt = f"${c_sup:,}" if c_sup is not None else "—"
                self.tree_compras.insert(
                    "", "end",
                    values=(
                        item["ingrediente"],
                        f"{item['faltante']} {item['unidad']}",
                        env_txt,
                        item.get("canal", ""),
                        caja_txt,
                        sup_txt,
                        prop_txt,
                        fuente_txt,
                    ),
                )

            meta_txt = ""
            if "kcal_meta" in plan:
                meta_txt = (
                    f"  |  Meta ({plan.get('objetivo', '')}): {plan['kcal_meta']} kcal | "
                    f"P:{plan.get('proteina_meta_g', 0)}g C:{plan.get('carbo_meta_g', 0)}g G:{plan.get('grasa_meta_g', 0)}g"
                )
            zona_plan = f"  |  Temporada: {plan['zona']}" if plan.get("zona") else ""
            linea_cab = (
                f"Plan del {ultimo_plan['fecha_creacion']}  |  Presupuesto: ${ppto_plan:,}  |  "
                f"Caja: ${costo_caja:,} ({estado_ppto}){zona_plan}{meta_txt}"
            )
            self.lbl_resumen_plan.config(text=linea_cab)
            self.lbl_ultimo_plan_info.config(
                text=f"Último plan: {ultimo_plan['fecha_creacion']}  |  Caja: ${costo_caja:,} vs ${ppto_plan:,} ({estado_ppto})"
            )
            if not self._generando_ia:
                diag = [
                    f"ÚLTIMO PLAN GENERADO ({ultimo_plan['fecha_creacion']})",
                    f"  • Presupuesto asignado : ${ppto_plan:,} {zona['moneda']}",
                    f"  • Desembolso en caja   : ${costo_caja:,} {zona['moneda']}  [{estado_ppto}]",
                    f"  • Costo proporcional   : ${costo_prop:,} {zona['moneda']}",
                    f"  • Ahorro por despensa  : ${plan.get('ahorro_despensa_semanal', compras.get('ahorro_despensa_total', 0)):,} {zona['moneda']}",
                    f"  • Ítems a comprar      : {len(compras.get('items', []))} (sin precio: {sin_p})",
                ]
                if dual_c:
                    diag.append(
                        f"  • Comparación canal    : Más barato ${dual_c['costo_barato']:,}  |  "
                        f"Todo en super ${dual_c['costo_super']:,} (+${dual_c['diferencia']:,})  |  Modo: {dual_c.get('modo_elegido', 'barato')}"
                    )
                if plan.get("ajustes_automaticos"):
                    diag.append("")
                    diag.append("AJUSTES Y ALERTAS DEL OPTIMIZADOR:")
                    for aj in plan.get("ajustes_automaticos", []):
                        diag.append(f"  ! {aj}")
                self.txt_log_gen.config(state="normal")
                self.txt_log_gen.delete("1.0", "end")
                self.txt_log_gen.insert("1.0", "\n".join(diag))
                self.txt_log_gen.config(state="disabled")

            primer_iid = None
            for d_idx, d in enumerate(plan.get("dias", [])):
                if "comidas" not in d:
                    continue
                for tipo_c, rec in d["comidas"].items():
                    iid = f"{d_idx}:{tipo_c}"
                    self._menu_items_cache[iid] = (d, tipo_c, rec)
                    self.tree_menu.insert(
                        "", "end", iid=iid,
                        values=(
                            d.get("dia", ""),
                            tipo_c.capitalize(),
                            rec.get("nombre", ""),
                            rec.get("kcal", 0),
                            rec.get("proteina_g", 0),
                        ),
                    )
                    if primer_iid is None:
                        primer_iid = iid
            if primer_iid:
                self.tree_menu.selection_set(primer_iid)
            self._mostrar_detalle_menu()
        else:
            self.lbl_resumen_plan.config(
                text="Aún no hay ningún plan generado. Ve a la pestaña 'Generación y Resumen' para crear uno."
            )
            self.lbl_ultimo_plan_info.config(text="Último plan: ninguno generado aún.")
            if not self._generando_ia:
                self.txt_log_gen.config(state="normal")
                self.txt_log_gen.delete("1.0", "end")
                self.txt_log_gen.insert("1.0", "Aún no hay ningún plan generado.\nAprieta 'Generar Semana desde Recetario' arriba para iniciar.")
                self.txt_log_gen.config(state="disabled")
            self._mostrar_detalle_menu()

        # Economía v2: actualiza libro, abonos, gráficos, auditor y cierres
        try:
            self.panel_eco.refrescar()
        except Exception as e:
            print(f"Aviso: no se pudo refrescar Economía v2: {e}")
        # Ganchos que los mods registraron con ctx.registrar_refresco(fn)
        for fn_refresco in self.mod_ctx.refrescos:
            try:
                fn_refresco(self)
            except Exception as e:
                print(f"Aviso: falló un refresco de mod: {e}")



class RecetaViewerDialog(tk.Toplevel):
    """Ventana cómoda y redimensionable para leer ingredientes y pasos detallados de una receta."""

    def __init__(self, parent, receta: dict, on_edit=None):
        super().__init__(parent)
        self.parent = parent
        self.receta = receta
        self.on_edit = on_edit

        self.title(f"Receta — {receta.get('nombre', '')}")
        self.geometry("880x620")
        self.minsize(680, 460)
        self.configure(bg="#121212")
        self.transient(parent)
        self._construir_ui()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        self.lift()
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_set()

    def _construir_ui(self):
        r = self.receta

        # Cabecera: título + badges de metadatos y macros
        f_top = ttk.LabelFrame(self, text="Ficha de Receta", padding=12)
        f_top.pack(fill="x", padx=12, pady=(12, 6))

        ttk.Label(
            f_top,
            text=r.get("nombre", ""),
            font=("Sans", 13, "bold"),
            foreground="#ffffff",
            wraplength=820,
            justify="left",
        ).pack(anchor="w")

        temp_txt = f"  |  Temporada: {r['temporada']}" if r.get("temporada") else ""
        ene_txt = "Baja (<15 min)" if r.get("energia") == "baja" else "Normal"
        ttk.Label(
            f_top,
            text=f"Comida: {str(r.get('tipo_comida', '')).capitalize()}  |  Energía: {ene_txt}{temp_txt}",
            foreground="#93c5fd",
            font=("Sans", 10),
        ).pack(anchor="w", pady=(4, 2))

        ttk.Label(
            f_top,
            text=(
                f"Nutrición por porción:  {r.get('kcal', 0)} kcal   •   "
                f"Prot: {r.get('proteina_g', 0)} g   •   "
                f"Carb: {r.get('carbo_g', 0)} g   •   "
                f"Grasa: {r.get('grasa_g', 0)} g"
            ),
            foreground="#fcd34d",
            font=("Sans", 10, "bold"),
        ).pack(anchor="w", pady=(2, 0))

        # Cuerpo: Ingredientes (ancho fijo a la izquierda) | Paso a paso (resto a la derecha)
        cuerpo = ttk.Frame(self)
        cuerpo.pack(fill="both", expand=True, padx=12, pady=6)

        f_ing = ttk.LabelFrame(
            cuerpo,
            text=f"Ingredientes ({len(r.get('ingredientes', []))})",
            padding=8,
            width=300,
        )
        f_ing.pack(side="left", fill="y", padx=(0, 8))
        f_ing.pack_propagate(False)

        f_pas = ttk.LabelFrame(cuerpo, text="Preparación Paso a Paso", padding=8)
        f_pas.pack(side="left", fill="both", expand=True)

        # Tabla con scroll para ingredientes
        cont_i = ttk.Frame(f_ing, style="Card.TFrame")
        cont_i.pack(fill="both", expand=True)
        tree_i = ttk.Treeview(cont_i, columns=("ingrediente", "cantidad"), show="headings", selectmode="browse")
        sc_i = ttk.Scrollbar(cont_i, orient="vertical", command=tree_i.yview)
        tree_i.configure(yscrollcommand=sc_i.set)
        tree_i.heading("ingrediente", text="Ingrediente")
        tree_i.heading("cantidad", text="Cantidad")
        tree_i.column("ingrediente", width=175, minwidth=120, anchor="w", stretch=True)
        tree_i.column("cantidad", width=85, minwidth=75, anchor="e", stretch=False)
        tree_i.pack(side="left", fill="both", expand=True)
        sc_i.pack(side="right", fill="y")

        for item in r.get("ingredientes", []):
            cant = item.get("cantidad", "")
            if isinstance(cant, float) and cant.is_integer():
                cant = int(cant)
            nom_i = str(item.get("ingrediente", ""))
            cant_txt = f"{cant} {item.get('unidad', '')}".strip()
            tree_i.insert("", "end", values=(nom_i, cant_txt))

        # Visor con scroll y formato cómodo para pasos
        txt_pasos = scrolledtext.ScrolledText(
            f_pas,
            wrap="word",
            bg="#181818",
            fg="#e5e5e5",
            font=("Sans", 10),
            borderwidth=0,
            padx=12,
            pady=10,
            spacing1=4,
            spacing2=2,
            spacing3=8,
        )
        txt_pasos.pack(fill="both", expand=True)
        txt_pasos.tag_configure("num_paso", foreground="#93c5fd", font=("Sans", 10, "bold"))
        txt_pasos.tag_configure("texto_paso", foreground="#e5e5e5", font=("Sans", 10))
        txt_pasos.tag_configure("vacio", foreground="#9ca3af", font=("Sans", 10, "italic"))

        pasos = OrganizadorApp._parsear_pasos(r.get("pasos", ""))
        if pasos:
            for idx, paso in enumerate(pasos, start=1):
                txt_pasos.insert("end", f"{idx}. ", "num_paso")
                txt_pasos.insert("end", f"{paso}\n", "texto_paso")
        else:
            txt_pasos.insert("end", "(Esta receta aún no tiene pasos detallados.)", "vacio")
        txt_pasos.config(state="disabled")

        # Barra inferior
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=(4, 12))
        if self.on_edit:
            ttk.Button(bar, text="Editar esta receta", command=self._editar).pack(side="left")
        ttk.Button(bar, text="Cerrar (Esc)", command=self.destroy).pack(side="right")

    def _editar(self):
        cb = self.on_edit
        self.destroy()
        if cb:
            cb()


class RecetaDialog(tk.Toplevel):
    """Ventana modal para crear/editar recetas, auto-calcular macros y pedir borradores revisables a Ollama."""

    def __init__(self, parent, modelo: str, receta: dict | None = None, on_saved=None):
        super().__init__(parent)
        self.parent = parent
        self.modelo = modelo
        self.receta = receta
        self.on_saved = on_saved
        self.ingredientes: list[dict] = list(receta["ingredientes"]) if receta else []

        self.title("Editar Receta" if receta else "Nueva Receta")
        self.geometry("760x600")
        self.configure(bg="#121212")
        self.transient(parent)
        self.grab_set()

        self._construir_ui()
        if receta:
            self._cargar_en_formulario(receta)
        self._refrescar_ingredientes()

    def _construir_ui(self):
        # 1. Borrador asistido por IA (solo al crear o como apoyo revisable antes de guardar)
        f_ia = ttk.LabelFrame(self, text="Asistente opcional: generar 1 borrador revisable con Ollama (no guarda solo)", padding=8)
        f_ia.pack(fill="x", padx=10, pady=(10, 4))

        ttk.Label(f_ia, text="Pista (opc.):").pack(side="left", padx=(0, 6))
        self.ent_pista = ttk.Entry(f_ia, width=36)
        self.ent_pista.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.btn_ia = ttk.Button(f_ia, text=f"Sugerir borrador ({self.modelo})", command=self._pedir_borrador_ia)
        self.btn_ia.pack(side="left")

        self.lbl_ia_estado = ttk.Label(self, text="", style="Bg.TLabel", foreground="#93c5fd")
        self.lbl_ia_estado.pack(anchor="w", padx=12)

        # 2. Datos básicos
        f_bas = ttk.LabelFrame(self, text="Datos de la Receta", padding=10)
        f_bas.pack(fill="x", padx=10, pady=4)
        f_bas.columnconfigure(1, weight=1)

        ttk.Label(f_bas, text="Nombre:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.ent_nombre = ttk.Entry(f_bas)
        self.ent_nombre.grid(row=0, column=1, columnspan=3, sticky="ew", padx=4, pady=3)

        ttk.Label(f_bas, text="Comida:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.cb_tipo = ttk.Combobox(f_bas, values=db.COMIDAS_POSIBLES, state="readonly", width=16)
        self.cb_tipo.set("almuerzo")
        self.cb_tipo.grid(row=1, column=1, sticky="w", padx=4, pady=3)

        ttk.Label(f_bas, text="Energía:").grid(row=1, column=2, sticky="w", padx=(12, 4), pady=3)
        self.cb_energia = ttk.Combobox(f_bas, values=("normal", "baja"), state="readonly", width=14)
        self.cb_energia.set("normal")
        self.cb_energia.grid(row=1, column=3, sticky="w", padx=4, pady=3)

        # 3. Ingredientes
        f_ing = ttk.LabelFrame(self, text="Ingredientes (para 1 porción)", padding=8)
        f_ing.pack(fill="both", expand=True, padx=10, pady=4)

        bar_add = ttk.Frame(f_ing, style="Card.TFrame")
        bar_add.pack(fill="x", pady=(0, 6))

        ttk.Label(bar_add, text="Ingrediente:").pack(side="left", padx=(0, 4))
        self.cb_ing = ttk.Combobox(bar_add, values=db.obtener_ingredientes_conocidos(), width=26)
        self.cb_ing.pack(side="left", padx=(0, 8))

        ttk.Label(bar_add, text="Cant.:").pack(side="left", padx=(0, 4))
        self.ent_cant = ttk.Entry(bar_add, width=8)
        self.ent_cant.pack(side="left", padx=(0, 8))

        ttk.Label(bar_add, text="Unidad:").pack(side="left", padx=(0, 4))
        self.cb_uni = ttk.Combobox(bar_add, values=db.UNIDADES_VALIDAS, width=9)
        self.cb_uni.set("g")
        self.cb_uni.pack(side="left", padx=(0, 8))

        ttk.Button(bar_add, text="+ Agregar", command=self._agregar_ingrediente).pack(side="left")

        cont_t = ttk.Frame(f_ing, style="Card.TFrame")
        cont_t.pack(fill="both", expand=True)
        self.tree_ing = ttk.Treeview(cont_t, columns=("ingrediente", "cantidad", "unidad"), show="headings", height=4, selectmode="extended")
        sc_y = ttk.Scrollbar(cont_t, orient="vertical", command=self.tree_ing.yview)
        self.tree_ing.configure(yscrollcommand=sc_y.set)
        for col, txt, w in [("ingrediente", "Ingrediente", 340), ("cantidad", "Cantidad", 110), ("unidad", "Unidad", 110)]:
            self.tree_ing.heading(col, text=txt)
            self.tree_ing.column(col, width=w, anchor="w")
        self.tree_ing.pack(side="left", fill="both", expand=True)
        sc_y.pack(side="right", fill="y")
        if hasattr(self.parent, "_habilitar_multiseleccion"):
            self.parent._habilitar_multiseleccion(self.tree_ing, on_delete=self._quitar_ingrediente)

        ttk.Button(f_ing, text="Quitar selección", style="Danger.TButton", command=self._quitar_ingrediente).pack(anchor="e", pady=(6, 0))

        # 4. Macros con auto-cálculo
        f_mac = ttk.LabelFrame(self, text="Nutrición por Porción (calculable desde ingredientes o editable)", padding=8)
        f_mac.pack(fill="x", padx=10, pady=4)

        row_m = ttk.Frame(f_mac, style="Card.TFrame")
        row_m.pack(fill="x")

        ttk.Label(row_m, text="Kcal:").pack(side="left", padx=(0, 4))
        self.ent_kcal = ttk.Entry(row_m, width=7)
        self.ent_kcal.pack(side="left", padx=(0, 10))

        ttk.Label(row_m, text="Prot (g):").pack(side="left", padx=(0, 4))
        self.ent_prot = ttk.Entry(row_m, width=7)
        self.ent_prot.pack(side="left", padx=(0, 10))

        ttk.Label(row_m, text="Carb (g):").pack(side="left", padx=(0, 4))
        self.ent_carb = ttk.Entry(row_m, width=7)
        self.ent_carb.pack(side="left", padx=(0, 10))

        ttk.Label(row_m, text="Grasa (g):").pack(side="left", padx=(0, 4))
        self.ent_grasa = ttk.Entry(row_m, width=7)
        self.ent_grasa.pack(side="left", padx=(0, 12))

        ttk.Button(row_m, text="Auto-calcular Macros", command=self._autocalcular_macros).pack(side="left")

        self.lbl_macros_info = ttk.Label(f_mac, text="", foreground="#86efac")
        self.lbl_macros_info.pack(anchor="w", pady=(4, 0))

        # 5. Pasos
        f_pas = ttk.LabelFrame(self, text="Preparación (un paso por línea)", padding=8)
        f_pas.pack(fill="x", padx=10, pady=4)
        self.txt_pasos = scrolledtext.ScrolledText(
            f_pas, height=6, wrap="word", bg="#262626", fg="#ffffff",
            insertbackground="#ffffff", font=("Sans", 10), borderwidth=0, padx=6, pady=4
        )
        self.txt_pasos.pack(fill="x")

        # 6. Botones finales
        bar_fin = ttk.Frame(self)
        bar_fin.pack(fill="x", padx=10, pady=(6, 10))
        ttk.Button(bar_fin, text="Guardar Receta", style="Success.TButton", command=self._guardar).pack(side="right", padx=(6, 0))
        ttk.Button(bar_fin, text="Cancelar", command=self.destroy).pack(side="right")

    def _cargar_en_formulario(self, datos: dict):
        self.ent_nombre.delete(0, "end")
        self.ent_nombre.insert(0, datos.get("nombre", ""))
        self.cb_tipo.set(datos.get("tipo_comida", "almuerzo"))
        self.cb_energia.set(datos.get("energia", "normal"))

        for ent, clave in [
            (self.ent_kcal, "kcal"),
            (self.ent_prot, "proteina_g"),
            (self.ent_carb, "carbo_g"),
            (self.ent_grasa, "grasa_g"),
        ]:
            ent.delete(0, "end")
            ent.insert(0, str(datos.get(clave, 0)))

        self.txt_pasos.delete("1.0", "end")
        self.txt_pasos.insert("1.0", datos.get("pasos", ""))

        self.ingredientes = [dict(x) for x in datos.get("ingredientes", [])]
        self._refrescar_ingredientes()

    def _refrescar_ingredientes(self):
        for i in self.tree_ing.get_children():
            self.tree_ing.delete(i)
        for idx, it in enumerate(self.ingredientes):
            self.tree_ing.insert("", "end", iid=str(idx), values=(it["ingrediente"], it["cantidad"], it["unidad"]))

    def _agregar_ingrediente(self):
        nom = db.normalizar_ingrediente(self.cb_ing.get())
        if not nom:
            messagebox.showwarning("Atención", "Escribe o selecciona un ingrediente.", parent=self)
            return
        try:
            cant = float(self.ent_cant.get().replace(",", "."))
            if cant <= 0:
                raise ValueError()
        except ValueError:
            messagebox.showerror("Error", "Ingresa una cantidad numérica mayor a 0.", parent=self)
            return
        u = self.cb_uni.get().strip()
        if u not in db.UNIDADES_VALIDAS:
            messagebox.showerror("Error", f"Unidad inválida. Usa: {', '.join(db.UNIDADES_VALIDAS)}", parent=self)
            return

        self.ingredientes.append({"ingrediente": nom, "cantidad": round(cant, 2), "unidad": u})
        self.cb_ing.set("")
        self.ent_cant.delete(0, "end")
        self._refrescar_ingredientes()
        self._autocalcular_macros()

    def _quitar_ingrediente(self):
        sel = self.tree_ing.selection()
        if not sel:
            return
        indices = sorted((int(item_id) for item_id in sel), reverse=True)
        for idx in indices:
            if 0 <= idx < len(self.ingredientes):
                self.ingredientes.pop(idx)
        self._refrescar_ingredientes()
        if self.ingredientes:
            self._autocalcular_macros()

    def _autocalcular_macros(self):
        if not self.ingredientes:
            self.lbl_macros_info.config(text="Agrega ingredientes primero para calcular macros.")
            return
        res = dieta_logica.calcular_macros_ingredientes(self.ingredientes)
        for ent, val in [
            (self.ent_kcal, res["kcal"]),
            (self.ent_prot, res["proteina_g"]),
            (self.ent_carb, res["carbo_g"]),
            (self.ent_grasa, res["grasa_g"]),
        ]:
            ent.delete(0, "end")
            ent.insert(0, str(val))

        sin_d = res["sin_datos"]
        if sin_d:
            self.lbl_macros_info.config(
                text=f"Calculado con {len(res['reconocidos'])} ingrediente(s). Sin dato offline (ajusta si hace falta): {', '.join(sin_d)}",
                foreground="#fcd34d",
            )
        else:
            self.lbl_macros_info.config(
                text=f"Macros calculados automáticamente para los {len(res['reconocidos'])} ingrediente(s).",
                foreground="#86efac",
            )

    def _pedir_borrador_ia(self):
        tipo = self.cb_tipo.get().strip() or "almuerzo"
        pista = self.ent_pista.get().strip()
        self.btn_ia.config(state="disabled")
        self.lbl_ia_estado.config(text=f"Generando borrador de {tipo} con {self.modelo}...")

        def _worker():
            try:
                borrador = dieta_logica.sugerir_receta_borrador_ia(tipo, pista, self.modelo)
                self.after(0, lambda: _fin(borrador, None))
            except Exception as e:
                err = str(e)
                self.after(0, lambda: _fin(None, err))

        def _fin(borrador, err):
            if not self.winfo_exists():
                return
            self.btn_ia.config(state="normal")
            if err:
                self.lbl_ia_estado.config(text="")
                messagebox.showerror("Error borrador IA", err, parent=self)
                return
            self._cargar_en_formulario(borrador)
            aviso = ""
            if borrador.get("sin_datos_macros"):
                aviso = f" (sin tabla offline: {', '.join(borrador['sin_datos_macros'])})"
            self.lbl_ia_estado.config(text=f"Borrador cargado. Revísalo/edítalo y aprieta 'Guardar Receta'{aviso}.")

        threading.Thread(target=_worker, daemon=True).start()

    def _guardar(self):
        try:
            nombre = self.ent_nombre.get().strip()
            tipo = self.cb_tipo.get().strip()
            energia = self.cb_energia.get().strip()
            pasos = self.txt_pasos.get("1.0", "end").strip()
            if not self.ingredientes:
                raise ValueError("Agrega al menos 1 ingrediente antes de guardar.")

            # Si el usuario dejó kcal vacío, calcular automáticamente
            if not self.ent_kcal.get().strip():
                self._autocalcular_macros()

            kcal = int(round(float(self.ent_kcal.get().strip() or 0)))
            prot = int(round(float(self.ent_prot.get().strip() or 0)))
            carb = int(round(float(self.ent_carb.get().strip() or 0)))
            grasa = int(round(float(self.ent_grasa.get().strip() or 0)))

            if self.receta and self.receta.get("id"):
                db.actualizar_receta(
                    self.receta["id"], nombre, tipo, energia, kcal, prot, carb, grasa, self.ingredientes, pasos
                )
            else:
                db.agregar_receta(
                    nombre, tipo, energia, kcal, prot, carb, grasa, self.ingredientes, pasos,
                    respetar_bloqueada=False, sobrescribir=True
                )

            if self.on_saved:
                self.on_saved()
            self.destroy()
        except Exception as e:
            messagebox.showerror("Error guardando receta", str(e), parent=self)




class SyncDialog(tk.Toplevel):
    """Ventana modal que levanta el servidor HTTP local bajo demanda y muestra el QR de emparejamiento."""

    def __init__(self, parent, puerto: int = sync_server.DEFAULT_PORT, on_sync_done=None):
        super().__init__(parent)
        self.parent = parent
        self.on_sync_done = on_sync_done
        self.title("Sincronizar con Celular (HTTP Local)")
        self.geometry("740x480")
        self.configure(bg="#121212")
        self.transient(parent)
        self.grab_set()

        self.manager = sync_server.SyncServerManager(
            puerto=puerto,
            on_log=self._log_async,
            on_sync_done=self._notificar_refresco,
        )

        self._construir_ui()
        self.protocol("WM_DELETE_WINDOW", self._cerrar)
        try:
            self.manager.iniciar()
            self._actualizar_datos_conexion()
        except Exception as e:
            self._escribir_log(f"[ERROR] No se pudo iniciar el servidor: {e}")

    def _construir_ui(self):
        superior = ttk.Frame(self)
        superior.pack(fill="x", padx=10, pady=(10, 6))

        f_qr = ttk.LabelFrame(superior, text="Código QR", padding=8)
        f_qr.pack(side="left", padx=(0, 10))
        self.canvas_qr = tk.Canvas(f_qr, width=188, height=188, bg="#ffffff", highlightthickness=0)
        self.canvas_qr.pack()

        f_info = ttk.LabelFrame(superior, text="Datos de conexión (mismo Wi-Fi / Hotspot)", padding=10)
        f_info.pack(side="left", fill="both", expand=True)
        f_info.columnconfigure(1, weight=1)

        ttk.Label(f_info, text="URL local:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.ent_url = ttk.Entry(f_info, state="readonly")
        self.ent_url.grid(row=0, column=1, sticky="ew", padx=4, pady=3)

        ttk.Label(f_info, text="Token:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.ent_token = ttk.Entry(f_info, state="readonly")
        self.ent_token.grid(row=1, column=1, sticky="ew", padx=4, pady=3)

        ttk.Label(f_info, text="Emparejar (QR/Texto):").grid(row=2, column=0, sticky="w", padx=4, pady=3)
        self.ent_payload = ttk.Entry(f_info, state="readonly")
        self.ent_payload.grid(row=2, column=1, sticky="ew", padx=4, pady=3)

        ttk.Button(f_info, text="Copiar URL|Token", command=self._copiar_payload).grid(
            row=2, column=2, padx=(6, 0), pady=3
        )

        f_log = ttk.LabelFrame(self, text="Actividad en vivo (el servidor se apaga al cerrar esta ventana)", padding=8)
        f_log.pack(fill="both", expand=True, padx=10, pady=6)

        self.txt_log = scrolledtext.ScrolledText(
            f_log, wrap="word", bg="#181818", fg="#e5e5e5",
            font=("Monospace", 9), borderwidth=0, padx=8, pady=8, state="disabled"
        )
        self.txt_log.pack(fill="both", expand=True)

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(bar, text="Detener servidor y cerrar", style="Danger.TButton", command=self._cerrar).pack(side="right")

    def _actualizar_datos_conexion(self):
        for ent, val in (
            (self.ent_url, self.manager.url),
            (self.ent_token, self.manager.token),
            (self.ent_payload, self.manager.payload_qr),
        ):
            ent.config(state="normal")
            ent.delete(0, "end")
            ent.insert(0, val)
            ent.config(state="readonly")
        qr_render.dibujar_qr_en_canvas(self.canvas_qr, self.manager.payload_qr, tam_px=188)

    def _copiar_payload(self):
        self.clipboard_clear()
        self.clipboard_append(self.manager.payload_qr)
        self._escribir_log("Copiado al portapapeles: " + self.manager.payload_qr)

    def _log_async(self, msg: str):
        if self.winfo_exists():
            self.after(0, lambda m=msg: self._escribir_log(m))

    def _escribir_log(self, msg: str):
        if not self.winfo_exists():
            return
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", msg + "\n")
        self.txt_log.see("end")
        self.txt_log.config(state="disabled")

    def _notificar_refresco(self):
        if self.on_sync_done and self.winfo_exists():
            self.after(0, self.on_sync_done)

    def _cerrar(self):
        self.manager.detener()
        self.destroy()


if __name__ == "__main__":
    app = OrganizadorApp()
    app.mainloop()
