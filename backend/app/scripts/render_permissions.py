"""Write docs/permissions.md from app/auth/permissions.py."""
from pathlib import Path

from app.auth.permissions import render_markdown

OUT = Path(__file__).resolve().parents[3] / "docs" / "permissions.md"

if __name__ == "__main__":
    OUT.write_text(render_markdown(), encoding="utf-8")
    print(f"Wrote {OUT}")
