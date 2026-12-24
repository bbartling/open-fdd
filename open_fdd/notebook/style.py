"""Shared look and number formatting for the parity notebooks: one matplotlib style, duration and time formats, verdict colours."""
from __future__ import annotations

import pandas as pd

PANDAS = "#3b6ea8"    # pandas lane and bars
SQL = "#d9552b"       # SQL lane and bars
DATAFUSION = "#2a9d6f"  # DataFusion lane and bars
BAND = "#f4b8b0"      # shaded fault episode
INK = "#2b2b2b"
MUTED = "#8a8f98"
PALETTE = ["#4c78a8", "#59a14f", "#b07aa1", "#9c755f", "#76b7b2", "#edc948", "#7f7f7f", "#af7aa1"]
THRESH = "#6b4fa0"    # dashed tuner thresholds
DPI = 72

# verdict -> (background, text colour) for the styled tables
VERDICT_COLOURS = {
    "MATCH": ("#cdeccf", "#14532d"),
    "KNOWN DIFFERENCE": ("#fde7b0", "#7a4b00"),
    "MISMATCH": ("#f6c1bd", "#7f1d1d"),
    "SQL ONLY": ("#d9dce1", "#374151"),
    "NO FAULT": ("#f0f1f3", "#6b7280"),
}


# One matplotlib style for every figure of the notebooks. plot() draws inside mpl.rc_context(STYLE), so the caller's
# global rcParams and backend are untouched; apply_style() applies it globally on request.
STYLE = {
    "figure.dpi": DPI, "savefig.dpi": DPI, "figure.facecolor": "white", "axes.facecolor": "white",
    "font.size": 9, "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.labelsize": 8, "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 7,
    "legend.frameon": False, "axes.grid": True, "grid.alpha": 0.25, "grid.linewidth": 0.6,
    "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
    "text.color": INK, "xtick.color": INK, "ytick.color": INK, "lines.linewidth": 1.1,
    "axes.prop_cycle": f"cycler('color', {PALETTE!r})", "figure.constrained_layout.use": True,
}


def matplotlib():
    """The matplotlib module, loaded only when something is drawn; says how to install it when it is missing."""
    try:
        import matplotlib as mpl
    except ImportError as exc:
        raise ImportError(f"open_fdd.notebook needs matplotlib to draw ({exc}). "
                          'Install it with: pip install "open-fdd[notebook]"') from exc
    return mpl


def ipython_display():
    """The IPython.display module; says how to install it when it is missing."""
    try:
        import IPython.display as shown
    except ImportError as exc:
        raise ImportError(f"open_fdd.notebook needs IPython to show this ({exc}). "
                          'Install it with: pip install "open-fdd[notebook]"') from exc
    return shown


def apply_style():
    """Opt in: set the notebook style as the global matplotlib style (the plot() methods do not need it)."""
    matplotlib().rcParams.update(STYLE)


def fmt_duration(hours) -> str:
    """Hours as a human duration: '45 min', '18 h 05 min', '2 d 3 h', '0 min'. None and NaN give 'n/a'."""
    if hours is None or pd.isna(hours):
        return "n/a"
    sign = "-" if hours < 0 else ""
    minutes = int(round(abs(float(hours)) * 60))
    d, rem = divmod(minutes, 1440)
    h, m = divmod(rem, 60)
    if d:
        return f"{sign}{d} d {h} h" if h else f"{sign}{d} d"
    if h:
        return f"{sign}{h} h {m:02d} min"
    return f"{sign}{m} min"


def fmt_delta(hours) -> str:
    """Signed duration with a real minus sign: '+0 min', '−35 min', '+1 h 05 min'."""
    if hours is None or pd.isna(hours):
        return "n/a"
    minutes = int(round(abs(float(hours)) * 60))
    body = fmt_duration(minutes / 60)
    if minutes == 0:
        return "+0 min"
    return ("−" if hours < 0 else "+") + body


def fmt_ts(ts) -> str:
    """'Mon 05 Jan 09:15' (UTC)."""
    if ts is None or pd.isna(ts):
        return "n/a"
    return pd.Timestamp(ts).strftime("%a %d %b %H:%M")


def fmt_raw(hours) -> str:
    return "n/a" if hours is None or pd.isna(hours) else f"{float(hours):.2f}"


def verdict_css(v):
    bg, fg = VERDICT_COLOURS.get(v, ("", ""))
    return f"background-color: {bg}; color: {fg}; font-weight: 600; text-align: center;" if bg else ""


TABLE_STYLES = [
    {"selector": "th", "props": [("background-color", "#f3f4f6"), ("color", "#111827"), ("font-size", "12px"), ("text-align", "left"),
                                  ("padding", "3px 8px"), ("border-bottom", "1px solid #d1d5db")]},
    {"selector": "td", "props": [("font-size", "12px"), ("padding", "3px 8px"), ("border-bottom", "1px solid #eceff3")]},
    {"selector": "", "props": [("border-collapse", "collapse")]},
]


def base_style(df: "pd.DataFrame", **kw):
    """A compact Styler with the notebook table look (index hidden)."""
    try:
        styler = df.style
    except (AttributeError, ImportError) as exc:   # pandas styles through jinja2 and reports it missing as an AttributeError
        raise ImportError(f"open_fdd.notebook needs jinja2 to style a table ({exc}). "
                          'Install it with: pip install "open-fdd[notebook]"') from exc
    return styler.hide(axis="index").set_table_styles(TABLE_STYLES, **kw)
