import 'dart:convert';
import 'package:path/path.dart' as p;
import 'package:sqflite/sqflite.dart';
import 'package:uuid/uuid.dart';
import '../models/catalogo.dart';

class ConfigConexion {
  final String url;
  final String token;
  final String ultimaSync;

  ConfigConexion({
    required this.url,
    required this.token,
    required this.ultimaSync,
  });
}

class OutboxEvent {
  final String syncId;
  final String tipo;
  final Map<String, dynamic> payload;
  final String creadoEn;
  final String estado;
  final String ultimoError;

  OutboxEvent({
    required this.syncId,
    required this.tipo,
    required this.payload,
    required this.creadoEn,
    required this.estado,
    required this.ultimoError,
  });

  factory OutboxEvent.fromRow(Map<String, dynamic> row) {
    return OutboxEvent(
      syncId: row['sync_id'] as String,
      tipo: row['tipo'] as String,
      payload: jsonDecode(row['payload_json'] as String) as Map<String, dynamic>,
      creadoEn: row['creado_en'] as String,
      estado: row['estado'] as String,
      ultimoError: (row['ultimo_error'] ?? '') as String,
    );
  }
}

class AppDatabase {
  AppDatabase._();
  static final AppDatabase instance = AppDatabase._();
  static const _uuid = Uuid();

  Database? _db;

  Future<Database> get database async {
    if (_db != null) return _db!;
    final dbDir = await getDatabasesPath();
    final path = p.join(dbDir, 'organizador_movil.db');
    _db = await openDatabase(
      path,
      version: 1,
      onCreate: (db, version) async {
        await db.execute('''
          CREATE TABLE config_conexion (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            url TEXT NOT NULL DEFAULT '',
            token TEXT NOT NULL DEFAULT '',
            ultima_sync TEXT NOT NULL DEFAULT ''
          );
        ''');
        await db.execute('''
          INSERT INTO config_conexion (id, url, token, ultima_sync)
          VALUES (1, '', '', '');
        ''');
        await db.execute('''
          CREATE TABLE catalogo_cache (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            json_data TEXT NOT NULL,
            actualizado_en TEXT NOT NULL
          );
        ''');
        await db.execute('''
          CREATE TABLE outbox (
            sync_id TEXT PRIMARY KEY,
            tipo TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            creado_en TEXT NOT NULL,
            estado TEXT NOT NULL DEFAULT 'pendiente',
            ultimo_error TEXT NOT NULL DEFAULT ''
          );
        ''');
      },
    );
    return _db!;
  }

  Future<ConfigConexion> obtenerConfig() async {
    final db = await database;
    final rows = await db.query('config_conexion', where: 'id = 1', limit: 1);
    if (rows.isEmpty) {
      return ConfigConexion(url: '', token: '', ultimaSync: '');
    }
    final r = rows.first;
    return ConfigConexion(
      url: (r['url'] ?? '').toString(),
      token: (r['token'] ?? '').toString(),
      ultimaSync: (r['ultima_sync'] ?? '').toString(),
    );
  }

  Future<void> guardarConfig({required String url, required String token}) async {
    final db = await database;
    await db.update(
      'config_conexion',
      {'url': url.trim(), 'token': token.trim()},
      where: 'id = 1',
    );
  }

  Future<void> marcarUltimaSync(String isoTimestamp) async {
    final db = await database;
    await db.update(
      'config_conexion',
      {'ultima_sync': isoTimestamp},
      where: 'id = 1',
    );
  }

  Future<void> guardarCatalogoRaw(String jsonData) async {
    final db = await database;
    final ahora = DateTime.now().toIso8601String();
    await db.insert(
      'catalogo_cache',
      {'id': 1, 'json_data': jsonData, 'actualizado_en': ahora},
      conflictAlgorithm: ConflictAlgorithm.replace,
    );
  }

  Future<CatalogoData?> obtenerCatalogo() async {
    final db = await database;
    final rows = await db.query('catalogo_cache', where: 'id = 1', limit: 1);
    if (rows.isEmpty) return null;
    try {
      return CatalogoData.fromJsonString(rows.first['json_data'] as String);
    } catch (_) {
      return null;
    }
  }

  Future<String> encolarEvento(String tipo, Map<String, dynamic> datos) async {
    final db = await database;
    final syncId = _uuid.v4();
    final payload = <String, dynamic>{
      'sync_id': syncId,
      'tipo': tipo,
      ...datos,
    };
    await db.insert('outbox', {
      'sync_id': syncId,
      'tipo': tipo,
      'payload_json': jsonEncode(payload),
      'creado_en': DateTime.now().toIso8601String(),
      'estado': 'pendiente',
      'ultimo_error': '',
    });
    return syncId;
  }

  Future<List<OutboxEvent>> listarOutbox({bool soloNoEnviados = false}) async {
    final db = await database;
    final rows = await db.query(
      'outbox',
      where: soloNoEnviados ? "estado IN ('pendiente', 'error')" : null,
      orderBy: 'creado_en DESC',
    );
    return rows.map(OutboxEvent.fromRow).toList();
  }

  Future<int> contarPendientes() async {
    final db = await database;
    final res = await db.rawQuery(
      "SELECT COUNT(*) AS c FROM outbox WHERE estado IN ('pendiente', 'error')",
    );
    return Sqflite.firstIntValue(res) ?? 0;
  }

  Future<void> actualizarEstadoEvento(
    String syncId, {
    required String estado,
    String ultimoError = '',
  }) async {
    final db = await database;
    await db.update(
      'outbox',
      {'estado': estado, 'ultimo_error': ultimoError},
      where: 'sync_id = ?',
      whereArgs: [syncId],
    );
  }

  Future<void> eliminarEvento(String syncId) async {
    final db = await database;
    await db.delete('outbox', where: 'sync_id = ?', whereArgs: [syncId]);
  }

  Future<void> limpiarEnviados() async {
    final db = await database;
    await db.delete('outbox', where: "estado = 'enviado'");
  }
}
