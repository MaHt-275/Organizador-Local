import 'package:flutter/material.dart';
import '../db/app_database.dart';
import '../models/catalogo.dart';

class DespensaScreen extends StatefulWidget {
  final CatalogoData? catalogo;
  final VoidCallback onEventoEncolado;

  const DespensaScreen({
    super.key,
    required this.catalogo,
    required this.onEventoEncolado,
  });

  @override
  State<DespensaScreen> createState() => _DespensaScreenState();
}

class _DespensaScreenState extends State<DespensaScreen> {
  String _filtro = '';

  Future<void> _abrirDialogoAjuste({DespensaItem? item}) async {
    final unidades = widget.catalogo?.unidades ?? ['kg', 'g', 'L', 'ml', 'unidad'];
    final ingredientesConocidos = widget.catalogo?.ingredientes ?? [];
    String ingTexto = item?.ingrediente ?? '';
    String modo = 'delta';
    String uSel = item != null && unidades.contains(item.unidad) ? item.unidad : unidades.first;
    final cantCtrl = TextEditingController(text: item != null ? item.cantidad.toString() : '');

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSt) => AlertDialog(
          title: Text(item == null ? 'Agregar / Ajustar Stock' : item.ingrediente),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (item == null)
                  Autocomplete<String>(
                    optionsBuilder: (val) {
                      final q = val.text.trim().toLowerCase();
                      if (q.isEmpty) return const Iterable<String>.empty();
                      return ingredientesConocidos.where((x) => x.toLowerCase().contains(q)).take(8);
                    },
                    onSelected: (sel) => ingTexto = sel,
                    fieldViewBuilder: (ctx, ctrl, focus, onSub) {
                      ctrl.addListener(() => ingTexto = ctrl.text);
                      return TextField(
                        controller: ctrl,
                        focusNode: focus,
                        decoration: const InputDecoration(labelText: 'Ingrediente'),
                      );
                    },
                  ),
                const SizedBox(height: 10),
                SegmentedButton<String>(
                  segments: const [
                    ButtonSegment(value: 'delta', label: Text('Sumar/Restar')),
                    ButtonSegment(value: 'fijar', label: Text('Fijar exacto')),
                  ],
                  selected: {modo},
                  onSelectionChanged: (s) => setSt(() => modo = s.first),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: cantCtrl,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                          signed: true,
                        ),
                        decoration: InputDecoration(
                          labelText: modo == 'delta' ? 'Delta (ej. 1 o -200)' : 'Cantidad exacta',
                        ),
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
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancelar')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Guardar')),
          ],
        ),
      ),
    );

    if (ok != true) return;
    final ing = ingTexto.trim().toLowerCase();
    final cant = double.tryParse(cantCtrl.text.replaceAll(',', '.').trim());
    if (ing.isEmpty || cant == null) return;

    if (modo == 'delta') {
      if (cant == 0) return;
      await AppDatabase.instance.encolarEvento('despensa_delta', {
        'ingrediente': ing,
        'delta': cant,
        'unidad': uSel,
      });
    } else {
      if (cant < 0) return;
      await AppDatabase.instance.encolarEvento('despensa_fijar', {
        'ingrediente': ing,
        'cantidad': cant,
        'unidad': uSel,
        'timestamp': DateTime.now().toIso8601String(),
      });
    }

    widget.onEventoEncolado();
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Ajuste de "$ing" guardado en cola offline.')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final lista = (widget.catalogo?.despensa ?? [])
        .where((d) => _filtro.isEmpty || d.ingrediente.toLowerCase().contains(_filtro))
        .toList();

    return Scaffold(
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(10),
            child: TextField(
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.search),
                hintText: 'Buscar en despensa...',
                border: OutlineInputBorder(),
                isDense: true,
              ),
              onChanged: (v) => setState(() => _filtro = v.trim().toLowerCase()),
            ),
          ),
          Expanded(
            child: lista.isEmpty
                ? const Center(
                    child: Text(
                      'Sin ítems en despensa.\nSincroniza con el PC o usa el botón +.',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: Colors.white70),
                    ),
                  )
                : ListView.separated(
                    itemCount: lista.length,
                    separatorBuilder: (_, __) => const Divider(height: 1),
                    itemBuilder: (ctx, idx) {
                      final it = lista[idx];
                      return ListTile(
                        title: Text(it.ingrediente),
                        subtitle: Text(
                          'Act: ${it.ultimaActualizacion.length >= 10 ? it.ultimaActualizacion.substring(0, 10) : it.ultimaActualizacion}',
                          style: const TextStyle(fontSize: 12, color: Colors.white54),
                        ),
                        trailing: Text(
                          '${it.cantidad} ${it.unidad}',
                          style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                        ),
                        onTap: () => _abrirDialogoAjuste(item: it),
                      );
                    },
                  ),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton(
        onPressed: () => _abrirDialogoAjuste(),
        child: const Icon(Icons.add),
      ),
    );
  }
}
