"""Servidor MCP generico: carga las skills que recibe por argv y expone sus tools.

El host lanza un proceso de este server por cada grupo de skills con la misma
declaracion de dependencias (ver src/modules/skills.py): las skills con deps
identicas comparten entorno y proceso (deps identicas no pueden chocar), y una
skill cuya declaracion cambia queda aislada en su propio entorno sin poder
romper a las demas. Este archivo corre DENTRO del contenedor, con el python del
entorno de su grupo."""

import importlib.util
import os
import sys
from pathlib import Path

from mcp.server import FastMCP

# Punto de montaje DENTRO del contenedor; sobreescribible por env para desarrollo en el host
SKILLS_DIR = Path(os.environ.get("MCP_SKILLS_DIR", "/opt/mcp/skills"))

mcp = FastMCP("sentinel-skills")


def load_skills(server: FastMCP, filenames: list[str], skills_dir: Path = SKILLS_DIR) -> None:
    for filename in filenames:
        filepath = skills_dir / filename
        try:
            # Importamos el archivo
            spec = importlib.util.spec_from_file_location(filepath.stem, filepath)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            # Como cada skill debe tener una funcion 'register(mcp)', lo comprobamos
            if hasattr(module, "register"):
                module.register(server)
            else:
                print(f"Skill '{filename}' no define register(mcp), ignorada", file=sys.stderr)
        except Exception as e:
            # Si una skill falla al cargar, no se cae todo el server, y lo escupimos por stderr para debug
            print(f"Error cargando skill '{filename}': {e}", file=sys.stderr)


if __name__ == "__main__":
    load_skills(mcp, sys.argv[1:])
    mcp.run(transport="stdio")
