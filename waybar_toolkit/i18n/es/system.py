"""Spanish: System page (reboot, disks, updates, services) and privileged commands."""

ES = {
    # utils/privileged.py
    "pkexec is not installed (package polkit)": "pkexec no está instalado (paquete polkit)",
    "Authentication was cancelled or denied": "La autenticación se canceló o fue denegada",
    # Backend: mount point validation
    "The mount point must be an absolute path such as /mnt/DATA.":
        "El punto de montaje debe ser una ruta absoluta, como /mnt/DATA.",
    "The mount point cannot contain spaces.": "El punto de montaje no puede contener espacios.",
    "The mount point cannot contain '..'.": "El punto de montaje no puede contener '..'.",
    "{path} is already used in /etc/fstab.": "{path} ya se usa en /etc/fstab.",
    "{path} is a system location; use /mnt/… instead.":
        "{path} es una ubicación del sistema; usa /mnt/… en su lugar.",
    "Something is already mounted on {path}.": "Ya hay algo montado en {path}.",
    # Backend: service names
    "libvirt (VMs)": "libvirt (máquinas virtuales)",
    "SSH server": "Servidor SSH",
    "Printing (CUPS)": "Impresión (CUPS)",
    # Sections and status bar
    "Kernel": "Kernel",
    "Disks": "Discos",
    "Updates": "Actualizaciones",
    "Services": "Servicios",
    "Reload {section}": "Recargar {section}",
    "Working…": "Trabajando…",
    "Failed": "Falló",
    # Confirm dialog
    "Commands that will run as root:": "Comandos que se ejecutarán como root:",
    "Cancel": "Cancelar",
    # Kernel / reboot
    "Reboot pending": "Reinicio pendiente",
    "The running kernel ({version}) was updated and its modules were removed. "
    "Until you reboot, loading new modules fails (e.g. mounting NTFS disks, "
    "Docker networking, USB devices).":
        "El kernel en uso ({version}) se actualizó y sus módulos se eliminaron. "
        "Hasta que reinicies, cargar módulos nuevos falla (p. ej. montar discos NTFS, "
        "la red de Docker, dispositivos USB).",
    "Reboot…": "Reiniciar…",
    "Reboot": "Reiniciar",
    "No reboot needed": "No hace falta reiniciar",
    "Running kernel {version}": "Kernel en uso {version}",
    "Running kernel {version} · also installed: {others}":
        "Kernel en uso {version} · también instalados: {others}",
    "Reboot now?": "¿Reiniciar ahora?",
    "Save your work first. Open applications will be closed.":
        "Guarda tu trabajo primero. Las aplicaciones abiertas se cerrarán.",
    # Disks
    "Could not list disks: {error}": "No se pudieron listar los discos: {error}",
    "system": "sistema",
    "removable": "extraíble",
    "mounts at boot": "se monta al arrancar",
    "Not mounted": "Sin montar",
    "{used} used · {free} free": "{used} usado · {free} libre",
    "Mount": "Montar",
    "Unmount": "Desmontar",
    "Mounted {name}": "{name} montado",
    "Unmounted {name}": "{name} desmontado",
    "Mount at boot…": "Montar al arrancar…",
    "Mount at boot": "Montar al arrancar",
    "Add it to /etc/fstab (with nofail, so boot never waits for it)":
        "Agregarlo a /etc/fstab (con nofail, para que el arranque nunca lo espere)",
    "{name} will mount at {path} on every boot": "{name} se montará en {path} en cada arranque",
    "Mount {name} ({fstype}, {size}) automatically at startup. A backup of /etc/fstab "
    "is made first, and the entry uses nofail so the system still boots if the disk "
    "is missing.\n\nMount point:":
        "Montar {name} ({fstype}, {size}) automáticamente al iniciar. Primero se hace una "
        "copia de seguridad de /etc/fstab, y la entrada usa nofail para que el sistema "
        "arranque aunque falte el disco.\n\nPunto de montaje:",
    "Add to fstab": "Agregar a fstab",
    # Updates
    "Checking for updates…": "Buscando actualizaciones…",
    "Not checked yet.": "Aún no se ha comprobado.",
    "{count} from the repositories": "{count} de los repositorios",
    "{count} from the AUR": "{count} del AUR",
    "{total} updates: {summary}": "{total} actualizaciones: {summary}",
    "System is up to date": "El sistema está al día",
    "Repository updates unknown": "Actualizaciones de los repositorios desconocidas",
    "Check": "Comprobar",
    "Update in terminal": "Actualizar en terminal",
    "Install pacman-contrib (it provides checkupdates) to see pending updates from "
    "the official repositories.":
        "Instala pacman-contrib (incluye checkupdates) para ver las actualizaciones "
        "pendientes de los repositorios oficiales.",
    "Show packages": "Mostrar paquetes",
    "No terminal emulator found": "No se encontró un emulador de terminal",
    # Services
    "Could not read services: {error}": "No se pudieron leer los servicios: {error}",
    "No known heavy services installed.": "No hay servicios pesados conocidos instalados.",
    "running": "en ejecución",
    "starts at boot": "inicia al arrancar",
    "manual start": "inicio manual",
    "At boot": "Al arrancar",
    "Start / stop now": "Iniciar / detener ahora",
    "{service} started": "{service} iniciado",
    "{service} stopped": "{service} detenido",
    "{service} will start at boot": "{service} se iniciará al arrancar",
    "{service} will no longer start at boot": "{service} ya no se iniciará al arrancar",
}
