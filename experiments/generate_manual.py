"""Generate USER_MANUAL.md from core/user_guide.py so manual and app stay identical."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.user_guide import render_user_manual_markdown  # noqa: E402


def main() -> None:
    """Write USER_MANUAL.md at the repository root."""
    out_path = ROOT / "USER_MANUAL.md"
    content = render_user_manual_markdown()
    out_path.write_text(content, encoding="utf-8")
    print(f"Wrote {out_path} ({len(content.splitlines())} lines)")


if __name__ == "__main__":
    main()
