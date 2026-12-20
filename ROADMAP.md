# Roadmap

Plan de trabajo de waybar-toolkit después de la v0.4.1. Cada fase se hace
en su propia rama y PR; las releases agrupan varias fases y se publican
cuando se decide (PR de versión → tag `vX.Y.Z` →
`scripts/install-release.sh`). Las fases 1–5 salieron juntas en la
**v0.5.0** las fases 0 y 6–9 en la **v0.6.0** la fase 10 en la **v0.7.0** y la fase 11 en la **v0.8.0**, la fase 12 en la **v0.9.0**, la fase 13 en la **v0.10.0**, la fase 14 en la **v0.11.0** y la fase 15 en la **v0.12.0**; los números de versión
de cada fase eran orientativos.

El orden prioriza **valor / esfuerzo** y lo que sirve en el día a día de
un escritorio Hyprland (config en Lua, Waybar, rofi, swaync). Las ideas
salen de revisar proyectos parecidos: hyprKCS, nwg-shell (nwg-displays,
nwg-look, nwg-panel), HyprMod, Hyprland Settings de ML4W, Better Control,
Waypaper y vsWaybar Studio.

## Estado actual (v0.14.0)

| Módulo | Qué hace |
|---|---|
| Monitors | Distribución visual, identificar, brillo/contraste (DDC), perfiles, "Make permanent"; espacios de trabajo por monitor y perfiles automáticos al conectar/desconectar |
| Processes | Vista por apps de Hyprland (mostrar/cerrar), lista/árbol/por usuario, gráficas de CPU/RAM, señales, prioridad y afinidad, columna de disco; ~1 % de CPU abierta |
| Resources | Procesador, memoria, discos, red, GPU (VRAM por proceso), batería, temperaturas y presión (PSI) |
| Network | Wi-Fi (conectar, contraseña, olvidar), cable, VPN y Bluetooth (emparejar, conectar, batería) |
| Waybar | Reordenar, añadir y quitar módulos; catálogo de módulos; editor de `style.css`; guarda sin perder comentarios |
| Default Apps | App por defecto por categoría (navegador, archivos, PDF…) vía Gio |
| Keybinds | Atajos de Hyprland con buscador, categorías y exportar a Markdown |
| Diagnostics | Pantallas apagadas, Wi-Fi/Bluetooth bloqueado, red, última suspensión, errores del driver gráfico, servicios fallidos, programas de la sesión, disco y reinicio pendiente, con arreglos de un clic |
| System | Reinicio pendiente, discos y montaje al arrancar, actualizaciones, servicios |
| Quick Controls | Salida/entrada de audio, perfil de energía, luz nocturna |
| Hyprland Settings | Gaps, bordes, opacidad, sombras, blur y animaciones en vivo; guardar o descartar |
| Wallpapers | Miniaturas, fondo por monitor con hyprpaper o awww, hacer permanente |
| Startup Apps | Lo que Hyprland arranca al iniciar sesión: activar/desactivar, añadir, iniciar/detener ahora |
| Idle & Lock | Tiempos de atenuar, bloquear, apagar pantallas y suspender (hypridle), pausa temporal, qué hace la tapa |
| Appearance | Tema GTK, claro/oscuro, iconos, cursor y fuentes, en vivo y guardado |
| Settings | Idioma de la interfaz (inglés/español) |
| Infraestructura | Una sola ventana con navegación, clase base `Page`, i18n, CI (ruff + pytest 3.10/3.13 + paquete Arch), releases con `.pkg.tar.zst` |

## Fase 0 — Base técnica (antes o junto a la v0.5.0)

Pequeños arreglos que hacen más fáciles todas las fases siguientes.

- [x] **Clase base `Page`** (`utils/page.py`): `TITLE`, `DEFAULT_SIZE` y un helper que
      instale el CSS **una sola vez** por display (hoy cada vez que se abre
      un módulo se añade otro `CssProvider`).
- [x] **Acciones con privilegios** (`utils/privileged.py`, fase 2): un helper común con `pkexec`
      (polkit) para lo que necesite root (fstab, servicios del sistema),
      mostrando siempre qué se va a ejecutar antes de pedir la contraseña.
- [x] **Idioma**: interfaz en inglés y español, elegible en la nueva página
      **Ajustes** (automático = idioma del sistema). Catálogos en
      `waybar_toolkit/i18n/<idioma>/`; un test exige que todo texto marcado
      con `_()`/`N_()` tenga traducción.
- [x] **Empaquetado** (README → Troubleshooting): documentar que el paquete hay que reconstruirlo
      cuando Arch sube de versión de Python (instala en
      `site-packages` de la versión concreta).

## Fase 1 — v0.5.0: Atajos de teclado

**Objetivo:** ver todos los atajos de Hyprland en una lista con
buscador, para no tener que recordarlos ni abrir `hyprland.lua`.

- **Fuente de datos:** `hyprctl binds -j` (76 atajos en este equipo).
  Trae modificadores (`modmask`), tecla, submap, flags (`locked`,
  `repeat`, `mouse`…) y `description`.
- **Vista:** tabla agrupada por categoría (apps, ventanas, espacios,
  sesión, multimedia), con buscador por tecla o descripción. Los
  modificadores se muestran legibles (`64` → `Super`).
- **Extras:** exportar a Markdown (cheatsheet) y abrir `hyprland.lua` en
  la línea del atajo.

**Riesgo conocido — config en Lua:** con `hyprland.lua`, `hyprctl binds`
no dice qué ejecuta cada atajo: devuelve
`dispatcher = "HL.Dispatcher(exec_cmd)"` y un número como `arg`. Además,
ninguno de los atajos actuales tiene descripción. Opciones, en orden de
preferencia:

1. Añadir descripciones en la config (comprobar si `hl.bind(keys, dsp,
   opts)` acepta una descripción en `opts`; el helper `b()` de
   `hyprland.lua` ya reenvía `opts`).
2. Leer `hyprland.lua` como texto para mostrar la línea de cada atajo
   (frágil: depende de cómo esté escrita la config).
3. Mostrar solo tecla + descripción y marcar los que no tienen.

**Listo cuando:** se ven todos los atajos con modificadores legibles,
el buscador filtra al momento, los que no tienen descripción aparecen
marcados, y hay tests del parser de `hyprctl binds -j` con datos de
ejemplo.

## Fase 2 — v0.6.0: Sistema y mantenimiento ✅

> Hecha (módulo **System**, `waybar-toolkit -s`). Pendiente opcional: indicador
> de reinicio pendiente en Waybar.

**Objetivo:** detectar y arreglar desde la GUI los problemas que hoy
obligan a ir a la terminal. Es la parte más propia del proyecto: no hay
otra herramienta que lo junte.

- **Reinicio pendiente:** avisar cuando el kernel en uso (`uname -r`)
  no tiene módulos en `/usr/lib/modules` (kernel actualizado sin
  reiniciar). Ese caso rompió el montaje NTFS y la red de Docker el
  2026-12-11. Opcional: un indicador en Waybar.
- **Discos:** lista de particiones (`lsblk -J`) con tipo, etiqueta,
  uso y punto de montaje; montar/desmontar con `udisksctl`; activar
  "montar al arrancar" (entrada en `/etc/fstab` con `nofail` y
  `x-systemd.device-timeout`, copia de seguridad previa y validación
  con `findmnt --verify`).
- **Actualizaciones:** número de paquetes pendientes (`checkupdates`,
  del paquete `pacman-contrib`, que hoy **no está instalado**).
- **Servicios:** estado de servicios pesados (Ollama, Docker…) con
  encender/apagar, reutilizando la idea de `svc` de linux-utils.

**Listo cuando:** el aviso de reinicio pendiente se puede probar con
datos simulados, la entrada de fstab que se genera es idéntica a la que
se hizo a mano para DATA, y ninguna acción con root se ejecuta sin
mostrar antes el comando.

## Fase 3 — v0.7.0: Controles rápidos ✅

> Hecha (módulo **Quick Controls**, `waybar-toolkit -q`). La luz nocturna
> necesita `hyprsunset` (dependencia opcional).

**Objetivo:** lo que se cambia varias veces al día, en un sitio.

- **Audio:** salida y entrada por defecto, volumen por dispositivo
  (`wpctl`, ya instalado).
- **Perfil de energía:** `powerprofilesctl` (instalado); conecta con el
  script `autoperfil` de linux-utils.
- **Luz nocturna:** `hyprsunset` (no instalado; sería dependencia
  opcional).
- Wi-Fi y Bluetooth quedan fuera: ya los cubren nettui y blueman.

## Fase 4 — v0.8.0: Ajustes de Hyprland en vivo ✅

> Hecha (módulo **Hyprland Settings**, `waybar-toolkit -H`). Se guarda en
> `waybar_toolkit_settings.lua`, incluido al final de `hyprland.lua`.

**Objetivo:** cambiar gaps, bordes, redondeo, blur, sombras y
animaciones viendo el resultado al momento, como HyprMod o el Hyprland
Settings de ML4W.

- Aplicar con `hyprctl eval` (lo que ya funciona con la config Lua en
  el módulo de monitores).
- **"Make permanent"** reutilizando `monitors/persist.py`: escribir un
  archivo propio (`waybar_toolkit_settings.lua`) e incluirlo con
  `pcall(require, …)`, con copia de seguridad de `hyprland.lua`.
- Botón para volver a los valores de la config.

## Fase 5 — v0.9.0: Fondos de pantalla ✅

> Hecha (módulo **Wallpapers**, `waybar-toolkit -B`). Primero solo
> con hyprpaper; el soporte de awww se añadió después.

- Elegir carpeta, ver miniaturas y aplicar con `hyprpaper` (instalado);
  soporte opcional para swww/awww.
- Fondo por monitor y "hacer permanente" en la config de hyprpaper.

## Fase 6 — Apps de inicio ✅

> Hecha (módulo **Startup Apps**, `waybar-toolkit -a`).

- Lista lo que Hyprland arranca al iniciar sesión (bloque
  `hl.on("hyprland.start", …)` o `exec-once =`) con su estado actual.
- Activar/desactivar (comenta la línea), añadir y quitar, con copia de
  seguridad al guardar; iniciar, detener o ejecutar ahora.

## Fase 7 — Monitores nivel 2 ✅

> Hecha (Monitores → **🗂 Espacios y auto**).

- Asignar los espacios 1–10 a monitores (`hl.workspace_rule`), con atajo
  "1–5 / 6–10"; se guarda en la config y mueve los espacios existentes.
- Perfiles automáticos: Hyprland aplica el perfil cuyos monitores son
  exactamente los conectados, al conectar o desconectar una pantalla
  (manejadores `monitor.added`/`monitor.removed`, sin proceso aparte).

## Fase 8 — Waybar avanzado ✅

> Hecha (Waybar → pestañas **Catálogo** y **Estilo (CSS)**).

- Catálogo de ~20 módulos con ajustes predeterminados; no sobrescribe
  bloques que ya existan y avisa si falta algo (batería, pactl…).
- Editor de `style.css` con comprobación de errores, "Añadir regla" por
  módulo, guardar y aplicar con copia de seguridad, restaurar anterior.
- El guardado de `config.jsonc` ya conserva comentarios y formato.

## Fase 9 — Apariencia GTK ✅

> Hecha (módulo **Apariencia**, `waybar-toolkit -A`).

- Tema GTK 3, claro/oscuro, iconos, cursor (tema y tamaño) y fuentes.
- Se aplica en vivo (gsettings + portal) y se guarda en `settings.ini`,
  `~/.icons/default` y el cursor de `hyprland.lua`; botón Revertir y
  acceso directo a `nwg-look`.

## Fase 10 — Procesos: rendimiento y apps ✅

> Hecha (módulo **Processes**).

- La lista ya no se reconstruye en cada actualización: las filas se
  reutilizan y se actualizan en su sitio, y la lectura de `/proc` usa
  rutas de texto. La página abierta pasa de ~9 % de CPU (y creciendo con
  el tiempo) a ~1,5 %.
- Vista **Apps** (por defecto): una fila por app de Hyprland con icono,
  título y espacio de trabajo, sumando todos sus procesos; botones
  Mostrar (enfocar ventana) y Cerrar (cierre ordenado); "Otros procesos"
  agrupa lo que no tiene ventana.
- Hilos del kernel ocultos por defecto, botón de pausa, y prioridad
  (nice) y afinidad de CPU en el panel de detalles.

## Fase 11 — Recursos del sistema ✅

> Hecha (módulo **Resources**, `waybar-toolkit -r`). Ideas tomadas de
> Mission Center, Resources, btop y bottom.

- Página **Recursos**: procesador, memoria, discos (`/proc/diskstats`),
  red (`/proc/net/dev`), GPU, batería y todas las temperaturas.
- **GPU**: NVIDIA con `nvidia-smi` (uso, VRAM, temperatura, consumo y
  VRAM por proceso con `pmon`, porque el driver propietario no expone
  `fdinfo`); AMD/Intel por sysfs. Una NVIDIA dormida no se despierta.
- **Presión** (PSI) en CPU, memoria y disco, con explicación.
- Columna **Disco** por proceso en Procesos (`/proc/PID/io`).
- El tooltip del módulo de Waybar (`waybar-toolkit-stats`) añade
  temperaturas, GPU, disco, red y batería.

## Fase 12 — Inactividad y bloqueo ✅

> Hecha (módulo **Idle & Lock**, `waybar-toolkit -i`).

- Tiempos de **atenuar** (y brillo), **bloquear**, **apagar pantallas** y
  **suspender** (solo con batería opcional) en `hypridle.conf`, editando
  solo esas líneas y reiniciando hypridle; bloquear antes de suspender.
- **Pausa** temporal con `systemd-inhibit --what=idle` (hypridle la respeta).
- Muestra qué hace logind al **cerrar la tapa** (solo lectura, requiere root).

## Fase 13 — Diagnóstico ✅

> Hecha (módulo **Diagnostics**, `waybar-toolkit -D`). Nace de los problemas
> reales tras suspender con NVIDIA (pantalla interna en negro, Wi-Fi bloqueado).

- Revisa pantallas en reposo (DPMS), radios (rfkill), red, última
  suspensión, errores del driver gráfico, servicios fallidos (y distingue
  un "se inició dos veces" inofensivo), programas de la sesión, disco y
  reinicio pendiente.
- Arreglos de un clic cuando no hace falta root; si no, el comando a copiar.
- "Copiar informe" en texto plano.

## Fase 14 — Red y Bluetooth ✅

> Hecha (módulo **Network**, `waybar-toolkit -n`).

- Wi-Fi con `nmcli`: encender/apagar, red actual, redes cercanas,
  conectar (contraseña por stdin, nunca en la línea de comandos),
  desconectar y olvidar. Cable y VPN/WireGuard.
- Bluetooth con `bluetoothctl`: encender/apagar, dispositivos con batería,
  conectar/desconectar/olvidar, buscar y emparejar.

## Fase 15 — Módulo de Waybar para la inactividad ✅

> Hecha (`waybar-toolkit-idle`, en el catálogo de módulos como *Pause idle*).

- Taza de café en la barra: clic pausa hasta reanudar, clic derecho 1 hora,
  clic central abre Inactividad y bloqueo. Misma pausa que la página
  (`systemd-inhibit --what=idle`); se refresca al instante con `signal`.

## Más adelante (backlog)

- Editor de atajos (añadir, cambiar, borrar; detectar duplicados).
- Reglas de ventana desde la vista de Apps.
- Entrada: teclado, repetición, touchpad y ratón en vivo.
- Copias de seguridad: listar, comparar, restaurar y limpiar los `.bak-*`.
- Notificaciones, historial del portapapeles, paleta de comandos en el hub.
- Editar lo que hace la tapa (logind) con pkexec.

## Cómo se trabaja cada fase

1. Rama `feat/<fase>` desde `main`.
2. Backend sin GTK (testeable en CI sin PyGObject) + página GTK.
3. Tests del backend con datos simulados; prueba visual en Hyprland.
4. Entrada en `CHANGELOG.md` → PR → merge.
5. PR de versión → tag → release → `scripts/install-release.sh`.
