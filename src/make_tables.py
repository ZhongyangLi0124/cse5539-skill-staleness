"""Render a run's analysis into LaTeX fragments the report \\input's.

    python src/make_tables.py pilot1 --out report/

writes report/tab_ladder.tex, report/tab_contrasts.tex and
report/numbers.tex (macros for inline figures), so no number in the report is
typed by hand.
"""

from __future__ import annotations

import argparse
import math
import pathlib
import sys

SRC = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
from analyze import report  # noqa: E402

# Short headers: the ladder table has to fit one ACL column, and the long
# forms ran off the page edge.
ARM_LABEL = {
    "C1": "C1 none",
    "C2R1": "C2 grnd",
    "C2R2": "C2 sem",
    "C2R3": "C2 grd",
    "C3": "C3 refl",
    "C4": "C4 rep",
}
LEVEL_NOTE = {
    "L0": "clean",
    "L1": "off-path",
    "L2": "half on-path",
    "L3": "all on-path",
}


def _n(x: float, nd: int = 3) -> str:
    return "--" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{nd}f}"


def ladder_table(rep) -> str:
    arms = rep["arms"]
    lines = [
        "{\\footnotesize\\setlength{\\tabcolsep}{3.5pt}",
        "\\begin{tabular}{@{}ll" + "r" * len(arms) + "@{}}",
        "\\toprule",
        "rung & $o$ & " + " & ".join(ARM_LABEL.get(a, a) for a in arms) + " \\\\",
        "\\midrule",
    ]
    for lv in rep["levels"]:
        cells = [rep["cells"].get(f"{lv}/{a}") for a in arms]
        ov = next((c["overlap"] for c in cells if c), float("nan"))
        row = f"{lv} ({LEVEL_NOTE.get(lv, '')}) & {_n(ov, 2)}"
        for c in cells:
            row += " & " + (_n(c["sr"], 2) if c else "--")
        lines.append(row + " \\\\")
    lines += ["\\bottomrule", "\\end{tabular}}"]
    return "\n".join(lines)


def contrast_table(rep) -> str:
    lines = [
        "{\\footnotesize\\setlength{\\tabcolsep}{3.5pt}",
        "\\begin{tabular}{@{}lrrr@{}}",
        "\\toprule",
        "contrast & $\\Delta$ & 95\\% CI & $p$ \\\\",
        "\\midrule",
    ]
    # Short labels and a compact interval: the long forms ran past the column
    # edge in the two-column layout.
    pretty = {
        "repair_gain_C4_vs_C2R1": "C4 $-$ C2 grnd",
        "representation_gain_C2R2_vs_C2R1": "C2 sem $-$ C2 grnd",
        "guarded_gain_C2R3_vs_C2R1": "C2 grd $-$ C2 grnd",
        "reflexion_gain_C3_vs_C2R1": "C3 $-$ C2 grnd",
    }
    for key, v in rep["contrasts"].items():
        name, _, scope = key.partition("@")
        label = pretty.get(name, name.replace("_", " "))
        label += ", all" if scope == "all" else ", stale"
        pstr = "--" if v.get("underpowered") else f"{v['p']:.2f}"
        lines.append(
            f"{label} & {v['delta']:+.3f} & [{v['lo']:.2f}, {v['hi']:.2f}] & {pstr} \\\\"
        )
    lines += ["\\bottomrule", "\\end{tabular}}"]
    return "\n".join(lines)


def macros(rep) -> str:
    r = rep["benefit_vs_overlap"]
    # runs whose name starts with "_" are fixtures, not experiments; make the
    # report say so loudly rather than let placeholder numbers pass as results
    provisional = rep["run"].startswith("_")
    out = [
        "\\newcommand{\\runname}{" + rep["run"].replace("_", "\\_") + "}",
        "\\newcommand{\\provisional}{"
        + ("\\textbf{[SYNTHETIC FIXTURE -- NOT RESULTS]}" if provisional else "")
        + "}",
    ]
    out += [
        f"\\newcommand{{\\nEpisodes}}{{{rep['n_episodes']}}}",
        f"\\newcommand{{\\nQueries}}{{{max((c['n_queries'] for c in rep['cells'].values()), default=0)}}}",
        f"\\newcommand{{\\slopeB}}{{{_n(r['slope'])}}}",
        f"\\newcommand{{\\slopeLo}}{{{_n(r['lo'])}}}",
        f"\\newcommand{{\\slopeHi}}{{{_n(r['hi'])}}}",
        f"\\newcommand{{\\ostar}}{{{_n(r.get('zero_crossing'), 2)}}}",
    ]
    # TeX control sequences may not contain digits, so L0 -> Lzero etc.
    words = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four"}
    for lv, b in rep["benefit_by_level"].items():
        tag = "".join(words.get(ch, ch) for ch in lv)
        out.append(f"\\newcommand{{\\B{tag}}}{{{b['delta']:+.3f}}}")
        out.append(f"\\newcommand{{\\B{tag}CI}}{{[{b['lo']:+.3f}, {b['hi']:+.3f}]}}")
        out.append(f"\\newcommand{{\\B{tag}p}}{{{_n(b['p'])}}}")
        out.append(f"\\newcommand{{\\B{tag}o}}{{{_n(b.get('overlap'), 2)}}}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--out", default="report")
    ap.add_argument("--field", default="success")
    args = ap.parse_args()

    rep = report(args.run, args.field)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "tab_ladder.tex").write_text(ladder_table(rep) + "\n", encoding="utf-8")
    (out / "tab_contrasts.tex").write_text(contrast_table(rep) + "\n", encoding="utf-8")
    (out / "numbers.tex").write_text(macros(rep) + "\n", encoding="utf-8")
    print(f"wrote tab_ladder.tex, tab_contrasts.tex, numbers.tex from {rep['n_episodes']} episodes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
