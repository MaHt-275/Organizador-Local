import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import '../db/app_database.dart';
import '../services/sync_service.dart';

class SyncScreen extends StatefulWidget {
  final VoidCallback onSyncCompletada;

  const SyncScreen({super.key, required this.onSyncCompletada});

  @override
  State<SyncScreen> createState() => _SyncScreenState();
}

class _SyncScreenState extends State<SyncScreen> {
  final _payloadCtrl = TextEditingController();
  String _ultimaSync = '';
  bool _sincronizando = false;
  List<OutboxEvent> _outbox = [];

  @override
  void initState() {
    super.initState();
    _cargar();
  }

  Future<void> _cargar() async {
    final cfg = await AppDatabase.instance.obtenerConfig();
    final events = await AppDatabase.instance.listarOutbox();
    if (!mounted) return;
    setState(() {
      if (cfg.url.isNotEmpty && cfg.token.isNotEmpty) {
        _payloadCtrl.text = '${cfg.url}|${cfg.token}';
      }
      _ultimaSync = cfg.ultimaSync;
      _outbox = events;
    });
  }

  Future<bool> _guardarDesdePayload(String raw) async {
    final partes = raw.trim().split('|');
    if (partes.length != 2 || partes[0].trim().isEmpty || partes[1].trim().isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Formato inválido. Debe ser URL|TOKEN (ej. http://10.x.x.x:8765|abcd1234).')),
      );
      return false;
    }
    await AppDatabase.instance.guardarConfig(url: partes[0], token: partes[1]);
    _payloadCtrl.text = '${partes[0].trim()}|${partes[1].trim()}';
    return true;
  }

  Future<void> _escanearQr() async {
    final scanned = await Navigator.of(context).push<String>(
      MaterialPageRoute(builder: (_) => const _QrScannerPage()),
    );
    if (scanned == null || scanned.trim().isEmpty) return;
    final ok = await _guardarDesdePayload(scanned);
    if (ok && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('QR leído y guardado. Ya puedes sincronizar.')),
      );
      await _cargar();
    }
  }

  Future<void> _probarPing() async {
    if (!await _guardarDesdePayload(_payloadCtrl.text)) return;
    final cfg = await AppDatabase.instance.obtenerConfig();
    try {
      final ok = await SyncService.instance.probarPing(cfg.url);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(ok ? 'Conexión OK con el PC (/api/ping).' : 'El PC no respondió OK.'),
          backgroundColor: ok ? Colors.green.shade800 : Colors.red.shade800,
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Error de red: $e'), backgroundColor: Colors.red.shade800),
      );
    }
  }

  Future<void> _sincronizar() async {
    if (!await _guardarDesdePayload(_payloadCtrl.text)) return;
    setState(() => _sincronizando = true);
    try {
      final res = await SyncService.instance.sincronizarTodo();
      await _cargar();
      widget.onSyncCompletada();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(res.mensaje),
          backgroundColor: res.errores > 0 ? Colors.orange.shade900 : Colors.green.shade800,
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Error al sincronizar: $e'), backgroundColor: Colors.red.shade800),
      );
    } finally {
      if (mounted) setState(() => _sincronizando = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final pendientes = _outbox.where((e) => e.estado != 'enviado').toList();

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text('Emparejamiento con PC', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
                const SizedBox(height: 10),
                TextField(
                  controller: _payloadCtrl,
                  decoration: const InputDecoration(
                    labelText: 'URL|TOKEN',
                    hintText: 'http://10.173.120.171:8765|7f4970cf',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: _escanearQr,
                        icon: const Icon(Icons.qr_code_scanner),
                        label: const Text('Escanear QR'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: _probarPing,
                        icon: const Icon(Icons.wifi_tethering),
                        label: const Text('Probar Ping'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                FilledButton.icon(
                  onPressed: _sincronizando ? null : _sincronizar,
                  icon: _sincronizando
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.sync),
                  label: Text(_sincronizando ? 'Sincronizando...' : 'Sincronizar ahora'),
                ),
                if (_ultimaSync.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text(
                    'Última sync: ${_ultimaSync.replaceFirst('T', ' ').substring(0, _ultimaSync.length >= 19 ? 19 : _ultimaSync.length)}',
                    style: const TextStyle(fontSize: 12, color: Colors.white60),
                  ),
                ],
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: Text(
                'Cola local (Outbox): ${pendientes.length} pendiente(s) / ${_outbox.length} total',
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
            ),
            TextButton(
              onPressed: () async {
                await AppDatabase.instance.limpiarEnviados();
                await _cargar();
                widget.onSyncCompletada();
              },
              child: const Text('Limpiar enviados'),
            ),
          ],
        ),
        const SizedBox(height: 6),
        if (_outbox.isEmpty)
          const Padding(
            padding: EdgeInsets.all(20),
            child: Center(
              child: Text('No hay eventos en cola.', style: TextStyle(color: Colors.white54)),
            ),
          )
        else
          ..._outbox.map((ev) {
            final color = ev.estado == 'enviado'
                ? Colors.greenAccent
                : ev.estado == 'error'
                    ? Colors.redAccent
                    : Colors.amberAccent;
            return Card(
              child: ListTile(
                leading: Icon(
                  ev.estado == 'enviado'
                      ? Icons.cloud_done
                      : ev.estado == 'error'
                          ? Icons.error_outline
                          : Icons.schedule,
                  color: color,
                ),
                title: Text('${ev.tipo}  •  ${ev.estado.toUpperCase()}'),
                subtitle: Text(
                  ev.estado == 'error' ? 'ERROR: ${ev.ultimoError}' : ev.payload.toString(),
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12,
                    color: ev.estado == 'error' ? Colors.redAccent : Colors.white60,
                  ),
                ),
                trailing: IconButton(
                  icon: const Icon(Icons.delete_outline, color: Colors.white54),
                  onPressed: () async {
                    await AppDatabase.instance.eliminarEvento(ev.syncId);
                    await _cargar();
                    widget.onSyncCompletada();
                  },
                ),
              ),
            );
          }),
      ],
    );
  }
}

class _QrScannerPage extends StatefulWidget {
  const _QrScannerPage();

  @override
  State<_QrScannerPage> createState() => _QrScannerPageState();
}

class _QrScannerPageState extends State<_QrScannerPage> {
  bool _detectado = false;
  late final MobileScannerController _controller;

  @override
  void initState() {
    super.initState();
    _controller = MobileScannerController(
      facing: CameraFacing.back,
      formats: [BarcodeFormat.qrCode],
    );
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Escanear QR del PC'),
        actions: [
          IconButton(
            icon: const Icon(Icons.flash_on),
            onPressed: () => _controller.toggleTorch(),
          ),
          IconButton(
            icon: const Icon(Icons.cameraswitch),
            onPressed: () => _controller.switchCamera(),
          ),
        ],
      ),
      body: MobileScanner(
        controller: _controller,
        errorBuilder: (ctx, error) {
          return Center(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.videocam_off, size: 44, color: Colors.redAccent),
                  const SizedBox(height: 12),
                  Text(
                    'No se pudo iniciar la cámara (${error.errorCode.name}).',
                    textAlign: TextAlign.center,
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    error.errorDetails?.message ??
                        'Verifica si otra app usa la cámara o usa el ingreso manual.',
                    textAlign: TextAlign.center,
                    style: const TextStyle(color: Colors.white70, fontSize: 13),
                  ),
                  const SizedBox(height: 16),
                  FilledButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Volver a ingreso manual'),
                  ),
                ],
              ),
            ),
          );
        },
        onDetect: (capture) {
          if (_detectado) return;
          for (final barcode in capture.barcodes) {
            final val = barcode.rawValue;
            if (val != null && val.contains('|')) {
              _detectado = true;
              Navigator.of(context).pop(val);
              break;
            }
          }
        },
      ),
    );
  }
}
