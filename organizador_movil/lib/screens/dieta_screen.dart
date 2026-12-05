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

  List<String> _parsearPasos(String raw) {
    final limpio = raw.trim();
    if (limpio.isEmpty) return [];

    // Si ya trae saltos de línea, usar cada línea como paso.
    // Si es un párrafo único, dividir por punto o punto y coma.
    final partes = limpio.contains('\n')
        ? limpio.split('\n')
        : limpio.split(RegExp(r'(?<=[.;])\s+'));

    final pasos = <String>[];
    for (final p in partes) {
      final sinPrefijo = p
          .trim()
          .replaceFirst(RegExp(r'^(\d+[\.\)\-]\s*|[-•*]\s*)'), '')
          .trim();
      if (sinPrefijo.isNotEmpty) {
        pasos.add(sinPrefijo);
      }
    }
    return pasos;
  }

  void _abrirDetalleReceta({
    required String tipo,
    required Map<String, dynamic> rec,
    required bool hecha,
    required int diaIdx,
    required int? planId,
  }) {
    final ings = (rec['ingredientes'] as List? ?? [])
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
    final pasos = _parsearPasos((rec['pasos'] ?? '').toString());
    final energia = (rec['energia'] ?? 'normal').toString().toLowerCase();
    final marcados = <int>{};

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      backgroundColor: const Color(0xFF1A1A1A),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) {
        return StatefulBuilder(
          builder: (ctx, setModalState) {
            return DraggableScrollableSheet(
              initialChildSize: 0.78,
              minChildSize: 0.5,
              maxChildSize: 0.95,
              expand: false,
              builder: (ctx, scrollCtrl) {
                return Column(
                  children: [
                    const SizedBox(height: 10),
                    Container(
                      width: 40,
                      height: 4,
                      decoration: BoxDecoration(
                        color: Colors.white24,
                        borderRadius: BorderRadius.circular(2),
                      ),
                    ),
                    Expanded(
                      child: ListView(
                        controller: scrollCtrl,
                        padding: const EdgeInsets.fromLTRB(18, 14, 18, 24),
                        children: [
                          Row(
                            children: [
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                decoration: BoxDecoration(
                                  color: hecha ? Colors.green.shade800 : Colors.blue.shade800,
                                  borderRadius: BorderRadius.circular(6),
                                ),
                                child: Text(
                                  tipo.toUpperCase(),
                                  style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold),
                                ),
                              ),
                              const SizedBox(width: 8),
                              if (energia == 'baja')
                                Container(
                                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                  decoration: BoxDecoration(
                                    color: Colors.teal.shade900,
                                    borderRadius: BorderRadius.circular(6),
                                  ),
                                  child: const Text(
                                    'Baja energía',
                                    style: TextStyle(fontSize: 11, color: Colors.tealAccent),
                                  ),
                                ),
                              const Spacer(),
                              IconButton(
                                icon: const Icon(Icons.close),
                                onPressed: () => Navigator.of(ctx).pop(),
                              ),
                            ],
                          ),
                          const SizedBox(height: 6),
                          Text(
                            (rec['nombre'] ?? '').toString(),
                            style: const TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
                          ),
                          const SizedBox(height: 8),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                            decoration: BoxDecoration(
                              color: Colors.white10,
                              borderRadius: BorderRadius.circular(10),
                            ),
                            child: Text(
                              '${rec['kcal'] ?? 0} kcal   •   Prot: ${rec['proteina_g'] ?? 0}g   •   Carb: ${rec['carbo_g'] ?? 0}g   •   Grasa: ${rec['grasa_g'] ?? 0}g',
                              style: const TextStyle(color: Colors.amberAccent, fontSize: 13),
                            ),
                          ),
                          const SizedBox(height: 18),
                          const Text(
                            'Ingredientes',
                            style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                          ),
                          const SizedBox(height: 6),
                          if (ings.isEmpty)
                            const Text('Sin ingredientes registrados.', style: TextStyle(color: Colors.white60))
                          else
                            ...ings.asMap().entries.map((e) {
                              final idx = e.key;
                              final im = e.value;
                              final ok = marcados.contains(idx);
                              return InkWell(
                                borderRadius: BorderRadius.circular(8),
                                onTap: () {
                                  setModalState(() {
                                    if (ok) {
                                      marcados.remove(idx);
                                    } else {
                                      marcados.add(idx);
                                    }
                                  });
                                },
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(vertical: 5),
                                  child: Row(
                                    children: [
                                      Icon(
                                        ok ? Icons.check_box : Icons.check_box_outline_blank,
                                        size: 20,
                                        color: ok ? Colors.greenAccent : Colors.white54,
                                      ),
                                      const SizedBox(width: 10),
                                      Expanded(
                                        child: Text(
                                          '${im['ingrediente']} — ${im['cantidad']} ${im['unidad']}',
                                          style: TextStyle(
                                            fontSize: 14,
                                            color: ok ? Colors.white38 : Colors.white,
                                            decoration: ok ? TextDecoration.lineThrough : null,
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              );
                            }),
                          const SizedBox(height: 20),
                          const Text(
                            'Preparación paso a paso',
                            style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                          ),
                          const SizedBox(height: 8),
                          if (pasos.isEmpty)
                            const Text(
                              'Esta receta aún no tiene pasos detallados.',
                              style: TextStyle(color: Colors.white60),
                            )
                          else
                            ...pasos.asMap().entries.map((e) {
                              final numPaso = e.key + 1;
                              final texto = e.value;
                              return Container(
                                margin: const EdgeInsets.only(bottom: 10),
                                padding: const EdgeInsets.all(12),
                                decoration: BoxDecoration(
                                  color: Colors.white.withValues(alpha: 0.05),
                                  borderRadius: BorderRadius.circular(10),
                                ),
                                child: Row(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    CircleAvatar(
                                      radius: 12,
                                      backgroundColor: Colors.blue.shade700,
                                      child: Text(
                                        '$numPaso',
                                        style: const TextStyle(
                                          fontSize: 12,
                                          fontWeight: FontWeight.bold,
                                          color: Colors.white,
                                        ),
                                      ),
                                    ),
                                    const SizedBox(width: 12),
                                    Expanded(
                                      child: Text(
                                        texto,
                                        style: const TextStyle(fontSize: 14, height: 1.4, color: Colors.white),
                                      ),
                                    ),
                                  ],
                                ),
                              );
                            }),
                        ],
                      ),
                    ),
                    Padding(
                      padding: const EdgeInsets.fromLTRB(18, 8, 18, 14),
                      child: SizedBox(
                        width: double.infinity,
                        child: FilledButton.icon(
                          onPressed: hecha
                              ? null
                              : () async {
                                  await _marcarListo(diaIdx, tipo, planId);
                                  if (ctx.mounted) Navigator.of(ctx).pop();
                                },
                          icon: Icon(hecha ? Icons.check_circle : Icons.check),
                          label: Text(hecha ? 'Comida ya marcada como hecha' : 'Marcar como hecha'),
                        ),
                      ),
                    ),
                  ],
                );
              },
            );
          },
        );
      },
    );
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
                clipBehavior: Clip.antiAlias,
                child: InkWell(
                  onTap: () => _abrirDetalleReceta(
                    tipo: tipo,
                    rec: rec,
                    hecha: hecha,
                    diaIdx: _diaSeleccionado,
                    planId: planId,
                  ),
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
                            const Icon(Icons.chevron_right, color: Colors.white38),
                          ],
                        ),
                        const SizedBox(height: 6),
                        Text(
                          '${rec['kcal'] ?? 0} kcal  |  P:${rec['proteina_g'] ?? 0}g  C:${rec['carbo_g'] ?? 0}g  G:${rec['grasa_g'] ?? 0}g',
                          style: const TextStyle(color: Colors.white70, fontSize: 13),
                        ),
                        const SizedBox(height: 8),
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                '${ings.length} ingrediente(s) • Toca para ver paso a paso',
                                style: const TextStyle(fontSize: 12, color: Colors.lightBlueAccent),
                              ),
                            ),
                            FilledButton.icon(
                              onPressed: hecha ? null : () => _marcarListo(_diaSeleccionado, tipo, planId),
                              icon: Icon(hecha ? Icons.check_circle : Icons.check, size: 18),
                              label: Text(hecha ? 'Hecha' : 'Listo'),
                            ),
                          ],
                        ),
                      ],
                    ),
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