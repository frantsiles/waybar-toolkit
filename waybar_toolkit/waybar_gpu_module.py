"""Waybar text module that prints GPU temperature, usage and memory."""

from __future__ import annotations

import logging
from typing import Any

try:
    from waybar_toolkit.monitors.gpu_backend import GPUBackend
except ImportError:
    # Fallback simple si el entorno de Waybar no puede resolver la importación
    logging.error(
        "Could not import GPUBackend. "
        "Ensure the project structure and PYTHONPATH are correct."
    )
    GPUBackend = None  # type: ignore[assignment,misc]

NA = "N/A"


def format_gpu_info(info: dict[str, Any]) -> str:
    """Format GPUBackend.get_gpu_info() output as a one-line Waybar label."""
    details = info.get("details")
    if not isinstance(details, dict):
        return "⚡ GPU: Datos no disponibles"

    parts = []
    temp = str(details.get("temperature", NA))
    usage = str(details.get("usage", NA))
    mem = str(details.get("memory", NA))
    if temp != NA:
        parts.append(temp)
    if usage != NA:
        parts.append(f"Uso: {usage}")
    if mem != NA:
        parts.append(f"Mem: {mem}")

    if not parts:
        return "⚡ GPU: Datos no disponibles"
    return "⚡ GPU: " + " | ".join(parts)


def get_gpu_info_for_waybar() -> str:
    """Obtiene la información de la GPU y la formatea para Waybar."""
    if GPUBackend is None:
        return "GPU: Error"

    try:
        return format_gpu_info(GPUBackend().get_gpu_info())
    except Exception as e:
        logging.error("Error al obtener info de GPU: %s", e)
        return "⚡ GPU: Fallo"


def main() -> None:
    """Imprime el resultado formateado a stdout (llamado por Waybar)."""
    print(get_gpu_info_for_waybar())


if __name__ == "__main__":
    main()
