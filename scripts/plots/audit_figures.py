"""Post-render audit: page size, ratio, fonts, annotation calls, hardcoded style, id leak, caption/manifest names.
Run: cd scripts/plots && uv run --with matplotlib --with numpy --with pandas python audit_figures.py
"""
import json, re, subprocess
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
FIG = ROOT / "figures"
man = json.load(open(FIG / "manifest.json"))
ID = re.compile(r"\b(?:RR|SC|WR|RP|RQ)-\d+\w*\b|\bD\d+[a-z]?\b|GATE")
ANN = re.compile(r"\.(text|annotate|bar_label|arrow)\(|FancyArrow|ConnectionPatch|axvspan|axhspan|suptitle|set_title")
HEX = re.compile(r"#[0-9a-fA-F]{6}\b|color=\"[a-z]+\"")
for s in man["slots"]:
    stem = s["stem"]
    for o in s["outputs"]:
        assert (ROOT / o).exists(), "manifest output missing: " + o
    cap = (FIG / "captions" / (stem + ".txt")).read_text()
    print(stem, "caption id hits:", ID.findall(cap))
    if s["kind"] != "data":
        continue
    info = subprocess.run(["pdfinfo", str(FIG / (stem + ".pdf"))], capture_output=True, text=True).stdout
    w, h = map(float, re.search(r"Page size:\s+([\d.]+) x ([\d.]+)", info).groups())
    fonts = subprocess.run(["pdffonts", str(FIG / (stem + ".pdf"))], capture_output=True, text=True).stdout
    bad = [l for l in fonts.splitlines()[2:] if re.search(r"DejaVu|^CM|Cm", l)]
    src = (ROOT / "scripts" / "plots" / (stem + ".py")).read_text()
    print("  page %.3f x %.3f pt ratio %.4f fonts_ok %s annotation_hits %d hardcoded_style_hits %d script_ids %s" % (
        w, h, w / h, not bad and len(fonts.splitlines()) > 2, len(ANN.findall(src)), len(HEX.findall(src)), ID.findall(src)))
