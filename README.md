# Organizador Local

[![Descargar para Windows (.exe)](https://img.shields.io/badge/Descargar%20para-Windows%20(.exe)-0078D6?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/MaHt-275/Organizador-Local/releases/latest/download/OrganizadorLocal_Setup_Windows.exe)
[![Descargar App Android (.apk)](https://img.shields.io/badge/Descargar%20App-Android%20(.apk)-3DDC84?style=for-the-badge&logo=android&logoColor=white)](https://github.com/MaHt-275/Organizador-Local/releases/latest/download/app-release.apk)
[![Instalar en Linux](https://img.shields.io/badge/Instalar%20en-Linux-FCC624?style=for-the-badge&logo=linux&logoColor=black)](#2-instalación-en-linux-ubuntu--debian)

Aplicación de escritorio (Windows y Linux) + aplicación móvil Android **offline-first** para gestionar economía doméstica, cuentas con reglas personalizadas, despensa, planificación semanal de dieta y lista de compras con registro por boleta. Todo funciona **100% local en tus dispositivos**, sin cuentas en la nube ni servidores externos.

> **Nota de autoría (100% Vibecoded):**
>
> Este proyecto está **íntegramente vibecoded**: fue diseñado, dirigido, probado y depurado mediante conversación con IA, **sin programar ni una sola gota de código a mano**. Funciona y está probado en uso real, pero tómalo con esa transparencia si decides leer el código fuente o modificarlo.

## ¿Qué incluye este proyecto?

1. **Programa de Escritorio (Python + Tkinter + SQLite):**
   * Gestión de cuentas y saldos (con soporte para reglas por cuenta: categorías permitidas, canales permitidos y límite de sellos).
   * Registro de gastos, ingresos, transferencias y compras agrupadas por boleta.
   * Control de inventario de despensa.
   * Planificación semanal de comidas y generación automática de lista de compras según lo que falta en despensa.
   * Sistema modular (`mods/`) y recetas importables (`recetas/`).
   * Servidor local integrado (puerto `8765`) con código QR para sincronizar con el celular por Wi-Fi o hotspot.

2. **App Móvil Android (Flutter + SQLite):**
   * **Offline-first:** puedes usarla en la calle o en el supermercado sin conexión; todo se guarda en una cola local (*Outbox*) y se envía al PC cuando vuelves a sincronizar.
   * 5 pestañas: **Dieta**, **Compras** (con carrito y cierre de boleta), **Movimientos** (gastos, ingresos y transferencias), **Despensa** y **Sincronizar**.

## 1. Instalación en Windows (llegar y usar)

No necesitas instalar Python ni ninguna librería.

1. Haz clic en el botón azul [**Descargar para Windows (.exe)**](https://github.com/MaHt-275/Organizador-Local/releases/latest/download/OrganizadorLocal_Setup_Windows.exe) arriba (o descárgalo desde la sección **Releases**).
2. Haz doble clic en `OrganizadorLocal_Setup_Windows.exe`.
   * **Aviso de Windows SmartScreen:** como es software independiente sin certificado comercial de firma, Windows mostrará una pantalla azul que dice *"Windows protegió su PC"*. Haz clic en **Más información** y luego en **Ejecutar de todas formas**.
3. Sigue el asistente de instalación:
   * No requiere permisos de administrador.
   * Creará automáticamente el acceso directo en el **Menú Inicio** (y en el **Escritorio** si marcas la casilla correspondiente).
4. **Dónde se guardan tus datos:** tu base de datos (`sistema.db`) y tus reglas de cuentas se crean automáticamente en `%APPDATA%\OrganizadorLocal`. No necesitas configurar nada.

## 2. Instalación en Linux (Ubuntu / Debian)

Requiere tener `python3` y `python3-tk` instalados (`sudo apt install python3-tk` si no viene incluido).

1. Abre una terminal, clona el repositorio y ejecuta el instalador automático:

   ```bash
   git clone https://github.com/MaHt-275/Organizador-Local.git
   cd Organizador-Local
   chmod +x instalar_linux.sh
   ./instalar_linux.sh
   ```

2. El script copiará los archivos a `~/.local/share/organizador-local-app` y creará automáticamente el acceso directo **Organizador Local** con su ícono en el menú de aplicaciones.
3. **Dónde se guardan tus datos:** en `~/.local/share/OrganizadorLocal`.

## 3. Instalación de la App Móvil (Android)

1. Desde tu teléfono Android, toca el botón verde [**Descargar App Android (.apk)**](https://github.com/MaHt-275/Organizador-Local/releases/latest/download/app-release.apk) arriba (o descárgalo desde **Releases**).
2. Toca el archivo descargado para instalarlo. Si Android te pide permiso, habilita **Instalar apps de orígenes desconocidos** para tu navegador o gestor de archivos.
3. Al abrir la app por primera vez, acepta el permiso de **Cámara** si vas a emparejar escaneando el código QR del PC.

## 4. Guía minuciosa de primer uso

Al abrir el programa de escritorio por primera vez, la base de datos parte completamente vacía (no incluye datos personales de nadie). Sigue este orden para dejarlo listo:

### Paso A: Cargar las recetas incluidas

1. Abre **Organizador Local** en tu PC.
2. Ve al módulo de **Recetas** y usa el botón **Importar recetas**.
3. Selecciona los archivos `.json` que vienen dentro de la carpeta `recetas/` del programa.
   * En Windows, si usaste el instalador, la carpeta suele estar en `C:\Users\TU_USUARIO\AppData\Local\Programs\OrganizadorLocal\recetas` (o dentro de la carpeta donde elegiste instalarlo).
   * En Linux, están en `~/.local/share/organizador-local-app/recetas`.

### Paso B: Crear tus cuentas y saldos iniciales

1. Entra a la sección de **Economía / Cuentas**.
2. Crea tus cuentas (por ejemplo: efectivo, cuenta corriente, tarjeta de alimentación, etc.) con su saldo inicial.
3. Si alguna cuenta tiene restricciones (por ejemplo, solo compras de comida, ciertos canales o máximo de sellos), configúrala en las reglas de cuenta. Estas reglas se sincronizan automáticamente con la app móvil para evitar errores al registrar gastos.

### Paso C: Cargar tu despensa y generar tu plan

1. En **Despensa**, ingresa los ingredientes que ya tienes en casa con su cantidad y unidad (`kg`, `g`, `L`, `ml`, `unidad`, etc.).
2. En **Planificación / Dieta**, configura tu perfil y genera tu plan semanal.
3. El programa calculará automáticamente la **Lista de compras** descontando lo que ya tienes en despensa.

## 5. Cómo sincronizar el PC con el celular

La sincronización es **manual y por red local** (no usa internet externo; funciona tanto en el Wi-Fi de tu casa como usando el celular en modo zona Wi-Fi / hotspot compartido con el PC).

### En el PC:

1. Asegúrate de que el PC y el celular estén conectados a la **misma red Wi-Fi o hotspot**.
2. Abre **Organizador Local** → **1. Planificación** → **Sincronizar con celular**.
3. Se abrirá una ventana con un **código QR** y un botón para **Copiar URL|TOKEN**.
   * *Nota en Windows:* la primera vez que abras esta ventana, Windows Defender Firewall puede preguntar si permites el acceso a la red. Marca **Redes privadas** (y públicas si usas hotspot) y pulsa **Permitir acceso**.

### En el celular:

1. Abre **Organizador Local** y ve a la pestaña **Sync** (abajo a la derecha).
2. Toca **Escanear QR** y apunta al código en la pantalla del PC.
   * *Alternativa manual:* si prefieres no usar la cámara, copia el texto `http://IP:8765|TOKEN` desde el PC y pégalo en el campo `URL|TOKEN`.
3. Toca **Probar Ping** para confirmar que el celular ve al PC.
4. Toca **Sincronizar ahora**.
   * La app enviará todos los registros pendientes de tu cola local (*Outbox*) al PC y descargará el catálogo actualizado (cuentas, saldos, plan semanal, lista de compras y despensa).

### Uso diario en la calle (Offline)

Una vez sincronizado, ya puedes cerrar el servidor en el PC y salir sin conexión:

* **Dieta:** consulta tus comidas del día, ingredientes y preparación, y marca **Listo** cuando completes una comida.
* **Compras:** revisa tu lista de faltantes, toca cada ítem para poner la cantidad y precio real pagado (o agrega ítems con **+ Extra**), y al pasar por caja toca **Cerrar Boleta** para registrar el gasto total y sumar todo a la despensa de una sola vez.
* **Mov.:** registra gastos sueltos, ingresos o transferencias entre cuentas.
* **Despensa:** suma, resta o fija el stock exacto de cualquier ingrediente.
* Cuando vuelvas al PC, abre de nuevo la ventana de sincronización y toca **Sincronizar ahora** en el celular para volcar todos los cambios.

## 6. Solución de problemas comunes

* **No puedo eliminar una cuenta ("tiene gastos registrados") o no encuentro cómo borrar un gasto:**
  1. Ve a **2. Economía → Movimientos → Libro**.
  2. En el filtro superior de **Período**, cámbialo de *"Este mes"* a **"Todo"** (si la cuenta tiene movimientos de meses anteriores, no aparecerán hasta hacer esto) y selecciona la cuenta en el desplegable **Cuenta**.
  3. Selecciona las filas que quieras borrar (puedes usar `Shift+clic` o `Ctrl+clic`) y presiona la tecla **`Supr` (`Delete`)** o haz clic en el botón rojo **Eliminar selección (ajusta saldos)** debajo de la tabla. Los saldos se revertirán automáticamente.
  4. Una vez eliminados sus movimientos, ya podrás borrar la cuenta en **Cuentas y Pagos Fijos**.
  *(Si quieres hacer un reseteo total desde cero, cierra el programa y borra o renombra el archivo `sistema.db` en `%APPDATA%\OrganizadorLocal` en Windows o `~/.local/share/OrganizadorLocal` en Linux).*

* **Windows dice "Windows protegió su PC" al abrir el instalador:** es el aviso estándar de SmartScreen para programas sin firma comercial. Pulsa *Más información → Ejecutar de todas formas*.

* **El celular no conecta al PC ("Error de red" o timeout en Ping):**
  1. Verifica que ambos dispositivos estén en la misma red Wi-Fi / hotspot.
  2. Revisa que la ventana **Sincronizar con celular** esté abierta en el PC (el servidor solo corre mientras esa ventana está abierta).
  3. En Windows, verifica que el Firewall no haya bloqueado `OrganizadorLocal.exe` en el puerto `8765`.

* **Error de "Token inválido" (HTTP 401):** el token cambia por seguridad cada vez que cierras y vuelves a abrir el programa en el PC. Vuelve a escanear el QR o pegar el nuevo `URL|TOKEN`.

* **El escáner QR no abre la cámara:** verifica en *Ajustes → Aplicaciones → Organizador Local → Permisos* que la **Cámara** esté permitida. Si persiste en algún modelo de teléfono, puedes usar siempre el campo manual `URL|TOKEN`.