# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp"]
# ///
"""Skill de ejemplo: documenta el contrato que debe cumplir cada skill.

Cada archivo .py de esta carpeta declara sus dependencias en la cabecera
PEP 723 y expone una funcion `register(mcp)` que registra sus tools con
@mcp.tool(). En el host, uv construye un entorno aislado por cada declaracion
de dependencias distinta: las skills con deps identicas comparten entorno y
proceso, y una skill que cambie su declaracion pasa sola a un entorno nuevo,
sin afectar a las demas. Los entornos se montan read-only dentro del sandbox
(ver src/modules/skills.py)."""

from mcp.server import FastMCP


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def word_count(text: str) -> int:
        """Cuenta las palabras de un texto."""
        return len(text.split())
