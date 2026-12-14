"""Spanish strings for the Diagnostics page."""

ES = {
    "Diagnostics": "Diagnóstico",
    "Find and fix common problems": "Encuentra y arregla problemas comunes",
    "Open Diagnostics (find and fix common problems) directly":
        "Abrir Diagnóstico (encontrar y arreglar problemas comunes) directamente",
    # Page
    "Checking…": "Revisando…",
    "{n} things to look at": "{n} cosas por revisar",
    "1 thing to look at": "1 cosa por revisar",
    "✔ Everything looks fine": "✔ Todo se ve bien",
    "Working fine ({n})": "Funcionando bien ({n})",
    "Copy command": "Copiar comando",
    "Command copied": "Comando copiado",
    "Working on it…": "Arreglando…",
    "✔ Done.": "✔ Listo.",
    "Report copied to the clipboard": "Informe copiado al portapapeles",
    "Copy report": "Copiar informe",
    "Copy the results as text, to paste in a chat or an issue":
        "Copia los resultados como texto, para pegarlos en un chat o un reporte",
    "Check again": "Volver a revisar",
    "Screens": "Pantallas",
    "Wi-Fi and Bluetooth": "Wi-Fi y Bluetooth",
    "Sleep & wake": "Suspensión",
    "Graphics": "Gráficos",
    "Session": "Sesión",
    "Disk space": "Espacio en disco",
    # Checks
    "{n} min": "{n} min",
    "{h} h {m} min": "{h} h {m} min",
    "Screen turned off: {names}": "Pantalla apagada: {names}",
    "Hyprland has it on standby (DPMS) even though it's in use. It often happens after "
    "suspending or after the screens turned off for being idle.":
        "Hyprland la tiene en reposo (DPMS) aunque se está usando. Suele pasar al volver de "
        "suspender o después de que las pantallas se apagaran por inactividad.",
    "Turn screens on": "Encender pantallas",
    "No screens reported by Hyprland": "Hyprland no reporta ninguna pantalla",
    "Screens on: {names}": "Pantallas encendidas: {names}",
    "Couldn't ask Hyprland about the screens": "No se pudo consultar a Hyprland por las pantallas",
    "{name} is turned off by a hardware switch": "{name} está apagado por un interruptor físico",
    "Use the laptop's switch or key (often Fn + an antenna key) to turn it back on.":
        "Usa el interruptor o la tecla del portátil (a menudo Fn + una tecla con una antena) para encenderlo.",
    "Turn {name} on": "Encender {name}",
    "{name} is turned off (airplane mode)": "{name} está apagado (modo avión)",
    "The radio is blocked by software (rfkill). Some laptops do this when the lid is closed "
    "and opened quickly or when a key is pressed by accident.":
        "La radio está bloqueada por software (rfkill). Algunos portátiles lo hacen al cerrar y abrir "
        "la tapa rápido o al pulsar una tecla sin querer.",
    "{name} radio on": "Radio de {name} encendida",
    "Connected to the internet: {names}": "Conectado a internet: {names}",
    "Connected without internet access: {names}": "Conectado sin acceso a internet: {names}",
    "The network works but the internet can't be reached (router, captive portal or DNS).":
        "La red funciona pero no se llega a internet (router, portal cautivo o DNS).",
    "Connecting to the network…": "Conectando a la red…",
    "Not connected to any network": "Sin conexión a ninguna red",
    "Couldn't ask NetworkManager": "No se pudo consultar a NetworkManager",
    "No suspend since the computer started": "Sin suspensiones desde que se encendió el equipo",
    "The last suspend ({time}) has no wake-up record": "La última suspensión ({time}) no tiene registro de despertar",
    "It may have failed to wake up properly.": "Puede que no haya despertado bien.",
    "Last suspend: {start} → {end} ({duration})": "Última suspensión: {start} → {end} ({duration})",
    "No graphics driver errors since the computer started":
        "Sin errores del driver gráfico desde que se encendió el equipo",
    "The driver didn't finish showing a frame, usually when screens turn off or on (idle, suspend). "
    "A screen can stay black afterwards: \"Turn screens on\" fixes it.":
        "El driver no terminó de mostrar una imagen, normalmente al apagar o encender las pantallas "
        "(inactividad, suspensión). Una pantalla puede quedarse en negro: \"Encender pantallas\" lo arregla.",
    "{error}: {n} times since the computer started (last at {time})":
        "{error}: {n} veces desde que se encendió el equipo (última a las {time})",
    "Restart pending": "Reinicio pendiente",
    "The kernel was updated ({running} is still running): new drivers and USB devices may not "
    "work until you restart.":
        "Se actualizó el kernel (sigue en uso {running}): drivers nuevos y dispositivos USB pueden "
        "no funcionar hasta que reinicies.",
    "No restart pending": "Sin reinicio pendiente",
    "{unit} failed, but {name} is running": "{unit} falló, pero {name} está funcionando",
    "It was probably started twice (by Hyprland and by systemd) and the second copy stopped. "
    "Nothing is broken; clearing it removes the error.":
        "Seguramente se inició dos veces (desde Hyprland y desde systemd) y la segunda copia se detuvo. "
        "No hay nada roto; al limpiarlo desaparece el error.",
    "User service failed: {unit}": "Falló un servicio de usuario: {unit}",
    "See why with the command below; Restart tries again.":
        "Mira por qué con el comando de abajo; Reiniciar lo intenta de nuevo.",
    "Restart": "Reiniciar",
    "System service failed: {unit}": "Falló un servicio del sistema: {unit}",
    "Needs administrator rights. See why, then restart it:":
        "Requiere permisos de administrador. Mira por qué y luego reinícialo:",
    "No failed services": "Ningún servicio con fallos",
    "{name} isn't running": "{name} no se está ejecutando",
    "notifications ({name})": "notificaciones ({name})",
    "No notification daemon": "Sin servicio de notificaciones",
    "Apps can't show notifications. Start mako, swaync or dunst.":
        "Las apps no pueden mostrar notificaciones. Inicia mako, swaync o dunst.",
    "Running: {names}": "Funcionando: {names}",
    "Little free space on {mount}: {free} ({pct:.0f} %)": "Poco espacio libre en {mount}: {free} ({pct:.0f} %)",
    "When it fills up, apps can fail to save and updates can break.":
        "Si se llena, las apps pueden fallar al guardar y las actualizaciones pueden romperse.",
    "Enough free disk space": "Espacio en disco suficiente",
    "This check failed: {error}": "Esta revisión falló: {error}",
}
