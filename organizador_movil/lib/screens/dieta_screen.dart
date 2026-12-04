import 'package:flutter/material.dart';
import '../db/app_database.dart';
import '../models/catalogo.dart';

class DietaScreen extends StatefulWidget {
  final CatalogoData? catalogo;
  final VoidCallback onEventoEncolado;

  const DietaScreen({
    super.key,
    required this.catalogo,
    required this.onEventoEncolado,
  });

  @override
  State<DietaScreen> createState() => _DietaScreenState();
}

class _DietaScreenState extends State<DietaScreen> {
  final Set<String> _hechasLocal = {};
  int _diaSeleccionado = 0;

  @override
  void initState() {
    super.initState();
    _cargarHechasEnOutbox();
  }

  Future<void> _cargarHechasEnOutbox() async {
    final pendientes = await AppDatabase.instance.listarOutbox(soloNoEnviados: true);
    final set = <String>{};
    for (final ev in pendientes) {
      if (ev.tipo == 'comida_cumplida') {
        final d = ev.payload['dia_idx'];
        final c = (ev.payload['comida'] ?? '').toString().toLowerCase();
        set.add('$d:$c');
      }
    }
    if (mounted) setState(() => _hechasLocal.addAll(set));
  }

  Future<void> _marcarListo(int diaIdx, String comida, int? planId) async {
    final key = '$diaIdx:${comida.toLowerCase()}';
    if (_hechasLocal.contains(key)) return;
    await AppDatabase.instance.encolarEvento('comida_cumplida', {
      'dia_idx': diaIdx,
      'comida': comida.toLowerCase(),
      if (planId != null) 'plan_id': planId,
    });
    setState(() => _hechasLocal.add(key));
    widget.onEventoEncolado();
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Marcado "$comida" (día ${diaIdx + 1}) en cola offline.')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final cat = widget.catalogo;
    if (cat == null || cat.planSemanal == null) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Text(
            'Aún no hay plan descargado.\nVe a la pestaña Sincronizar, escanea el QR del PC y toca "Sincronizar ahora".',
            textAlign: TextAlign.center,
            style: TextStyle(color: Colors.white70, fontSize: 15),
          ),
        ),
      );
    }

    final planWrapper = cat.planSemanal!;
    final planId = (planWrapper['id'] as num?)?.toInt();
    final plan = Map<String, dynamic>.from(planWrapper['plan'] ?? {});
    final dias = (plan['dias'] as List? ?? []);
    if (dias.isEmpty) {
      return const Center(child: Text('El plan semanal no tiene días cargados.'));
    }

    final calDias = (cat.calendario?['dias'] as List? ?? []);
    if (_diaSeleccionado >= dias.length) _diaSeleccionado = 0;

    final diaObj = Map<String, dynamic>.from(dias[_diaSeleccionado]);
    final comidasMap = Map<String, dynamic>.from(diaObj['comidas'] ?? {});

    final estadosCal = <String, String>{};
    if (_diaSeleccionado < calDias.length) {
      final cd = Map<String, dynamic>.from(calDias[_diaSeleccionado]);
      for (final c in (cd['comidas'] as List? ?? [])) {
        final cm = Map<String, dynamic>.from(c);
        estadosCal[(cm['tipo'] ?? '').toString().toLowerCase()] =
            (cm['estado'] ?? 'pendiente').toString();
      }
    }

    return Column(
      children: [
        SizedBox(
          height: 54,
          child: ListView.builder(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            itemCount: dias.length,
            itemBuilder: (ctx, idx) {
              final d = Map<String, dynamic>.from(dias[idx]);
              final label = (d['dia'] ?? 'Día ${idx + 1}').toString();
              final selected = idx == _diaSeleccionado;
              return Padding(
                padding: const EdgeInsets.only(right: 8),
                child: ChoiceChip(
                  label: Text(label),
                  selected: selected,
                  onSelected: (_) => setState(() => _diaSeleccionado = idx),
                ),
              );
            },
          ),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
          child: Row(
            children: [
              Expanded(
                child: Text(
                  '${diaObj['kcal_total'] ?? 0} kcal  |  P:${diaObj['proteina_total_g'] ?? 0}g  C:${diaObj['carbo_total_g'] ?? 0}g  G:${diaObj['grasa_total_g'] ?? 0}g',
                  style: const TextStyle(color: Colors.amberAccent, fontWeight: FontWeight.w600),
                ),
              ),
              if (diaObj['factor_porcion'] != null && diaObj['factor_porcion'] != 1.0)
                Text(
                  'x${diaObj['factor_porcion']}',
                  style: const TextStyle(color: Colors.lightBlueAccent),
                ),
            ],
          ),
        ),
        const Divider(height: 12),
        Expanded(
          child: ListView(
            padding: const EdgeInsets.all(12),
            children: comidasMap.entries.map((entry) {
              final tipo = entry.key;
              final rec = Map<String, dynamic>.from(entry.value);
              final key = '$_diaSeleccionado:${tipo.toLowerCase()}';
              final estadoPc = estadosCal[tipo.toLowerCase()] ?? 'pendiente';
              final hecha = estadoPc == 'hecha' || _hechasLocal.contains(key);
              final ings = (rec['ingredientes'] as List? ?? []);

              return Card(
                margin: const EdgeInsets.only(bottom: 12),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                            decoration: BoxDecoration(
                              color: hecha ? Colors.green.shade800 : Colors.blueGrey.shade800,
                              borderRadius: BorderRadius.circular(6),
                            ),
                            child: Text(
                              tipo.toUpperCase(),
                              style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              (rec['nombre'] ?? '').toString(),
                              style: TextStyle(
                                fontSize: 16,
                                fontWeight: FontWeight.bold,
                                decoration: hecha ? TextDecoration.lineThrough : null,
                                color: hecha ? Colors.white54 : Colors.white,
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 6),
                      Text(
                        '${rec['kcal'] ?? 0} kcal  |  P:${rec['proteina_g'] ?? 0}g  C:${rec['carbo_g'] ?? 0}g  G:${rec['grasa_g'] ?? 0}g',
                        style: const TextStyle(color: Colors.white70, fontSize: 13),
                      ),
                      const SizedBox(height: 8),
                      const Text('Ingredientes:', style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
                      const SizedBox(height: 2),
                      ...ings.map((i) {
                        final im = Map<String, dynamic>.from(i);
                        return Text(
                          '• ${im['ingrediente']}: ${im['cantidad']} ${im['unidad']}',
                          style: const TextStyle(fontSize: 13, color: Colors.white70),
                        );
                      }),
                      if ((rec['pasos'] ?? '').toString().isNotEmpty) ...[
                        const SizedBox(height: 8),
                        Text(
                          'Preparación: ${rec['pasos']}',
                          style: const TextStyle(fontSize: 13, color: Colors.white60),
                        ),
                      ],
                      const SizedBox(height: 10),
                      Align(
                        alignment: Alignment.centerRight,
                        child: FilledButton.icon(
                          onPressed: hecha ? null : () => _marcarListo(_diaSeleccionado, tipo, planId),
                          icon: Icon(hecha ? Icons.check_circle : Icons.check),
                          label: Text(hecha ? 'Hecha' : 'Listo'),
                        ),
                      ),
                    ],
                  ),
                ),
              );
            }).toList(),
          ),
        ),
      ],
    );
  }
}
