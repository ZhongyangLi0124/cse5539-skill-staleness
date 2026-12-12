"""Build graded UI-change variants of a StressWeb site.

StressWeb ships five fixed perturbed copies of each site, and every one of
them is just the clean site with one <script> injected into
frontend/public/index.html.  We use the same hook, but with a change we
control along two independent knobs:

    severity  -- how hard the change hits an element        (0 .. 1)
    locus     -- *which* controls it hits                   (a target set)

Separating those two is what lets us compute, for any (skill, change) pair,

    overlap(skill, change) = |anchors(skill) & targets(change)| / |anchors(skill)|

i.e. the fraction of the steps a stored skill depends on that the change has
disturbed.  The headline experiment regresses skill benefit on that number.

Usage:
    python changes.py build  <base_site> <out_dir> --mode relabel --severity 1.0 \
                             --targets "button|bold" "button|new document"
    python changes.py list   <base_site>          # signatures seen in source
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import sys
from typing import Dict, List, Optional

SRC = pathlib.Path(__file__).resolve().parent
TEMPLATE = SRC / "probe_template.js"

MODES = ["none", "geom", "relabel", "relocate", "protocol", "interaction"]


def _copy_site(base: pathlib.Path, out: pathlib.Path) -> None:
    """Copy a site, symlinking node_modules instead of duplicating it."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for part in ("frontend", "backend"):
        src_part = base / part
        dst_part = out / part
        dst_part.mkdir(parents=True, exist_ok=True)
        for item in src_part.iterdir():
            src_item = src_part / item.name
            dst_item = dst_part / item.name
            if item.name == "node_modules":
                target = src_item.resolve()
                if target.exists():
                    os.symlink(target, dst_item)
            elif item.is_dir():
                shutil.copytree(src_item, dst_item, symlinks=True)
            else:
                shutil.copy2(src_item, dst_item)


_MARK_OPEN = "<!-- SW-PROBE -->"
_MARK_CLOSE = "<!-- /SW-PROBE -->"


def _strip_existing(html: str) -> str:
    """Remove a previously injected probe, and any StressWeb perturbation."""
    html = re.sub(
        re.escape(_MARK_OPEN) + r".*?" + re.escape(_MARK_CLOSE), "", html, flags=re.S
    )
    # upstream perturbations are a <style id="..."> plus a bare <script>; drop
    # everything between </title> and </head> that upstream added
    return html


def inject(html_path: pathlib.Path, config: Dict) -> None:
    html = html_path.read_text(encoding="utf-8")
    html = _strip_existing(html)
    js = TEMPLATE.read_text(encoding="utf-8").replace(
        "__SW_CONFIG__", json.dumps(config, ensure_ascii=False)
    )
    block = f"{_MARK_OPEN}\n<script>\n{js}\n</script>\n{_MARK_CLOSE}\n"
    if "</head>" in html:
        html = html.replace("</head>", block + "</head>", 1)
    else:  # pragma: no cover
        html = block + html
    html_path.write_text(html, encoding="utf-8")


def build_variant(
    base_site: pathlib.Path,
    out_dir: pathlib.Path,
    mode: str = "none",
    severity: float = 0.0,
    targets: Optional[List[str]] = None,
    relabel: Optional[Dict[str, str]] = None,
    seed: int = 1,
    name: str = "",
) -> pathlib.Path:
    assert mode in MODES, f"mode must be one of {MODES}"
    targets = targets or []
    config = {
        "mode": mode,
        "severity": severity,
        "targets": targets,
        "relabel": relabel or {},
        "seed": seed,
    }
    _copy_site(base_site, out_dir)
    inject(out_dir / "frontend" / "public" / "index.html", config)
    manifest = {
        "name": name or out_dir.name,
        "base_site": str(base_site),
        "mode": mode,
        "severity": severity,
        "targets": targets,
        "relabel": relabel or {},
        "seed": seed,
    }
    (out_dir / "sw_change.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return out_dir


# --------------------------------------------------------------------------
# A cheap static scan of the React source, used only to propose candidate
# targets to a human / to the demo miner.  The authoritative catalogue comes
# from the probe at run time (sessionStorage __sw_catalog__).
# --------------------------------------------------------------------------
_BTN_TEXT = re.compile(r"<button[^>]*>\s*([^<>{}][^<>]{0,40}?)\s*</button>", re.S)
_LABEL = re.compile(r"(?:aria-label|title)=\"([^\"]{1,40})\"")


def scan_signatures(base_site: pathlib.Path) -> Dict[str, int]:
    out: Dict[str, int] = {}
    src = base_site / "frontend" / "src"
    for path in src.rglob("*.js"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for m in _BTN_TEXT.finditer(text):
            t = " ".join(m.group(1).split()).lower()[:60]
            if t and not t.startswith("{"):
                out["button|" + t] = out.get("button|" + t, 0) + 1
        for m in _LABEL.finditer(text):
            t = " ".join(m.group(1).split()).lower()[:60]
            if t and "{" not in t:
                out["button|" + t] = out.get("button|" + t, 0) + 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build")
    b.add_argument("base_site")
    b.add_argument("out_dir")
    b.add_argument("--mode", default="none", choices=MODES)
    b.add_argument("--severity", type=float, default=1.0)
    b.add_argument("--targets", nargs="*", default=[])
    b.add_argument("--relabel", default="{}", help="JSON object signature->new text")
    b.add_argument("--seed", type=int, default=1)

    s = sub.add_parser("list")
    s.add_argument("base_site")

    args = ap.parse_args()
    if args.cmd == "build":
        out = build_variant(
            pathlib.Path(args.base_site).resolve(),
            pathlib.Path(args.out_dir).resolve(),
            mode=args.mode,
            severity=args.severity,
            targets=args.targets,
            relabel=json.loads(args.relabel),
            seed=args.seed,
        )
        print(out)
    else:
        sigs = scan_signatures(pathlib.Path(args.base_site).resolve())
        for k, v in sorted(sigs.items(), key=lambda kv: -kv[1]):
            print(f"{v:4d}  {k}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
