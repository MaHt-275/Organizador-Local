MOD_NAME = "Recetas Chilenas Extra & Regla Proteína"
MOD_DESC = "Agrega recetas reales adicionales y exige priorizar aporte proteico en cada día."


def register(ctx):
    ctx.agregar_receta(
        nombre="Arroz con huevo frito, ensalada chilena y palta",
        tipo_comida="almuerzo",
        energia="baja",
        kcal=695,
        proteina_g=25,
        carbo_g=82,
        grasa_g=30,
        ingredientes=[
            {"ingrediente": "arroz", "cantidad": 100, "unidad": "g"},
            {"ingrediente": "huevo", "cantidad": 2, "unidad": "unidad"},
            {"ingrediente": "tomate", "cantidad": 150, "unidad": "g"},
            {"ingrediente": "cebolla", "cantidad": 0.25, "unidad": "unidad"},
            {"ingrediente": "palta", "cantidad": 60, "unidad": "g"},
        ],
        pasos="Prepara arroz blanco, acompaña con 2 huevos al sartén, láminas de palta y ensalada de tomate con cebolla.",
    )
    ctx.agregar_regla_ia("Prioriza que cada día supere al menos 65g de proteína combinando las comidas activas.")
