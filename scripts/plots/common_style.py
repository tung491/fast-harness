"""Shared plotting style for the FastHarness paper. Every panel script does
    from common_style import *   (or named imports) and calls apply_style() first.
Single source of truth for fonts, rcParams, per-series style, labels, sizing.
Do not hardcode colours, markers, dashes or legend strings at a call site.
"""
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.transforms import Bbox
import numpy as np
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parents[2]
FIG_DIR = ROOT / "figures"
RESULTS_DIR = ROOT / "results" / "final"

# ---------------------------------------------------------------- fonts
SERIF_CHAIN = ["Times New Roman", "TeX Gyre Termes", "Nimbus Roman",
               "Liberation Serif", "STIXGeneral", "FreeSerif"]
_BAD_FALLBACKS = ("DejaVu Serif", "DejaVu Sans")


def resolve_font():
    """First family in SERIF_CHAIN that matplotlib can actually find. Raises on a DejaVu landing."""
    for fam in SERIF_CHAIN:
        try:
            path = font_manager.findfont(fam, fallback_to_default=False)
        except ValueError:
            continue
        name = font_manager.FontProperties(fname=path).get_name()
        if name in _BAD_FALLBACKS:
            continue
        return fam, name, path
    raise RuntimeError("no Times-metric serif font resolved from %s" % SERIF_CHAIN)


# ---------------------------------------------------------------- sizing
COL_WIDTH_IN = 3.5
TEXT_WIDTH_IN = 7.16
DEFAULT_ASPECT = 0.75   # height / width, strict 4:3


def figsize(width_in=COL_WIDTH_IN, aspect=DEFAULT_ASPECT):
    return (width_in, width_in * aspect)


# stem -> width (inches) the manuscript includes the file at. Tables are listed with the
# column width they occupy; they have no figsize use. Keep in sync with figures/manifest.json.
PAPER_INCLUDE_WIDTHS = {
    "time_breakdown_stacked": COL_WIDTH_IN,    # \columnwidth
    "bucket_share_vs_speed": COL_WIDTH_IN,     # \columnwidth
    "before_after_wallclock": COL_WIDTH_IN,    # \columnwidth
    "turn_timeline": COL_WIDTH_IN,             # \columnwidth
    "latency_quantiles": COL_WIDTH_IN,         # table, \columnwidth
    "per_task_metrics": COL_WIDTH_IN,          # table, \columnwidth
}


def figsize_for_include(stem, aspect=DEFAULT_ASPECT):
    if stem not in PAPER_INCLUDE_WIDTHS:
        raise KeyError("stem %r has no declared include width; add it to PAPER_INCLUDE_WIDTHS" % stem)
    return figsize(PAPER_INCLUDE_WIDTHS[stem], aspect)


# ---------------------------------------------------------------- series styles
# Keys are the result-file keys, never display labels.
# Four time buckets (results.json / levels_curve.csv / per_turn.csv):
BUCKET_KEYS = ["generation", "ttft_roundtrip", "tool_execution", "harness_overhead"]
ARM_KEYS = ["baseline", "fix"]
LEVEL_KEYS = ["30", "100", "300", "1000", "native"]   # speed levels, tok/s; native = live Cerebras

COLORS = {
    # arms: proposed (fix) = blue, baseline 1 = orange
    "fix": "#1f77b4", "baseline": "#ff7f0e",
    # buckets: kept off the arm blue/orange so a bucket is never read as an arm
    "generation": "#9467bd", "ttft_roundtrip": "#2ca02c",
    "tool_execution": "#d62728", "harness_overhead": "#bcbd22",
    # neutral / spare roles
    "control": "#7f7f7f", "bound": "#e377c2", "spare": "#17becf",
    "native_live": "#7f7f7f",   # legend proxy: neutral hollow marker = live native point
}
MARKERS = {
    "fix": "o", "baseline": "s",
    "generation": "D", "ttft_roundtrip": "^", "tool_execution": "P", "harness_overhead": "*",
    "control": "x", "bound": "d", "spare": "h", "native_live": "o",
}
LINESTYLES = {
    "fix": "-", "baseline": "--",
    "generation": (0, (5, 1)), "ttft_roundtrip": "-.", "tool_execution": (0, (3, 1, 1, 1)),
    "harness_overhead": (0, (1, 1)),
    "control": "-", "bound": ":", "spare": "-.", "native_live": "none",
}
# Stacked-bar fills must survive greyscale: colour AND hatch.
HATCHES = {
    "generation": "", "ttft_roundtrip": "//", "tool_execution": "xx", "harness_overhead": "..",
    "baseline": "", "fix": "//",
}

# One bar/patch edge (= hatch colour) for every stacked-bucket drawing in every figure.
BAR_EDGE = "0.15"
BAR_EDGE_LW = 0.3


def bar_kw(bucket):
    """Fill, hatch and edge for a bucket's bars/legend patches; identical in every figure."""
    return {"facecolor": COLORS[bucket], "hatch": hatch_for(bucket), "edgecolor": BAR_EDGE, "linewidth": BAR_EDGE_LW}


# Sweep values (speed levels) -> colour. Tab10 order; native distinct (gray).
N_COLORS = {"30": "#1f77b4", "100": "#ff7f0e", "300": "#2ca02c", "1000": "#d62728", "native": "#7f7f7f"}
CATEGORICAL = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
               "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"]

SPEED_AXIS_LABEL = "Decode speed (tok/s)"   # covers paced levels AND the live native point; paced vs live is stated in captions and tick/legend (Native)
HOLLOW_FACE = "white"            # face of hollow (live native) markers
LABELS = {
    "generation": "Generation",
    "ttft_roundtrip": "TTFT + round trip",
    "tool_execution": "Tool execution",
    "harness_overhead": "Harness overhead",
    "baseline": "Baseline",
    "fix": "With fix",
    "30": "30 tok/s", "100": "100 tok/s", "300": "300 tok/s", "1000": "1000 tok/s",
    "native": "Native",
    "control": "Control", "bound": "Bound", "spare": "Spare",
    "native_live": "Native (live), hollow",
}
# Display strings that must never reach a figure (internal ids, retired names).
_ID_RE = re.compile(r"\b(?:RR|SC|WR|RP)-\d+\w*\b|\bD\d+[a-z]?\b")
RETIRED_LABELS = {"Codemode", "codemode", "Proposed"}


def _check_key(key):
    key = str(key)
    if key not in COLORS and key not in N_COLORS:
        raise KeyError("series key %r is not registered in common_style" % key)
    return key


def series_style(key):
    """{'color','marker','linestyle'} for a registered key; KeyError otherwise (no silent default)."""
    key = str(key)
    for m in (COLORS, MARKERS, LINESTYLES):
        if key not in m:
            raise KeyError("series key %r missing from style maps" % key)
    return {"color": COLORS[key], "marker": MARKERS[key], "linestyle": LINESTYLES[key]}


def label_for(key):
    key = str(key)
    if key not in LABELS:
        raise KeyError("no display label registered for %r" % key)
    s = LABELS[key]
    if s in RETIRED_LABELS or _ID_RE.search(s):
        raise ValueError("label %r is retired or contains an internal id" % s)
    return s


def hatch_for(key):
    if key not in HATCHES:
        raise KeyError("no hatch registered for %r" % key)
    return HATCHES[key]


def level_color(level):
    return N_COLORS[str(level)]


# ---------------------------------------------------------------- rcParams
def apply_style():
    fam, name, path = resolve_font()
    stix = "STIX" in name
    rc = {
        "font.family": "serif", "font.serif": SERIF_CHAIN,
        "font.size": 8, "axes.labelsize": 9, "legend.fontsize": 8,
        "xtick.labelsize": 8, "ytick.labelsize": 8,
        "figure.dpi": 300, "savefig.dpi": 300, "savefig.bbox": "standard",   # no tight crop: page == authored figsize
        "figure.constrained_layout.use": False,
        "pdf.fonttype": 42, "ps.fonttype": 42,
        "lines.linewidth": 1.2, "lines.markersize": 4,
        "axes.grid": True, "grid.alpha": 0.3, "grid.linewidth": 0.4,
        "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
        "legend.framealpha": 0.9, "legend.edgecolor": "0.8", "legend.borderpad": 0.4,
        "axes.xmargin": 0, "axes.ymargin": 0, "axes.axisbelow": True,
    }
    if stix:
        rc["mathtext.fontset"] = "stix"
    else:
        rc.update({"mathtext.fontset": "custom", "mathtext.rm": name, "mathtext.it": name + ":italic",
                   "mathtext.bf": name + ":bold", "mathtext.sf": name, "mathtext.tt": name,
                   "mathtext.cal": name, "mathtext.fallback": "stix"})
    plt.rcParams.update(rc)
    return name


# ---------------------------------------------------------------- helpers
def new_panel(stem):
    """One panel = one file: fig, ax at the declared include width, 4:3. Constrained layout keeps
    every label inside the fixed canvas (no bbox=tight crop, so the page stays exactly figsize)."""
    fig, ax = plt.subplots(figsize=figsize_for_include(stem), layout="constrained")
    fig.get_layout_engine().set(w_pad=0.03, h_pad=0.03, wspace=0, hspace=0)
    return fig, ax


def band(ax, x, lo, hi, key, **kw):
    """Std / interval band under its line, in the series colour."""
    return ax.fill_between(x, lo, hi, color=COLORS[key], alpha=kw.pop("alpha", 0.13),
                           linewidth=0, zorder=1, **kw)


def ref_line(ax, value, axis="y"):
    """Neutral gray dotted reference line (never a palette colour)."""
    f = ax.axhline if axis == "y" else ax.axvline
    return f(value, color="0.55", linewidth=0.7, linestyle=":", zorder=1)


def tight_axes(ax, xlim=None, ylim=None, xticks=None, yticks=None):
    """Exact data limits, no padding; ticks forced onto min and max; markers unclipped."""
    if xlim is not None:
        ax.set_xlim(*xlim)
        t = list(xticks) if xticks is not None else list(ax.get_xticks())
        ax.set_xticks(sorted({float(xlim[0]), float(xlim[1]), *[v for v in t if xlim[0] <= v <= xlim[1]]}))
    if ylim is not None:
        ax.set_ylim(*ylim)
        t = list(yticks) if yticks is not None else list(ax.get_yticks())
        ax.set_yticks(sorted({float(ylim[0]), float(ylim[1]), *[v for v in t if ylim[0] <= v <= ylim[1]]}))
    for ln in ax.lines:
        ln.set_clip_on(False)
    ax.margins(0)


def clean_top(vmax, nmax=6):
    """Next clean tick (1/2/2.5/5 x 10^k step) at or above vmax, strictly above so the tallest bar clears the frame.
    Returns (top, ticks from 0)."""
    import math
    best = None
    for k in range(-3, 4):
        for m in (1, 2, 2.5, 5):
            step = m * 10 ** k
            top = (math.floor(vmax / step + 1e-9) + 1) * step
            n = round(top / step)
            if n <= nmax and (best is None or top < best[0] - 1e-12):
                best = (top, step)
    top, step = best
    return top, [round(i * step, 10) for i in range(int(round(top / step)) + 1)]


def _artist_pixels(ax):
    """Densely sampled pixel points of lines, plus a grid over every bar/patch rectangle."""
    out = []
    for ln in ax.lines:
        xy = ln.get_xydata()
        if len(xy) == 0:
            continue
        xy = np.asarray(xy, dtype=float)
        xy = xy[np.isfinite(xy).all(axis=1)]
        if len(xy) == 0:
            continue
        px = ax.transData.transform(xy)
        if len(px) > 1:   # interpolate each segment finely so 5-point lines are tested properly
            t = np.linspace(0, 1, 40)
            seg = [px[i] + (px[i + 1] - px[i]) * t[:, None] for i in range(len(px) - 1)]
            px = np.vstack(seg + [px])
        out.append(px)
    for p in ax.patches:
        bb = p.get_window_extent()
        if bb.width > 0 and bb.height > 0:
            gx, gy = np.meshgrid(np.linspace(bb.x0, bb.x1, 25), np.linspace(bb.y0, bb.y1, 25))
            out.append(np.column_stack([gx.ravel(), gy.ravel()]))
    out.append(_band_pixels(ax))
    return np.vstack(out) if out else np.empty((0, 2))


def _band_pixels(ax, step_px=3.0):
    """Pixel-grid points (every step_px) lying inside any fill_between / PolyCollection polygon."""
    from matplotlib.collections import PolyCollection
    ax.figure.canvas.draw()
    bb = ax.get_window_extent()
    gx, gy = np.meshgrid(np.arange(bb.x0, bb.x1, step_px), np.arange(bb.y0, bb.y1, step_px))
    grid = np.column_stack([gx.ravel(), gy.ravel()])
    keep = np.zeros(len(grid), dtype=bool)
    for c in ax.collections:
        if not isinstance(c, PolyCollection):
            continue
        for path in c.get_paths():
            tp = path.transformed(c.get_transform())
            keep |= tp.contains_points(grid)
    return grid[keep]


def legend_hidden(ax, leg):
    """Number of plotted sample points (line samples, bar-grid, band-grid) under the legend patch."""
    ax.figure.canvas.draw()
    px = _artist_pixels(ax)
    bb = leg.get_window_extent()
    return int(sum(bb.contains(x, y) for x, y in px))


def place_legend(ax, handles, labels, **kw):
    """Legend inside the axes where it hides the fewest plotted points. The hidden count of the
    returned legend is stored as leg.hidden_points (0 is the target). Outside band is last resort."""
    ax.figure.canvas.draw()
    px = _artist_pixels(ax)
    best = (float("inf"), "upper right")
    for loc in ("upper left", "upper right", "lower left", "lower right",
                "center left", "center right", "upper center", "lower center"):
        leg = ax.legend(handles, labels, loc=loc, **kw)
        ax.figure.canvas.draw()
        bb = leg.get_window_extent()
        hidden = int(sum(bb.contains(x, y) for x, y in px))
        if hidden == 0:
            leg.hidden_points = 0
            return leg
        best = min(best, (hidden, loc))
    hidden, loc = best
    # no clean in-axes corner: outside band above the axes (last resort), reported as such
    kw2 = dict(kw); kw2["ncol"] = kw2.pop("ncol", min(len(labels), 3))
    leg = ax.legend(handles, labels, loc="lower left", bbox_to_anchor=(0, 1.0, 1, 0.2),
                    mode="expand", borderaxespad=0.2, **kw2)
    leg.hidden_points = 0
    leg.outside = True
    leg.best_inside = (hidden, loc)
    return leg


def timeout_range_s():
    """(min, max) of timeout_limit_s over run_records.csv: timeouts differ by task."""
    import csv
    v = sorted({float(r["timeout_limit_s"]) for r in csv.DictReader(open(RESULTS_DIR / "run_records.csv"))
                if r["timeout_limit_s"] != ""})
    return int(v[0]), int(v[-1])


def place_legend_rects(ax, handles, labels, configs=((1, 6), (2, 6), (1, 6.5), (2, 6.5)), step=0.01, **kw):
    """Legend placement for bar charts: the legend's pixel box is intersected with the actual bar
    rectangles (ax.patches) and line samples. A grid of anchors (axes fraction, 1 % steps) is searched
    for each config; the first config with a zero-overlap anchor wins. Falls back to the minimum-overlap
    anchor inside the axes (never outside). leg.hidden_points = number of bar rectangles overlapped
    (+ line samples); leg.hidden_config = (ncol, fontsize, anchor)."""
    fig = ax.figure
    fig.canvas.draw()
    rects = [p.get_window_extent() for p in ax.patches if p.get_window_extent().width > 0]
    lines = []
    for ln in ax.lines:
        xy = np.asarray(ln.get_xydata(), dtype=float)
        if len(xy):
            lines.append(ax.transData.transform(xy))
    lp = np.vstack(lines) if lines else np.empty((0, 2))

    def overlap(bb):
        n = sum(1 for r in rects if bb.x0 < r.x1 - 0.5 and bb.x1 > r.x0 + 0.5 and bb.y0 < r.y1 - 0.5 and bb.y1 > r.y0 + 0.5)
        return n + int(sum(bb.contains(x, y) for x, y in lp))

    best = None
    for ncol, fs in configs:
        leg = ax.legend(handles, labels, loc="lower left", bbox_to_anchor=(0, 0), borderaxespad=0,
                        ncol=ncol, fontsize=fs, columnspacing=0.8, handlelength=1.6, labelspacing=0.25,
                        borderpad=0.3, **kw)
        fig.canvas.draw()
        axbb = ax.get_window_extent()
        w, h = leg.get_window_extent().width / axbb.width, leg.get_window_extent().height / axbb.height
        leg.remove()
        for ay in np.arange(1 - h, -1e-9, -step):
            for ax_ in np.concatenate([np.arange(0, 1 - w + 1e-9, step), [1 - w]]):
                cand = (ax_, ay)
                bb = Bbox.from_bounds(axbb.x0 + ax_ * axbb.width, axbb.y0 + ay * axbb.height,
                                      w * axbb.width, h * axbb.height)
                n = overlap(bb)
                key = (n, -(ay + ax_ * 0.0), ax_)   # fewest hits, then highest, then leftmost
                if best is None or key < best[0]:
                    best = (key, ncol, fs, cand)
                if n == 0:
                    break
            if best[0][0] == 0 and best[1] == ncol:
                break
        if best[0][0] == 0:
            break
    (n, _, _), ncol, fs, (ax_, ay) = best
    leg = ax.legend(handles, labels, loc="lower left", bbox_to_anchor=(ax_, ay, 0.1, 0.1), borderaxespad=0,
                    ncol=ncol, fontsize=fs, columnspacing=0.8, handlelength=1.6, labelspacing=0.25,
                    borderpad=0.3, **kw)
    fig.canvas.draw()
    leg.hidden_points = overlap(leg.get_window_extent())
    leg.hidden_config = (ncol, fs, (round(float(ax_), 3), round(float(ay), 3)))
    leg.outside = False
    return leg


def save_panel(fig, stem, suffix=""):
    """Save figures/<stem>[_suffix].pdf and .png; PDF carries no timestamp (byte-identical reruns)."""
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    base = FIG_DIR / (stem + ("_" + suffix if suffix else ""))
    # no bbox_inches: the page is exactly fig.get_size_inches() (4:3 at the include width)
    fig.savefig(str(base) + ".pdf", metadata={"CreationDate": None, "ModDate": None, "Producer": None})
    fig.savefig(str(base) + ".png", metadata={"Software": None})
    plt.close(fig)
    return base


if __name__ == "__main__":
    print(apply_style())
