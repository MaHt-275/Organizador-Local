import 'dart:convert';

class CondicionCuenta {
  final String etiqueta;
  final String descripcion;
  final List<String> categoriasPermitidas;
  final List<String> canalesPermitidos;
  final int? maxSellos;
  final bool esDesembolsoAlimentario;

  CondicionCuenta({
    required this.etiqueta,
    required this.descripcion,
    required this.categoriasPermitidas,
    required this.canalesPermitidos,
    required this.maxSellos,
    required this.esDesembolsoAlimentario,
  });

  factory CondicionCuenta.fromJson(Map<String, dynamic> j) {
    return CondicionCuenta(
      etiqueta: (j['etiqueta'] ?? 'Libre').toString(),
      descripcion: (j['descripcion'] ?? '').toString(),
      categoriasPermitidas: (j['categorias_permitidas'] as List? ?? [])
          .map((e) => e.toString().toLowerCase())
          .toList(),
      canalesPermitidos: (j['canales_permitidos'] as List? ?? ['todos'])
          .map((e) => e.toString().toLowerCase())
          .toList(),
      maxSellos: j['max_sellos'] is num ? (j['max_sellos'] as num).toInt() : null,
      esDesembolsoAlimentario: j['es_desembolso_alimentario'] == true,
    );
  }
}

class CuentaModel {
  final int id;
  final String nombre;
  final String tipo;
  final int saldo;
  final CondicionCuenta condicion;

  CuentaModel({
    required this.id,
    required this.nombre,
    required this.tipo,
    required this.saldo,
    required this.condicion,
  });

  factory CuentaModel.fromJson(Map<String, dynamic> j) {
    return CuentaModel(
      id: (j['id'] as num).toInt(),
      nombre: (j['nombre'] ?? '').toString(),
      tipo: (j['tipo'] ?? 'libre').toString(),
      saldo: (j['saldo'] as num? ?? 0).toInt(),
      condicion: CondicionCuenta.fromJson(
        Map<String, dynamic>.from(j['condicion'] ?? {}),
      ),
    );
  }

  String? validarGasto({
    required String categoria,
    required String canal,
    int? sellosNegras,
  }) {
    final cat = categoria.trim().toLowerCase();
    final can = canal.trim().toLowerCase();

    if (condicion.categoriasPermitidas.isNotEmpty &&
        !condicion.categoriasPermitidas.contains(cat)) {
      return "La cuenta '$nombre' (${condicion.etiqueta}) solo permite: ${condicion.categoriasPermitidas.join(', ')}.";
    }

    if (!condicion.canalesPermitidos.contains('todos')) {
      if (can.isEmpty || can == 'todos') {
        return "La cuenta '$nombre' exige canal permitido (${condicion.canalesPermitidos.join(', ')}).";
      }
      if (!condicion.canalesPermitidos.contains(can)) {
        return "La cuenta '$nombre' no permite canal '$can' (solo: ${condicion.canalesPermitidos.join(', ')}).";
      }
    }

    if (condicion.maxSellos != null &&
        sellosNegras != null &&
        sellosNegras > condicion.maxSellos!) {
      return "La cuenta '$nombre' admite máximo ${condicion.maxSellos} sello(s) negro(s).";
    }

    return null;
  }
}

class DespensaItem {
  final String ingrediente;
  final double cantidad;
  final String unidad;
  final String ultimaActualizacion;

  DespensaItem({
    required this.ingrediente,
    required this.cantidad,
    required this.unidad,
    required this.ultimaActualizacion,
  });

  factory DespensaItem.fromJson(Map<String, dynamic> j) {
    return DespensaItem(
      ingrediente: (j['ingrediente'] ?? '').toString(),
      cantidad: (j['cantidad'] as num? ?? 0).toDouble(),
      unidad: (j['unidad'] ?? 'g').toString(),
      ultimaActualizacion: (j['ultima_actualizacion'] ?? '').toString(),
    );
  }
}

class ListaCompraItem {
  final String ingrediente;
  final double faltante;
  final String unidad;
  final String compraCaja;
  final int? costoCaja;
  final String canal;

  ListaCompraItem({
    required this.ingrediente,
    required this.faltante,
    required this.unidad,
    required this.compraCaja,
    required this.costoCaja,
    required this.canal,
  });

  factory ListaCompraItem.fromJson(Map<String, dynamic> j) {
    return ListaCompraItem(
      ingrediente: (j['ingrediente'] ?? '').toString(),
      faltante: (j['faltante'] as num? ?? 0).toDouble(),
      unidad: (j['unidad'] ?? 'g').toString(),
      compraCaja: (j['compra_caja'] ?? '').toString(),
      costoCaja: j['costo_caja'] is num ? (j['costo_caja'] as num).toInt() : null,
      canal: (j['canal'] ?? '').toString(),
    );
  }
}

class CatalogoData {
  final String generadoEn;
  final List<CuentaModel> cuentas;
  final List<String> categoriasGasto;
  final List<String> subcategorias;
  final List<String> canales;
  final List<String> ingredientes;
  final List<String> unidades;
  final List<DespensaItem> despensa;
  final Map<String, dynamic>? planSemanal;
  final List<ListaCompraItem> listaCompras;
  final Map<String, dynamic>? calendario;

  CatalogoData({
    required this.generadoEn,
    required this.cuentas,
    required this.categoriasGasto,
    required this.subcategorias,
    required this.canales,
    required this.ingredientes,
    required this.unidades,
    required this.despensa,
    required this.planSemanal,
    required this.listaCompras,
    required this.calendario,
  });

  factory CatalogoData.fromJsonString(String raw) {
    final j = jsonDecode(raw) as Map<String, dynamic>;
    return CatalogoData.fromJson(j);
  }

  factory CatalogoData.fromJson(Map<String, dynamic> j) {
    final cuentas = (j['cuentas'] as List? ?? [])
        .map((e) => CuentaModel.fromJson(Map<String, dynamic>.from(e)))
        .toList();
    final despensa = (j['despensa'] as List? ?? [])
        .map((e) => DespensaItem.fromJson(Map<String, dynamic>.from(e)))
        .toList();
    final lc = j['lista_compras'] as Map<String, dynamic>?;
    final itemsCompra = (lc?['items'] as List? ?? [])
        .map((e) => ListaCompraItem.fromJson(Map<String, dynamic>.from(e)))
        .toList();

    return CatalogoData(
      generadoEn: (j['generado_en'] ?? '').toString(),
      cuentas: cuentas,
      categoriasGasto: (j['categorias_gasto'] as List? ?? ['comida'])
          .map((e) => e.toString())
          .toList(),
      subcategorias: (j['subcategorias'] as List? ?? [])
          .map((e) => e.toString())
          .toList(),
      canales: (j['canales'] as List? ??
              ['supermercado', 'feria', 'carniceria', 'panaderia', 'granel', 'otro'])
          .map((e) => e.toString())
          .toList(),
      ingredientes: (j['ingredientes'] as List? ?? [])
          .map((e) => e.toString())
          .toList(),
      unidades: (j['unidades'] as List? ?? ['kg', 'g', 'L', 'ml', 'unidad'])
          .map((e) => e.toString())
          .toList(),
      despensa: despensa,
      planSemanal: j['plan_semanal'] is Map
          ? Map<String, dynamic>.from(j['plan_semanal'])
          : null,
      listaCompras: itemsCompra,
      calendario: j['calendario'] is Map
          ? Map<String, dynamic>.from(j['calendario'])
          : null,
    );
  }
}

String fmtClp(num value) {
  final neg = value < 0;
  final s = value.abs().round().toString();
  final buf = StringBuffer();
  for (int i = 0; i < s.length; i++) {
    final fromRight = s.length - i;
    if (i > 0 && fromRight % 3 == 0) buf.write('.');
    buf.write(s[i]);
  }
  return '${neg ? "-" : ""}\$${buf.toString()}';
}

String hoyIso() {
  final now = DateTime.now();
  final m = now.month.toString().padLeft(2, '0');
  final d = now.day.toString().padLeft(2, '0');
  return '${now.year}-$m-$d';
}
