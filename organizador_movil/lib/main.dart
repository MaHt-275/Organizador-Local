import 'package:flutter/material.dart';
import 'db/app_database.dart';
import 'models/catalogo.dart';
import 'screens/compras_screen.dart';
import 'screens/despensa_screen.dart';
import 'screens/dieta_screen.dart';
import 'screens/movimientos_screen.dart';
import 'screens/sync_screen.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const OrganizadorMovilApp());
}

class OrganizadorMovilApp extends StatelessWidget {
  const OrganizadorMovilApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Organizador Local',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        brightness: Brightness.dark,
        colorSchemeSeed: const Color(0xFF2563EB),
        scaffoldBackgroundColor: const Color(0xFF121212),
      ),
      home: const HomeShell(),
    );
  }
}

class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 4;
  CatalogoData? _catalogo;
  int _pendientes = 0;

  @override
  void initState() {
    super.initState();
    _recargarEstado(inicial: true);
  }

  Future<void> _recargarEstado({bool inicial = false}) async {
    final cat = await AppDatabase.instance.obtenerCatalogo();
    final pend = await AppDatabase.instance.contarPendientes();
    if (!mounted) return;
    setState(() {
      _catalogo = cat;
      _pendientes = pend;
      if (inicial && cat != null) _index = 0;
    });
  }

  @override
  Widget build(BuildContext context) {
    const titulos = ['Dieta', 'Compras', 'Movimientos', 'Despensa', 'Sincronizar'];
    final pantallas = [
      DietaScreen(catalogo: _catalogo, onEventoEncolado: _recargarEstado),
      ComprasScreen(catalogo: _catalogo, onEventoEncolado: _recargarEstado),
      MovimientosScreen(catalogo: _catalogo, onEventoEncolado: _recargarEstado),
      DespensaScreen(catalogo: _catalogo, onEventoEncolado: _recargarEstado),
      SyncScreen(onSyncCompletada: _recargarEstado),
    ];

    return Scaffold(
      appBar: AppBar(
        title: Text(titulos[_index]),
        actions: [
          if (_pendientes > 0)
            Padding(
              padding: const EdgeInsets.only(right: 12),
              child: Chip(
                label: Text('$_pendientes pend.'),
                backgroundColor: Colors.amber.shade900,
              ),
            ),
        ],
      ),
      body: pantallas[_index],
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (i) => setState(() => _index = i),
        destinations: [
          const NavigationDestination(icon: Icon(Icons.restaurant_menu), label: 'Dieta'),
          const NavigationDestination(icon: Icon(Icons.shopping_cart), label: 'Compras'),
          const NavigationDestination(icon: Icon(Icons.account_balance_wallet), label: 'Mov.'),
          const NavigationDestination(icon: Icon(Icons.kitchen), label: 'Despensa'),
          NavigationDestination(
            icon: Badge(
              isLabelVisible: _pendientes > 0,
              label: Text('$_pendientes'),
              child: const Icon(Icons.sync),
            ),
            label: 'Sync',
          ),
        ],
      ),
    );
  }
}
