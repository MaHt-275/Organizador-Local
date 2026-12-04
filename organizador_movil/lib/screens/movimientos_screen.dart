import 'package:flutter/material.dart';
import '../db/app_database.dart';
import '../models/catalogo.dart';

class MovimientosScreen extends StatefulWidget {
  final CatalogoData? catalogo;
  final VoidCallback onEventoEncolado;

  const MovimientosScreen({
    super.key,
    required this.catalogo,
    required this.onEventoEncolado,
  });

  @override
  State<MovimientosScreen> createState() => _MovimientosScreenState();
}

class _MovimientosScreenState extends State<MovimientosScreen> {
  String _modo = 'gasto';
  CuentaModel? _cuentaSel;
  CuentaModel? _cuentaDestinoSel;
  String _catSel = 'comida';
  String _canalSel = 'supermercado';
  int _sellosSel = 0;

  final _montoCtrl = TextEditingController();
  final _descCtrl = TextEditingController();
  final _subcatCtrl = TextEditingController();

  @override
  void didUpdateWidget(covariant MovimientosScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    _asegurarSelecciones();
  }

  void _asegurarSelecciones() {
    final cuentas = widget.catalogo?.cuentas ?? [];
    if (cuentas.isEmpty) return;
    if (_cuentaSel == null || !cuentas.any((c) => c.id == _cuentaSel!.id)) {
      _cuentaSel = cuentas.first;
    } else {
      _cuentaSel = cuentas.firstWhere((c) => c.id == _cuentaSel!.id);
    }
    if (_cuentaDestinoSel == null || !cuentas.any((c) => c.id == _cuentaDestinoSel!.id)) {
      _cuentaDestinoSel = cuentas.length > 1 ? cuentas[1] : cuentas.first;
    } else {
      _cuentaDestinoSel = cuentas.firstWhere((c) => c.id == _cuentaDestinoSel!.id);
    }
  }

  Future<void> _guardar() async {
    final cuentas = widget.catalogo?.cuentas ?? [];
    if (cuentas.isEmpty || _cuentaSel == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Sincroniza primero para cargar tus cuentas.')),
      );
      return;
    }
    final monto = int.tryParse(_montoCtrl.text.replaceAll('.', '').replaceAll('\$', '').trim()) ?? 0;
    if (monto <= 0) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Ingresa un monto mayor a 0.')),
      );
      return;
    }

    if (_modo == 'gasto') {
      final err = _cuentaSel!.validarGasto(
        categoria: _catSel,
        canal: _canalSel,
        sellosNegras: _cuentaSel!.condicion.maxSellos != null ? _sellosSel : null,
      );
      if (err != null) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(err), backgroundColor: Colors.red.shade800),
        );
        return;
      }
      await AppDatabase.instance.encolarEvento('gasto', {
        'cuenta_id': _cuentaSel!.id,
        'categoria': _catSel,
        'monto': monto,
        'canal': _canalSel,
        'subcategoria': _subcatCtrl.text.trim(),
        'etiquetas': 'movil',
        'descripcion': _descCtrl.text.trim(),
        'fecha': hoyIso(),
        'sellos_negras': _sellosSel,
      });
    } else if (_modo == 'ingreso') {
      await AppDatabase.instance.encolarEvento('ingreso', {
        'cuenta_id': _cuentaSel!.id,
        'monto': monto,
        'categoria': _catSel,
        'descripcion': _descCtrl.text.trim(),
        'fecha': hoyIso(),
      });
    } else {
      if (_cuentaDestinoSel == null || _cuentaSel!.id == _cuentaDestinoSel!.id) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('La cuenta origen y destino deben ser distintas.')),
        );
        return;
      }
      await AppDatabase.instance.encolarEvento('transferencia', {
        'cuenta_origen_id': _cuentaSel!.id,
        'cuenta_destino_id': _cuentaDestinoSel!.id,
        'monto': monto,
        'fecha': hoyIso(),
        'descripcion': _descCtrl.text.trim(),
      });
    }

    _montoCtrl.clear();
    _descCtrl.clear();
    _subcatCtrl.clear();
    widget.onEventoEncolado();
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('${_modo.toUpperCase()} por ${fmtClp(monto)} guardado en cola offline.')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    _asegurarSelecciones();
    final cat = widget.catalogo;
    final cuentas = cat?.cuentas ?? [];

    if (cuentas.isEmpty) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Text(
            'No hay cuentas cargadas todavía.\nVe a Sincronizar para descargar tu catálogo desde el PC.',
            textAlign: TextAlign.center,
            style: TextStyle(color: Colors.white70),
          ),
        ),
      );
    }

    List<String> catsDisponibles;
    if (_modo == 'ingreso') {
      catsDisponibles = const ['abono', 'sueldo', 'mesada', 'venta', 'regalo', 'reembolso', 'otros'];
    } else {
      final perm = _cuentaSel?.condicion.categoriasPermitidas ?? [];
      catsDisponibles = perm.isNotEmpty
          ? perm
          : (cat?.categoriasGasto.isNotEmpty == true ? cat!.categoriasGasto : ['comida', 'otros']);
    }
    if (!catsDisponibles.contains(_catSel)) _catSel = catsDisponibles.first;

    final permCanales = _cuentaSel?.condicion.canalesPermitidos ?? ['todos'];
    final canalesBase = cat?.canales ?? ['supermercado', 'feria', 'carniceria', 'panaderia', 'granel', 'otro'];
    final canalesDisponibles = permCanales.contains('todos') ? canalesBase : permCanales;
    if (!canalesDisponibles.contains(_canalSel)) _canalSel = canalesDisponibles.first;

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        SegmentedButton<String>(
          segments: const [
            ButtonSegment(value: 'gasto', label: Text('Gasto'), icon: Icon(Icons.remove_circle_outline)),
            ButtonSegment(value: 'ingreso', label: Text('Ingreso'), icon: Icon(Icons.add_circle_outline)),
            ButtonSegment(value: 'transferencia', label: Text('Transferir'), icon: Icon(Icons.swap_horiz)),
          ],
          selected: {_modo},
          onSelectionChanged: (s) => setState(() => _modo = s.first),
        ),
        const SizedBox(height: 16),
        DropdownButtonFormField<CuentaModel>(
          initialValue: _cuentaSel,
          decoration: InputDecoration(
            labelText: _modo == 'transferencia' ? 'Cuenta origen (-)' : 'Cuenta',
          ),
          items: cuentas
              .map((c) => DropdownMenuItem(
                    value: c,
                    child: Text('${c.nombre} (${fmtClp(c.saldo)})'),
                  ))
              .toList(),
          onChanged: (v) => setState(() => _cuentaSel = v),
        ),
        if (_modo == 'gasto' && _cuentaSel != null) ...[
          const SizedBox(height: 6),
          Text(
            'Regla: ${_cuentaSel!.condicion.etiqueta}',
            style: const TextStyle(fontSize: 12, color: Colors.lightBlueAccent),
          ),
        ],
        if (_modo == 'transferencia') ...[
          const SizedBox(height: 12),
          DropdownButtonFormField<CuentaModel>(
            initialValue: _cuentaDestinoSel,
            decoration: const InputDecoration(labelText: 'Cuenta destino (+)'),
            items: cuentas
                .map((c) => DropdownMenuItem(
                      value: c,
                      child: Text('${c.nombre} (${fmtClp(c.saldo)})'),
                    ))
                .toList(),
            onChanged: (v) => setState(() => _cuentaDestinoSel = v),
          ),
        ],
        const SizedBox(height: 12),
        TextField(
          controller: _montoCtrl,
          keyboardType: TextInputType.number,
          decoration: const InputDecoration(labelText: 'Monto (\$)'),
        ),
        if (_modo != 'transferencia') ...[
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: _catSel,
            decoration: const InputDecoration(labelText: 'Categoría'),
            items: catsDisponibles
                .map((c) => DropdownMenuItem(value: c, child: Text(c)))
                .toList(),
            onChanged: (v) {
              if (v != null) setState(() => _catSel = v);
            },
          ),
        ],
        if (_modo == 'gasto') ...[
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: _canalSel,
            decoration: const InputDecoration(labelText: 'Canal'),
            items: canalesDisponibles
                .map((c) => DropdownMenuItem(value: c, child: Text(c)))
                .toList(),
            onChanged: (v) {
              if (v != null) setState(() => _canalSel = v);
            },
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _subcatCtrl,
            decoration: const InputDecoration(labelText: 'Subcategoría (opcional)'),
          ),
          if (_cuentaSel?.condicion.maxSellos != null) ...[
            const SizedBox(height: 12),
            DropdownButtonFormField<int>(
              initialValue: _sellosSel,
              decoration: InputDecoration(
                labelText: 'Sellos negros (máx. ${_cuentaSel!.condicion.maxSellos})',
              ),
              items: const [0, 1, 2, 3, 4]
                  .map((n) => DropdownMenuItem(value: n, child: Text('$n sello(s)')))
                  .toList(),
              onChanged: (v) {
                if (v != null) setState(() => _sellosSel = v);
              },
            ),
          ],
        ],
        const SizedBox(height: 12),
        TextField(
          controller: _descCtrl,
          decoration: const InputDecoration(labelText: 'Descripción / Detalle'),
        ),
        const SizedBox(height: 20),
        FilledButton.icon(
          onPressed: _guardar,
          icon: const Icon(Icons.save),
          label: Text(
            _modo == 'gasto'
                ? 'Guardar Gasto Offline'
                : _modo == 'ingreso'
                    ? 'Guardar Ingreso Offline'
                    : 'Guardar Transferencia Offline',
          ),
        ),
      ],
    );
  }
}
