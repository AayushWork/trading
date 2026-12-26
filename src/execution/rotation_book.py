"""
Record of which live positions belong to the momentum rotation.

Kite holdings are account-wide, so the rotation must not sell shares you bought for other reasons. Only symbols
listed here (and still present in Kite) are managed by the rotation.
"""
import json
from pathlib import Path
from typing import Any, Dict, Optional

ROTATION_BOOK_PATH = Path(__file__).resolve().parents[2] / ".rotation_book.json"


def load_book(path: Optional[Path] = None) -> Dict[str, Any]:
    path = Path(path or ROTATION_BOOK_PATH)
    if not path.exists():
        return {"positions": {}, "last_executed": None}
    data = json.loads(path.read_text())
    return {"positions": {s: int(q) for s, q in data.get("positions", {}).items()}, "last_executed": data.get("last_executed")}


def save_book(book: Dict[str, Any], path: Optional[Path] = None) -> None:
    Path(path or ROTATION_BOOK_PATH).write_text(json.dumps(book, indent=2))
