"""Write docs/openapi.json, which the frontend types are generated from."""

import json
from pathlib import Path

from app.main import app

target = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
target.write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n")
print(f"Wrote {target}")
