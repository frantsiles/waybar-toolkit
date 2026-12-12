"""Spanish: Processes page (process manager)."""

ES = {
    "Process Manager": "Gestor de procesos",
    # Toolbar
    "Search processes…": "Buscar procesos…",
    "Flat": "Lista",
    "Tree": "Árbol",
    "By User": "Por usuario",
    "Send Signal": "Enviar señal",
    "Refresh now": "Actualizar ahora",
    # Column headers
    "Name": "Nombre",
    "User": "Usuario",
    "State": "Estado",
    # Status bar
    "Loading…": "Cargando…",
    "{count} processes | CPU {cpu}% | RAM {used}MB / {total}MB | Load: {load} | Up: {uptime}":
        "{count} procesos | CPU {cpu}% | RAM {used}MB / {total}MB | Carga: {load} | Activo: {uptime}",
    "Error refreshing process data: {error}": "Error al actualizar los datos de procesos: {error}",
    "Error refreshing process data": "Error al actualizar los datos de procesos",
    "Unexpected error refreshing process data": "Error inesperado al actualizar los datos de procesos",
    "No process selected": "No hay ningún proceso seleccionado",
    "Sent {signal} to PID {pid}": "{signal} enviada al PID {pid}",
    "Failed to send {signal} to PID {pid} (permission denied?)":
        "No se pudo enviar {signal} al PID {pid} (¿permiso denegado?)",
    # User groups
    "{count} proc | CPU {cpu}% | MEM {mem}%": "{count} proc | CPU {cpu}% | MEM {mem}%",
    # Details panel
    "Process {pid} no longer exists": "El proceso {pid} ya no existe",
    "Details — PID {pid}": "Detalles — PID {pid}",
    "N/A": "N/D",
    "Command": "Comando",
    "Executable": "Ejecutable",
    "Working Dir": "Directorio de trabajo",
    "Threads": "Hilos",
    "VM Size": "Tamaño VM",
    "VM RSS": "VM RSS",
    "VM Swap": "VM swap",
    "Open FDs": "Descriptores abiertos",
    "Vol. Ctx Switches": "Cambios de contexto vol.",
    "Invol. Ctx Switches": "Cambios de contexto invol.",
    # Apps view, kernel threads, pause, priority & affinity
    "Apps": "Apps",
    "Show": "Mostrar",
    "Switch to this app's window": "Ir a la ventana de esta app",
    "Ask the app to close its windows (it may ask to save). To force it, send SIGKILL":
        "Pedir a la app que cierre sus ventanas (puede preguntar si guardar). Para forzarlo, envía SIGKILL",
    "(+{n} more windows)": "(+{n} ventanas más)",
    "Workspace {ws}": "Espacio {ws}",
    "How to group the list": "Cómo agrupar la lista",
    "Kernel": "Kernel",
    "Also list the kernel's own threads (kworker, ksoftirqd…)":
        "Mostrar también los hilos propios del kernel (kworker, ksoftirqd…)",
    "Signal to send to the selected process": "Señal a enviar al proceso seleccionado",
    "Pause updates": "Pausar actualización",
    "Resume updates": "Reanudar actualización",
    "⏸ Paused": "⏸ En pausa",
    "Asked {app} to close": "Se pidió a {app} que se cierre",
    "Priority (nice):": "Prioridad (nice):",
    "From -20 (highest priority) to 19 (lowest). Only root can raise it":
        "De -20 (máxima prioridad) a 19 (mínima). Solo root puede subirla",
    "Set": "Aplicar",
    "CPUs:": "CPUs:",
    "Which CPU cores this process may run on": "En qué núcleos de CPU puede ejecutarse este proceso",
    "✘ Only root can raise a process's priority (lower nice) or change another user's":
        "✘ Solo root puede subir la prioridad (bajar nice) o cambiar procesos de otro usuario",
    "Priority of PID {pid} set to {nice}": "Prioridad del PID {pid} puesta en {nice}",
    "✘ Choose at least one CPU": "✘ Elige al menos una CPU",
    "✘ Not allowed to change another user's process": "✘ No se permite cambiar procesos de otro usuario",
    "PID {pid} now runs on CPUs {cpus}": "El PID {pid} ahora usa las CPUs {cpus}",
    "Other processes": "Otros procesos",
    "Services and background programs without a window": "Servicios y programas en segundo plano sin ventana",
    "Disk": "Disco",
    "Disk reads + writes per second. Only shown for your own processes":
        "Lecturas + escrituras de disco por segundo. Solo se muestra en tus propios procesos",
}
