"""Record the example gallery for the web page: diagnostics, inferred types and CFG states.

    python bench/record_gallery.py      # writes web/src/gallery.json
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from quoinstone.driver import check_paths  # noqa: E402
from quoinstone.trace import trace_json  # noqa: E402

TITLES = {
    "narrowing": "Narrowing",
    "generics": "Generics",
    "protocols": "Protocols and overrides",
    "typeddict_literals": "TypedDict and Literal",
    "inference": "Return and lambda inference",
    "hindley_milner": "Hindley-Milner mode",
}


def main() -> int:
    os.chdir(ROOT)
    out = []
    for stem, title in TITLES.items():
        rel = f"examples/{stem}.py"
        hm = stem == "hindley_milner"
        res = check_paths([Path(rel)], hm=hm, trace=True)
        data = trace_json(res, rel)
        data["title"] = title
        data["source"] = (ROOT / rel).read_text()
        data["command"] = f"quoinstone check {'--hm ' if hm else ''}{rel}"
        out.append(data)
    dest = ROOT / "web" / "src" / "gallery.json"
    dest.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(f"wrote {dest.relative_to(ROOT)}: {len(out)} programs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
