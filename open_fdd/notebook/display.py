"""Small display helpers for generated parity notebooks."""
from __future__ import annotations

import html

from open_fdd.notebook import style as st_


def expandable_source(title: str, text: str, *, lang: str = "") -> None:
    """Render a collapsible ``<details>`` block (full source without embedding it in the cell)."""
    ipd = st_.ipython_display()
    HTML, display = ipd.HTML, ipd.display

    esc = html.escape(str(text).rstrip())
    suffix = f' class="language-{lang}"' if lang else ""
    display(
        HTML(
            f"<details><summary><strong>{html.escape(title)}</strong></summary>"
            f"<pre{suffix} style=\"white-space:pre-wrap;font-size:11px\">{esc}</pre></details>"
        )
    )


def show_pandas_twin_appendix(analytic_name: str, *, title: str = "Full pandas twin") -> None:
    """Expandable pandas twin for an analytics query (reads live from the installed package)."""
    from open_fdd.notebook.analytics import analytics
    from open_fdd.notebook.source_blocks import sanitize_shown_source

    expandable_source(title, sanitize_shown_source(str(analytics(analytic_name).pandas_source)), lang="python")
