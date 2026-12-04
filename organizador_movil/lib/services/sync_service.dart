import 'dart:convert';
import 'package:http/http.dart' as http;
import '../db/app_database.dart';

class SyncResult {
  final int ok;
  final int duplicados;
  final int errores;
  final bool catalogoActualizado;
  final String mensaje;

  SyncResult({
    required this.ok,
    required this.duplicados,
    required this.errores,
    required this.catalogoActualizado,
    required this.mensaje,
  });
}

class SyncService {
  SyncService._();
  static final SyncService instance = SyncService._();

  String _limpiarUrl(String url) {
    var u = url.trim();
    while (u.endsWith('/')) {
      u = u.substring(0, u.length - 1);
    }
    return u;
  }

  Future<bool> probarPing(String url) async {
    final base = _limpiarUrl(url);
    if (base.isEmpty) return false;
    final resp = await http
        .get(Uri.parse('$base/api/ping'))
        .timeout(const Duration(seconds: 5));
    if (resp.statusCode != 200) return false;
    final data = jsonDecode(resp.body) as Map<String, dynamic>;
    return data['status'] == 'ok';
  }

  Future<SyncResult> sincronizarTodo() async {
    final db = AppDatabase.instance;
    final cfg = await db.obtenerConfig();
    final base = _limpiarUrl(cfg.url);
    if (base.isEmpty || cfg.token.isEmpty) {
      throw Exception('Falta configurar URL y Token (escanea el QR del PC).');
    }

    final headers = <String, String>{
      'Content-Type': 'application/json; charset=utf-8',
      'X-Sync-Token': cfg.token,
    };

    int okCount = 0;
    int dupCount = 0;
    int errCount = 0;

    final pendientes = await db.listarOutbox(soloNoEnviados: true);
    if (pendientes.isNotEmpty) {
      final ordenados = pendientes.reversed.toList();
      final body = jsonEncode({
        'eventos': ordenados.map((e) => e.payload).toList(),
      });

      final resp = await http
          .post(Uri.parse('$base/api/sync'), headers: headers, body: body)
          .timeout(const Duration(seconds: 20));

      if (resp.statusCode == 401) {
        throw Exception('Token inválido. Vuelve a escanear el QR del PC.');
      }
      if (resp.statusCode != 200) {
        throw Exception('Error en /api/sync (HTTP ${resp.statusCode}): ${resp.body}');
      }

      final data = jsonDecode(resp.body) as Map<String, dynamic>;
      final resultados = (data['resultados'] as List? ?? []);
      for (final r in resultados) {
        final m = Map<String, dynamic>.from(r);
        final sid = (m['sync_id'] ?? '').toString();
        final est = (m['estado'] ?? '').toString();
        final det = (m['detalle'] ?? '').toString();
        if (sid.isEmpty) continue;
        if (est == 'ok') {
          okCount++;
          await db.actualizarEstadoEvento(sid, estado: 'enviado', ultimoError: '');
        } else if (est == 'duplicado') {
          dupCount++;
          await db.actualizarEstadoEvento(sid, estado: 'enviado', ultimoError: '');
        } else {
          errCount++;
          await db.actualizarEstadoEvento(sid, estado: 'error', ultimoError: det);
        }
      }
    }

    final catResp = await http
        .get(Uri.parse('$base/api/catalogo'), headers: headers)
        .timeout(const Duration(seconds: 20));

    if (catResp.statusCode == 401) {
      throw Exception('Token inválido al descargar catálogo.');
    }
    if (catResp.statusCode != 200) {
      throw Exception('Error en /api/catalogo (HTTP ${catResp.statusCode}): ${catResp.body}');
    }

    await db.guardarCatalogoRaw(catResp.body);
    await db.marcarUltimaSync(DateTime.now().toIso8601String());

    return SyncResult(
      ok: okCount,
      duplicados: dupCount,
      errores: errCount,
      catalogoActualizado: true,
      mensaje:
          'Sync completa — Enviados: $okCount | Duplicados: $dupCount | Errores: $errCount. Catálogo actualizado.',
    );
  }
}
