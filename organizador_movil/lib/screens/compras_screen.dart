import 'package:flutter/material.dart';
import '../db/app_database.dart';
import '../models/catalogo.dart';

class _ItemCarrito {
  final String ingrediente;
  final double cantidad;
  final String unidad;
  final int precioReal;

  _ItemCarrito({
    required this.ingrediente,
    required this.cantidad,
    required this.unidad,
    required this.precioReal,
  });

  Map<String, dynamic> toJson() => {
        'ingrediente': ingrediente,
        'cantidad': cantidad,
        'unidad': unidad,
        'precio_real': precioReal,
      };
}

class ComprasScreen extends StatefulWidget {
  final CatalogoData? catalogo;
  final VoidCallback onEventoEncolado;

  const ComprasScreen({
    super.key,
    required this.catalogo,
    required this.onEventoEncolado,
  });

  @override
  State<ComprasScreen> createState() => _ComprasScreenState();
}

class _ComprasScreenState extends State<ComprasScreen> {
  final List<_ItemCarrito> _carrito = [];

  int get _totalCarrito => _carrito.fold(0, (acc, it) => acc + it.precioReal);

  Future<void> _abrirDialogoItem({
    String ingInicial = '',
    double cantInicial = 1,
    String unidadInicial = 'kg',
    int? precioSugerido,
  }) async {
    final unidades = widget.catalogo?.unidades ?? ['kg', 'g', 'L', 'ml', 'unidad'];
    final ingCtrl = TextEditingController(text: ingInicial);
    final cantCtrl = TextEditingController(text: cantInicial.toString());
    final precioCtrl = TextEditingController(
      text: precioSugerido != null ? precioSugerido.toString() : '',
    );
    var uSel = unidades.contains(unidadInicial) ? unidadInicial : unidades.first;

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSt) => AlertDialog(
          title: Text(ingInicial.isEmpty ? 'Agregar ítem extra' : ingInicial),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (ingInicial.isEmpty)
                  TextField(
                    controller: ingCtrl,
                    decoration: const InputDecoration(labelText: 'Ingrediente'),
                  ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: cantCtrl,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: const InputDecoration(labelText: 'Cantidad real'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: DropdownButtonFormField<String>(
                        initialValue: uSel,
                        decoration: const InputDecoration(labelText: 'Unidad'),
                        items: unidades
                            .map((u) => DropdownMenuItem(value: u, child: Text(u)))
                            .toList(),
                        onChanged: (v) {
                          if (v != null) setSt(() => uSel = v);
                        },
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: precioCtrl,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Precio real pagado (\$)'),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancelar')),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Al carrito'),
            ),
          ],
        ),
      ),
    );

    if (ok != true) return;
    final ing = ingCtrl.text.trim().toLowerCase();
    final cant = double.tryParse(cantCtrl.text.replaceAll(',', '.')) ?? 0;
    final precio = int.tryParse(precioCtrl.text.replaceAll('.', '').replaceAll('\$', '')) ?? 0;
    if (ing.isEmpty || cant <= 0 || precio <= 0) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Ingresa ingrediente, cantidad > 0 y precio > 0.')),
        );
      }
      return;
    }
    setState(() {
      _carrito.add(_ItemCarrito(
        ingrediente: ing,
        cantidad: cant,
        unidad: uSel,
        precioReal: precio,
      ));
    });
  }

  Future<void> _cerrarBoleta() async {
    final cat = widget.catalogo;
    if (cat == null || cat.cuentas.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Sincroniza primero para cargar tus cuentas.')),
      );
      return;
    }
    if (_carrito.isEmpty) return;

    CuentaModel cuentaSel = cat.cuentas.first;
    final canales = cat.canales.isNotEmpty
        ? cat.canales
        : ['supermercado', 'feria', 'carniceria', 'panaderia', 'granel', 'otro'];
    String canalSel = canales.contains('supermercado') ? 'supermercado' : canales.first;
    final totalCtrl = TextEditingController(text: _totalCarrito.toString());
    final descCtrl = TextEditingController();
    String? errLocal;

    final confirmado = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSt) => AlertDialog(
          title: Text('Cerrar Boleta (${_carrito.length} ítems)'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                DropdownButtonFormField<CuentaModel>(
                  initialValue: cuentaSel,
                  decoration: const InputDecoration(labelText: 'Cuenta'),
                  items: cat.cuentas
                      .map((c) => DropdownMenuItem(
                            value: c,
                            child: Text('${c.nombre} (${fmtClp(c.saldo)})'),
                          ))
                      .toList(),
                  onChanged: (v) {
                    if (v != null) {
                      setSt(() {
                        cuentaSel = v;
                        errLocal = cuentaSel.validarGasto(categoria: 'comida', canal: canalSel);
                      });
                    }
                  },
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: canalSel,
                  decoration: const InputDecoration(labelText: 'Canal de compra'),
                  items: canales
                      .map((c) => DropdownMenuItem(value: c, child: Text(c)))
                      .toList(),
                  onChanged: (v) {
                    if (v != null) {
                      setSt(() {
                        canalSel = v;
                        errLocal = cuentaSel.validarGasto(categoria: 'comida', canal: canalSel);
                      });
                    }
                  },
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: totalCtrl,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Monto total boleta (editable)'),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: descCtrl,
                  decoration: const InputDecoration(labelText: 'Lugar / Descripción (opc.)'),
                ),
                if (errLocal != null) ...[
                  const SizedBox(height: 10),
                  Text(errLocal!, style: const TextStyle(color: Colors.redAccent, fontSize: 13)),
                ],
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancelar')),
            FilledButton(
              onPressed: () {
                final valErr = cuentaSel.validarGasto(categoria: 'comida', canal: canalSel);
                if (valErr != null) {
                  setSt(() => errLocal = valErr);
                  return;
                }
                Navigator.pop(ctx, true);
              },
              child: const Text('Guardar Boleta'),
            ),
          ],
        ),
      ),
    );

    if (confirmado != true) return;
    final montoTotal =
        int.tryParse(totalCtrl.text.replaceAll('.', '').replaceAll('\$', '')) ?? _totalCarrito;
    if (montoTotal <= 0) return;

    await AppDatabase.instance.encolarEvento('compra_boleta', {
      'cuenta_id': cuentaSel.id,
      'canal': canalSel,
      'categoria': 'comida',
      'monto_total': montoTotal,
      'fecha': hoyIso(),
      'descripcion': descCtrl.text.trim(),
      'items': _carrito.map((e) => e.toJson()).toList(),
    });

    setState(() => _carrito.clear());
    widget.onEventoEncolado();
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Boleta por ${fmtClp(montoTotal)} guardada en cola offline.')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final itemsLista = widget.catalogo?.listaCompras ?? [];
    final enCarritoNombres = _carrito.map((e) => e.ingrediente).toSet();

    return Column(
      children: [
        Container(
          color: const Color(0xFF1E293B),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          child: Row(
            children: [
              Expanded(
                child: Text(
                  'Carrito: ${_carrito.length} ítem(s)  •  ${fmtClp(_totalCarrito)}',
                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                ),
              ),
              OutlinedButton.icon(
                onPressed: () => _abrirDialogoItem(),
                icon: const Icon(Icons.add, size: 18),
                label: const Text('Extra'),
              ),
              const SizedBox(width: 8),
              FilledButton(
                onPressed: _carrito.isEmpty ? null : _cerrarBoleta,
                child: const Text('Cerrar Boleta'),
              ),
            ],
          ),
        ),
        if (_carrito.isNotEmpty)
          SizedBox(
            height: 46,
            child: ListView.builder(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              itemCount: _carrito.length,
              itemBuilder: (ctx, idx) {
                final it = _carrito[idx];
                return Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: InputChip(
                    label: Text('${it.ingrediente} (${fmtClp(it.precioReal)})'),
                    onDeleted: () => setState(() => _carrito.removeAt(idx)),
                  ),
                );
              },
            ),
          ),
        Expanded(
          child: itemsLista.isEmpty
              ? const Center(
                  child: Text(
                    'No hay lista de compras descargada.\nUsa "+ Extra" o sincroniza con el PC.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: Colors.white70),
                  ),
                )
              : ListView.separated(
                  padding: const EdgeInsets.all(10),
                  itemCount: itemsLista.length,
                  separatorBuilder: (_, __) => const Divider(height: 1),
                  itemBuilder: (ctx, idx) {
                    final it = itemsLista[idx];
                    final yaEnCarrito = enCarritoNombres.contains(it.ingrediente.toLowerCase());
                    return ListTile(
                      leading: Icon(
                        yaEnCarrito ? Icons.check_circle : Icons.shopping_cart_outlined,
                        color: yaEnCarrito ? Colors.greenAccent : Colors.white70,
                      ),
                      title: Text(it.ingrediente),
                      subtitle: Text(
                        'Faltante: ${it.faltante} ${it.unidad}  •  ${it.compraCaja} (${it.canal})',
                        style: const TextStyle(fontSize: 12, color: Colors.white60),
                      ),
                      trailing: Text(
                        it.costoCaja != null ? fmtClp(it.costoCaja!) : 'Sin precio',
                        style: const TextStyle(fontWeight: FontWeight.w600),
                      ),
                      onTap: () => _abrirDialogoItem(
                        ingInicial: it.ingrediente,
                        cantInicial: it.faltante,
                        unidadInicial: it.unidad,
                        precioSugerido: it.costoCaja,
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }
}
