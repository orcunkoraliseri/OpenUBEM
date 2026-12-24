"""Self-contained zero-server offline explorer and WCAG 2.2 AA compliance scorecards."""
from __future__ import annotations

import base64
import gzip
import hashlib
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_EXTERNAL_URL_RE = re.compile(r"https?://", re.IGNORECASE)
_EM_DASH = "\u2014"

_BADGE_STYLES = {
    "PASS": ("#0072B2", "#FFFFFF", "PASS [OK]"),
    "WARNING": ("#E69F00", "#111827", "WARN [!]"),
    "FAIL": ("#D55E00", "#FFFFFF", "FAIL [X]"),
    "UNAVAILABLE": ("#6B7280", "#FFFFFF", "N/A [-]"),
}


@dataclass(frozen=True)
class ExplorerPage:
    """One interactive HTML view packaged inside a single-file offline explorer.

    Attributes:
        route: URL hash route identifier (without leading '#').
        title: Human-readable tab or report title.
        group: Top-level section ('step' or 'report').
        html_content: Complete standalone HTML document for this view.
        parent_route: Optional parent step route for context-aware report menus.
    """

    route: str
    title: str
    group: str
    html_content: str
    parent_route: str | None = None


def _sanitize_offline_text(text: str) -> str:
    """Replace em-dashes with plain spaced hyphens for clean offline rendering."""
    return text.replace(_EM_DASH, " - ")


def render_compliance_scorecard_html(
    title: str,
    rows: list[dict[str, Any]],
    disclaimer: str | None = None,
) -> str:
    """Render an accessible WCAG 2.2 AA Okabe-Ito compliance scorecard HTML page.

    Args:
        title: Plain-English scorecard page heading.
        rows: Sequence of dicts with keys label, status ('PASS'/'WARNING'/'FAIL'/
            'UNAVAILABLE'), metric, and detail.
        disclaimer: Optional screening or validity banner shown at top of page.

    Returns:
        Complete self-contained HTML string with zero external URLs or em-dashes.
    """
    safe_title = html.escape(_sanitize_offline_text(title))
    banner_html = ""
    if disclaimer:
        safe_disc = html.escape(_sanitize_offline_text(disclaimer))
        banner_html = f'<div class="banner" role="note">{safe_disc}</div>'

    body_rows: list[str] = []
    for row in rows:
        label = html.escape(_sanitize_offline_text(str(row.get("label", ""))))
        raw_status = str(row.get("status", "UNAVAILABLE")).upper()
        bg, fg, badge_txt = _BADGE_STYLES.get(raw_status, _BADGE_STYLES["UNAVAILABLE"])
        metric = html.escape(_sanitize_offline_text(str(row.get("metric", ""))))
        detail = html.escape(_sanitize_offline_text(str(row.get("detail", ""))))
        body_rows.append(
            "<tr>"
            f"<td>{label}</td>"
            f'<td><span class="badge" style="background:{bg};color:{fg}">'
            f"{html.escape(badge_txt)}</span></td>"
            f"<td>{metric}</td>"
            f"<td>{detail}</td>"
            "</tr>"
        )

    table_rows = "\n".join(body_rows)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n'
        '<meta charset="utf-8" />\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1" />\n'
        f"<title>{safe_title}</title>\n"
        "<style>\n"
        "body{font-family:system-ui,-apple-system,sans-serif;margin:24px;"
        "color:#111827;background:#F9FAFB;line-height:1.5;}\n"
        "h1{font-size:1.5rem;margin:0 0 12px 0;}\n"
        ".banner{background:#FEF3C7;border-left:4px solid #D97706;"
        "padding:10px 14px;margin-bottom:16px;font-weight:600;}\n"
        "table{width:100%;border-collapse:collapse;background:#FFFFFF;"
        "box-shadow:0 1px 3px rgba(0,0,0,0.08);}\n"
        "th,td{padding:10px 12px;border-bottom:1px solid #E5E7EB;text-align:left;}\n"
        "th{background:#F3F4F6;font-weight:700;}\n"
        ".badge{display:inline-block;padding:3px 9px;border-radius:4px;"
        "font-size:0.85rem;font-weight:700;letter-spacing:0.02em;}\n"
        "</style>\n</head>\n<body>\n"
        f"<main><h1>{safe_title}</h1>\n{banner_html}\n"
        '<table aria-label="Compliance Scorecard">\n'
        "<thead><tr><th>Check</th><th>Status</th><th>Measured Value</th>"
        "<th>Meaning</th></tr></thead>\n"
        f"<tbody>\n{table_rows}\n</tbody>\n"
        "</table>\n</main>\n</body>\n</html>\n"
    )


def build_explorer_bundle(
    pages: list[ExplorerPage],
    output_path: Path,
    *,
    title: str = "OpenUBEM District Explorer",
    subtitle: str = "Offline self-contained simulation and compliance explorer",
) -> dict[str, Any]:
    """Pack interactive HTML pages into a single offline gzip+srcdoc HTML bundle.

    Args:
        pages: Non-empty list of ExplorerPage definitions.
        output_path: Destination HTML file path.
        title: Explorer shell heading.
        subtitle: Plain-English subtitle below heading.

    Returns:
        Audit summary confirming page_count, external_url_count, em_dash_count,
        output_path, and sha256.
    """
    if not pages:
        raise ValueError("pages must not be empty")

    routes = [p.route for p in pages]
    if len(routes) != len(set(routes)):
        raise ValueError("ExplorerPage route names must be unique")

    ext_url_hits = 0
    em_dash_hits = 0
    packed_pages: list[dict[str, Any]] = []

    for page in pages:
        clean_html = _sanitize_offline_text(page.html_content)
        ext_url_hits += len(_EXTERNAL_URL_RE.findall(clean_html))
        em_dash_hits += clean_html.count(_EM_DASH)
        gz = gzip.compress(clean_html.encode("utf-8"), compresslevel=9)
        b64 = base64.b64encode(gz).decode("ascii")
        packed_pages.append({
            "route": page.route,
            "title": _sanitize_offline_text(page.title),
            "group": page.group,
            "parent": page.parent_route,
            "gzip_b64": b64,
        })

    if ext_url_hits > 0:
        raise ValueError(
            f"Offline explorer pages must contain zero external URLs; found {ext_url_hits}"
        )

    payload_json = json.dumps(packed_pages, separators=(",", ":"))
    safe_title = html.escape(_sanitize_offline_text(title))
    safe_sub = html.escape(_sanitize_offline_text(subtitle))

    shell_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{safe_title}</title>
<style>
*{{box-sizing:border-box;}}
html,body{{height:100%;margin:0;font-family:system-ui,-apple-system,sans-serif;background:#F3F4F6;color:#111827;}}
body{{display:flex;flex-direction:column;}}
header{{background:#111827;color:#FFFFFF;padding:10px 16px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;}}
.brand h1{{font-size:1.05rem;margin:0;}}
.brand p{{font-size:0.8rem;margin:2px 0 0 0;color:#D1D5DB;}}
.nav-row{{display:flex;flex-wrap:wrap;align-items:center;gap:6px;}}
button.tab,button.util{{border:1px solid #374151;background:#1F2937;color:#F9FAFB;padding:6px 11px;border-radius:6px;cursor:pointer;font-size:0.85rem;}}
button.tab.active{{background:#0072B2;border-color:#0072B2;font-weight:700;}}
button.util{{background:#374151;}}
.dropdown{{position:relative;display:inline-block;}}
.menu{{display:none;position:absolute;right:0;top:100%;margin-top:4px;min-width:240px;background:#FFFFFF;color:#111827;border:1px solid #D1D5DB;border-radius:6px;box-shadow:0 8px 20px rgba(0,0,0,0.16);z-index:20;padding:6px;}}
.menu.open{{display:block;}}
.menu button{{display:block;width:100%;text-align:left;border:none;background:transparent;padding:7px 10px;border-radius:4px;cursor:pointer;font-size:0.85rem;color:#111827;}}
.menu button:hover,.menu button:focus{{background:#E5E7EB;}}
main{{flex:1;position:relative;min-height:0;}}
#canvasHost canvas{{display:block;width:100%;height:100%;}}
iframe#viewFrame{{width:100%;height:100%;border:none;background:#FFFFFF;}}
dialog#helpDialog{{border:1px solid #D1D5DB;border-radius:8px;max-width:480px;padding:18px;}}
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>{safe_title}</h1>
    <p>{safe_sub}</p>
  </div>
  <nav class="nav-row" aria-label="Explorer Views">
    <div id="stepTabs" class="nav-row"></div>
    <div class="dropdown">
      <button id="reportsBtn" class="util" type="button" aria-expanded="false">Reports</button>
      <div id="reportsMenu" class="menu" role="menu"></div>
    </div>
    <button id="helpBtn" class="util" type="button">How to Use</button>
  </nav>
</header>
<main id="canvasHost">
  <iframe id="viewFrame" title="Explorer Content"></iframe>
</main>
<dialog id="helpDialog">
  <h2>How to Use This Offline Explorer</h2>
  <p>Select a step button at the top to switch views, or open Reports for detailed compliance tables. Everything runs locally in your browser without an internet connection.</p>
  <button id="closeHelpBtn" type="button">Close</button>
</dialog>
<script>
const PAGES = {payload_json};
const htmlCache = new Map();
const frame = document.getElementById("viewFrame");
const stepTabs = document.getElementById("stepTabs");
const reportsBtn = document.getElementById("reportsBtn");
const reportsMenu = document.getElementById("reportsMenu");
const helpDialog = document.getElementById("helpDialog");

async function decodePage(page) {{
  if (htmlCache.has(page.route)) return htmlCache.get(page.route);
  const bin = Uint8Array.from(atob(page.gzip_b64), c => c.charCodeAt(0));
  const ds = new DecompressionStream("gzip");
  const stream = new Blob([bin]).stream().pipeThrough(ds);
  const text = await new Response(stream).text();
  htmlCache.set(page.route, text);
  return text;
}}

function renderMenus(activeRoute) {{
  const activePage = PAGES.find(p => p.route === activeRoute) || PAGES[0];
  const parentRoute = activePage.parent || activePage.route;
  stepTabs.innerHTML = "";
  for (const p of PAGES.filter(x => x.group !== "report")) {{
    const btn = document.createElement("button");
    btn.className = "tab" + (p.route === parentRoute ? " active" : "");
    btn.type = "button";
    btn.textContent = p.title;
    btn.onclick = () => navigate(p.route);
    stepTabs.appendChild(btn);
  }}
  reportsMenu.innerHTML = "";
  const reps = PAGES.filter(x => x.group === "report" && (!x.parent || x.parent === parentRoute));
  reportsBtn.textContent = "Reports (" + reps.length + ")";
  if (reps.length === 0) {{
    const empty = document.createElement("div");
    empty.style.padding = "6px 10px";
    empty.textContent = "No reports for this step.";
    reportsMenu.appendChild(empty);
  }} else {{
    for (const r of reps) {{
      const item = document.createElement("button");
      item.type = "button";
      item.textContent = r.title;
      item.onclick = () => {{ reportsMenu.classList.remove("open"); navigate(r.route); }};
      reportsMenu.appendChild(item);
    }}
  }}
}}

async function navigate(route) {{
  const page = PAGES.find(p => p.route === route) || PAGES[0];
  window.location.hash = page.route;
  renderMenus(page.route);
  frame.srcdoc = await decodePage(page);
}}

reportsBtn.onclick = () => {{
  const open = reportsMenu.classList.toggle("open");
  reportsBtn.setAttribute("aria-expanded", String(open));
}};
document.getElementById("helpBtn").onclick = () => helpDialog.showModal();
document.getElementById("closeHelpBtn").onclick = () => helpDialog.close();
window.addEventListener("hashchange", () => navigate(window.location.hash.slice(1)));
navigate(window.location.hash.slice(1) || PAGES[0].route);
</script>
</body>
</html>
"""
    final_ext = len(_EXTERNAL_URL_RE.findall(shell_html))
    final_em = shell_html.count(_EM_DASH)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(shell_html, encoding="utf-8")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()

    return {
        "output_path": str(out),
        "page_count": len(pages),
        "external_url_count": final_ext,
        "em_dash_count": final_em,
        "bytes": out.stat().st_size,
        "sha256": digest,
    }
