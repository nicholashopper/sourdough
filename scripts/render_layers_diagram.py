"""Render dual-theme (dark + light) Retina PNGs for the Four One-Way Layers diagram.

Combines bespoke precision SVG routing schematics with transparent Midjourney
Industrial Kitchen-Lab studio illustrations and renders via headless Chrome at 2x.

Usage:
    uv run --with playwright python scripts/render_layers_diagram.py
"""

from __future__ import annotations

import base64
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def _b64_png(path: Path) -> str:
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{data}"


def _build_html(theme: str, imgs: dict[str, str]) -> str:
    is_dark = theme == "dark"
    if is_dark:
        c = {
            "page_bg": "#0D1117",
            "plate_bg": "#13161B",
            "plate_border": "#262B34",
            "dot": "rgba(255,255,255,0.06)",
            "bay_bg": "#1A1E26",
            "bay_border": "#2E3440",
            "bay_top": "rgba(255,255,255,0.06)",
            "stage_bg": "#12151B",
            "stage_border": "#272C36",
            "ink": "#F3F1EA",
            "ink_soft": "#D2CFC6",
            "muted": "#928F87",
            "chip_bg": "#13161C",
            "chip_border": "#2E3440",
            "chip_text": "#D8D5CD",
            "accent": "#FF4D00",
            "accent_soft": "rgba(255, 77, 0, 0.14)",
            "accent_border": "rgba(255, 77, 0, 0.45)",
            "accent_text": "#FF7A3D",
            "ok": "#22C55E",
            "ok_soft": "rgba(34, 197, 94, 0.12)",
            "ok_border": "rgba(34, 197, 94, 0.38)",
            "ok_text": "#4ADE80",
            "danger_soft": "rgba(239, 68, 68, 0.14)",
            "danger_border": "rgba(239, 68, 68, 0.45)",
            "danger_text": "#F87171",
            "rail_primary": "#FF4D00",
            "rail_secondary": "#646B78",
            "rail_hook": "#FF7A3D",
            "crosshair": "#3A414F",
            "slice_bg": "#13161B",
            "slice_border": "#313846",
            "glow": "rgba(255, 77, 0, 0.08)",
        }
    else:
        c = {
            "page_bg": "#FFFFFF",
            "plate_bg": "#F8F7F4",
            "plate_border": "#DFDDD6",
            "dot": "rgba(20,20,19,0.08)",
            "bay_bg": "#FFFFFF",
            "bay_border": "#DDDAD2",
            "bay_top": "rgba(255,255,255,0.9)",
            "stage_bg": "#F3F1EC",
            "stage_border": "#E3E0D8",
            "ink": "#141413",
            "ink_soft": "#2B2A27",
            "muted": "#5E5B53",
            "chip_bg": "#F5F3EE",
            "chip_border": "#DDDAD2",
            "chip_text": "#2B2A27",
            "accent": "#FF4D00",
            "accent_soft": "#FFF2EC",
            "accent_border": "#F5C2AB",
            "accent_text": "#B83600",
            "ok": "#196136",
            "ok_soft": "#ECF7F0",
            "ok_border": "#B9DEC6",
            "ok_text": "#196136",
            "danger_soft": "#FEF0EE",
            "danger_border": "#F2BDB8",
            "danger_text": "#B42318",
            "rail_primary": "#FF4D00",
            "rail_secondary": "#9A968C",
            "rail_hook": "#D94100",
            "crosshair": "#C8C5BC",
            "slice_bg": "#F7F5F0",
            "slice_border": "#D7D4CB",
            "glow": "rgba(255, 77, 0, 0.05)",
        }

    # Geometry constants (canvas = 1220 x 832)
    # Left callout column: x = 24..158 (width 134)
    # Dedicated Import Bus channel (zero text overlap): x = 176, 198, 220
    # 4 Layer Bays: x = 242..986 (width 744)
    # Right Event & AST Rail: x = 1018..1194 (width 176)
    # Bay vertical rhythm:
    # L4: top=106, height=140 -> center=176
    # L3: top=266, height=182 -> center=357
    # L2: top=468, height=140 -> center=538
    # L1: top=628, height=162 -> center=709
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@500;600&family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1220px;
    height: 832px;
    overflow: hidden;
    background: {c["page_bg"]};
    font-family: "Inter", -apple-system, BlinkMacSystemFont, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}

  .plate {{
    position: relative;
    width: 1220px;
    height: 832px;
    background-color: {c["plate_bg"]};
    background-image: radial-gradient({c["dot"]} 1.2px, transparent 1.2px);
    background-size: 20px 20px;
    border: 1.5px solid {c["plate_border"]};
    border-radius: 20px;
    overflow: hidden;
  }}

  .svg-overlay {{
    position: absolute;
    inset: 0;
    width: 1220px;
    height: 832px;
    pointer-events: none;
  }}

  /* Header strip */
  .header {{
    position: absolute;
    top: 24px;
    left: 36px;
    right: 36px;
    height: 56px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    border-bottom: 1px solid {c["plate_border"]};
    padding-bottom: 12px;
  }}

  .header-left {{
    display: flex;
    align-items: center;
    gap: 12px;
  }}

  .led {{
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: {c["accent"]};
    box-shadow: 0 0 0 4px {c["accent_soft"]};
  }}

  .title {{
    font-family: "Space Grotesk", sans-serif;
    font-size: 22px;
    font-weight: 700;
    letter-spacing: -0.025em;
    color: {c["ink"]};
  }}

  .subtitle-tag {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 11.5px;
    font-weight: 600;
    color: {c["muted"]};
    background: {c["bay_bg"]};
    border: 1px solid {c["bay_border"]};
    padding: 3px 9px;
    border-radius: 999px;
  }}

  .header-pills {{
    display: flex;
    align-items: center;
    gap: 8px;
  }}

  .hpill {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 11px;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 999px;
    border: 1px solid {c["bay_border"]};
    background: {c["bay_bg"]};
    color: {c["ink_soft"]};
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }}

  .hpill.accent {{
    background: {c["accent_soft"]};
    border-color: {c["accent_border"]};
    color: {c["accent_text"]};
  }}

  .hpill.ok {{
    background: {c["ok_soft"]};
    border-color: {c["ok_border"]};
    color: {c["ok_text"]};
  }}

  .hpill-dot {{
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: currentColor;
  }}

  /* Layer bays */
  .bay {{
    position: absolute;
    left: 242px;
    width: 744px;
    background: {c["bay_bg"]};
    border: 1.5px solid {c["bay_border"]};
    border-radius: 14px;
    box-shadow: inset 0 1px 0 {c["bay_top"]};
    display: grid;
    grid-template-columns: 148px minmax(0, 1fr);
    gap: 18px;
    padding: 14px 18px 14px 14px;
    align-items: center;
  }}

  .bay-4 {{ top: 106px; height: 140px; }}
  .bay-3 {{ top: 266px; height: 182px; }}
  .bay-2 {{ top: 468px; height: 140px; }}
  .bay-1 {{ top: 628px; height: 162px; border-color: {c["accent_border"]}; }}

  .art-stage {{
    height: 100%;
    background: {c["stage_bg"]};
    border: 1px solid {c["stage_border"]};
    border-radius: 10px;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 8px;
    position: relative;
    overflow: hidden;
  }}

  .art-stage::after {{
    content: "";
    position: absolute;
    inset: 0;
    background: radial-gradient(circle at 50% 62%, {c["glow"]}, transparent 70%);
    pointer-events: none;
  }}

  .art-stage img {{
    max-width: 132px;
    max-height: 108px;
    object-fit: contain;
    position: relative;
    z-index: 1;
    filter: drop-shadow(0 6px 10px rgba(0, 0, 0, {0.32 if is_dark else 0.12}));
  }}

  .bay-3 .art-stage img {{
    max-height: 130px;
    max-width: 136px;
  }}

  .bay-body {{
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
  }}

  .bay-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }}

  .bay-title-row {{
    display: flex;
    align-items: center;
    gap: 10px;
  }}

  .layer-num {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 11px;
    font-weight: 600;
    color: {c["accent_text"]};
    background: {c["accent_soft"]};
    border: 1px solid {c["accent_border"]};
    padding: 2px 8px;
    border-radius: 6px;
    letter-spacing: 0.04em;
  }}

  .layer-path {{
    font-family: "Space Grotesk", sans-serif;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: {c["ink"]};
  }}

  .layer-path code {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 18px;
    font-weight: 600;
    color: {c["ink"]};
  }}

  .layer-role {{
    font-size: 13px;
    color: {c["muted"]};
    line-height: 1.35;
  }}

  .badge-danger {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: {c["danger_text"]};
    background: {c["danger_soft"]};
    border: 1px solid {c["danger_border"]};
    padding: 3px 9px;
    border-radius: 999px;
    white-space: nowrap;
  }}

  .badge-ok {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: {c["ok_text"]};
    background: {c["ok_soft"]};
    border: 1px solid {c["ok_border"]};
    padding: 3px 9px;
    border-radius: 999px;
    white-space: nowrap;
  }}

  .chips {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 2px;
  }}

  .chip {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 11.5px;
    font-weight: 500;
    color: {c["chip_text"]};
    background: {c["chip_bg"]};
    border: 1px solid {c["chip_border"]};
    padding: 4px 10px;
    border-radius: 7px;
    white-space: nowrap;
  }}

  /* Isolated vertical slices inside Layer 3 */
  .slices-row {{
    display: grid;
    grid-template-columns: 1fr 26px 1fr 26px 1fr;
    align-items: center;
    gap: 0;
    margin-top: 2px;
  }}

  .slice-box {{
    background: {c["slice_bg"]};
    border: 1px solid {c["slice_border"]};
    border-radius: 9px;
    padding: 9px 11px;
  }}

  .slice-box.starter {{
    border-color: {c["accent_border"]};
  }}

  .slice-name {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 12px;
    font-weight: 600;
    color: {c["ink"]};
    margin-bottom: 3px;
  }}

  .slice-desc {{
    font-size: 11px;
    color: {c["muted"]};
    line-height: 1.3;
  }}

  .wall-sep {{
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 58px;
    position: relative;
  }}

  .wall-line {{
    position: absolute;
    top: 2px;
    bottom: 2px;
    width: 1px;
    border-left: 1.5px dashed {c["danger_border"]};
  }}

  .wall-x {{
    position: relative;
    z-index: 1;
    width: 18px;
    height: 18px;
    border-radius: 50%;
    background: {c["bay_bg"]};
    border: 1.5px solid {c["danger_border"]};
    color: {c["danger_text"]};
    font-family: "IBM Plex Mono", monospace;
    font-size: 10px;
    font-weight: 700;
    display: flex;
    align-items: center;
    justify-content: center;
  }}

  /* Side bus callouts (zero overlap with rails) */
  .side-label-left {{
    position: absolute;
    left: 24px;
    top: 112px;
    width: 134px;
    background: {c["bay_bg"]};
    border: 1px solid {c["bay_border"]};
    border-radius: 10px;
    padding: 10px 11px;
  }}

  .bus-kicker {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: {c["accent_text"]};
    margin-bottom: 5px;
    display: flex;
    align-items: center;
    gap: 6px;
  }}

  .bus-note {{
    font-size: 11.5px;
    line-height: 1.4;
    color: {c["muted"]};
  }}

  .blocked-card {{
    position: absolute;
    left: 24px;
    top: 662px;
    width: 134px;
    background: {c["danger_soft"]};
    border: 1px solid {c["danger_border"]};
    border-radius: 10px;
    padding: 10px 11px;
  }}

  .blocked-title {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: {c["danger_text"]};
    margin-bottom: 4px;
    display: flex;
    align-items: center;
    gap: 5px;
  }}

  .blocked-sub {{
    font-size: 11px;
    line-height: 1.38;
    color: {c["ink_soft"]};
  }}

  .right-card-hooks {{
    position: absolute;
    right: 24px;
    top: 468px;
    width: 174px;
    background: {c["bay_bg"]};
    border: 1px solid {c["accent_border"]};
    border-radius: 10px;
    padding: 11px 12px;
  }}

  .hooks-title {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: {c["accent_text"]};
    margin-bottom: 5px;
  }}

  .hooks-sub {{
    font-size: 11.5px;
    line-height: 1.4;
    color: {c["muted"]};
  }}

  .hooks-sub code {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 10.5px;
    color: {c["ink_soft"]};
  }}

  .right-card-lint {{
    position: absolute;
    right: 24px;
    top: 122px;
    width: 174px;
    background: {c["bay_bg"]};
    border: 1px solid {c["bay_border"]};
    border-radius: 10px;
    padding: 11px 12px;
  }}

  .lint-title {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: {c["ink"]};
    margin-bottom: 5px;
    display: flex;
    align-items: center;
    gap: 6px;
  }}

  .lint-pill {{
    display: inline-block;
    margin-top: 7px;
    font-family: "IBM Plex Mono", monospace;
    font-size: 10px;
    font-weight: 600;
    color: {c["chip_text"]};
    background: {c["chip_bg"]};
    border: 1px solid {c["chip_border"]};
    padding: 3px 7px;
    border-radius: 6px;
  }}
</style>
</head>
<body>
  <div class="plate">
    <!-- Precision Technical SVG Schematic Layer -->
    <svg class="svg-overlay" viewBox="0 0 1220 832" fill="none" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <marker id="arrow-orange" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="{c["rail_primary"]}"/>
        </marker>
        <marker id="arrow-steel" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="{c["rail_secondary"]}"/>
        </marker>
        <marker id="arrow-hook" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="{c["rail_hook"]}"/>
        </marker>
      </defs>

      <!-- 4 Corner Registration Crosshairs -->
      <g stroke="{c["crosshair"]}" stroke-width="1.2">
        <path d="M 14 20 H 26 M 20 14 V 26" />
        <path d="M 1194 20 H 1206 M 1200 14 V 26" />
        <path d="M 14 812 H 26 M 20 806 V 818" />
        <path d="M 1194 812 H 1206 M 1200 806 V 818" />
      </g>

      <!-- LEFT ONE-WAY IMPORT BUS (dedicated channel x = 176, 198, 220; zero text overlap!) -->
      <!-- Subtle connector tick from left Import Bus label card -->
      <path d="M 158 164 H 176" stroke="{c["rail_secondary"]}" stroke-width="1.2" stroke-dasharray="2 3"/>
      <!-- Subtle connector tick from Blocked card -->
      <path d="M 158 708 H 176" stroke="{c["danger_border"]}" stroke-width="1.2" stroke-dasharray="2 3"/>

      <!-- Trunk A (Outer steel rail x=176): L4 (y=164) -> L2 (y=520) and L1 (y=708) -->
      <path d="M 242 164 H 186 Q 176 164 176 174 V 698 Q 176 708 186 708 H 234"
            stroke="{c["rail_secondary"]}" stroke-width="1.6" stroke-linecap="round" marker-end="url(#arrow-steel)"/>
      <path d="M 176 520 H 234"
            stroke="{c["rail_secondary"]}" stroke-width="1.6" marker-end="url(#arrow-steel)"/>
      <circle cx="176" cy="520" r="3.5" fill="{c["rail_secondary"]}"/>
      <circle cx="242" cy="164" r="4" fill="{c["rail_secondary"]}"/>

      <!-- Trunk B (Middle steel rail x=198): L3 (y=364) -> L1 (y=738) -->
      <path d="M 242 364 H 208 Q 198 364 198 374 V 728 Q 198 738 208 738 H 234"
            stroke="{c["rail_secondary"]}" stroke-width="1.6" stroke-linecap="round" marker-end="url(#arrow-steel)"/>
      <circle cx="242" cy="364" r="4" fill="{c["rail_secondary"]}"/>

      <!-- Trunk C (Inner Safety-Orange cascade x=220): L4 -> L3 -> L2 -> L1 -->
      <!-- L4 -> L3 -->
      <path d="M 242 194 H 228 Q 220 194 220 202 V 326 Q 220 334 228 334 H 234"
            stroke="{c["rail_primary"]}" stroke-width="2.2" stroke-linecap="round" marker-end="url(#arrow-orange)"/>
      <circle cx="242" cy="194" r="4.5" fill="{c["rail_primary"]}"/>

      <!-- L3 -> L2 -->
      <path d="M 242 396 H 228 Q 220 396 220 404 V 542 Q 220 550 228 550 H 234"
            stroke="{c["rail_primary"]}" stroke-width="2.2" stroke-linecap="round" marker-end="url(#arrow-orange)"/>
      <circle cx="242" cy="396" r="4.5" fill="{c["rail_primary"]}"/>

      <!-- L2 -> L1 -->
      <path d="M 242 574 H 228 Q 220 574 220 582 V 668 Q 220 676 228 676 H 234"
            stroke="{c["rail_primary"]}" stroke-width="2.2" stroke-linecap="round" marker-end="url(#arrow-orange)"/>
      <circle cx="242" cy="574" r="4.5" fill="{c["rail_primary"]}"/>

      <!-- Directional micro-chevrons on Safety-Orange bus -->
      <g stroke="{c["rail_primary"]}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" opacity="0.9">
        <path d="M 216 264 L 220 270 L 224 264" />
        <path d="M 216 472 L 220 478 L 224 472" />
      </g>

      <!-- CENTER SHORT VERTICAL CONNECTORS BETWEEN BAYS -->
      <g stroke="{c["rail_primary"]}" stroke-width="1.8" stroke-dasharray="3 4" opacity="0.65">
        <line x1="614" y1="246" x2="614" y2="261" marker-end="url(#arrow-orange)"/>
        <line x1="614" y1="448" x2="614" y2="463" marker-end="url(#arrow-orange)"/>
        <line x1="614" y1="608" x2="614" y2="623" marker-end="url(#arrow-orange)"/>
      </g>

      <!-- RIGHT POST-COMMIT EVENT BUS: core/hooks.py (L1 -> L3 without sibling imports) -->
      <path d="M 986 709 H 1097 Q 1109 709 1109 697 V 592"
            stroke="{c["rail_hook"]}" stroke-width="2" stroke-dasharray="5 5" stroke-linecap="round"/>
      <path d="M 1109 468 V 369 Q 1109 357 1097 357 H 994"
            stroke="{c["rail_hook"]}" stroke-width="2" stroke-dasharray="5 5" stroke-linecap="round" marker-end="url(#arrow-hook)"/>
      <circle cx="986" cy="709" r="4.5" fill="{c["rail_hook"]}"/>

      <!-- Right AST bracket tapping into L4 -->
      <path d="M 986 176 H 1022" stroke="{c["rail_secondary"]}" stroke-width="1.4" stroke-dasharray="2 3"/>
      <circle cx="986" cy="176" r="3.5" fill="{c["rail_secondary"]}"/>
    </svg>

    <!-- Header -->
    <div class="header">
      <div class="header-left">
        <span class="led"></span>
        <span class="title">Four One-Way Layers</span>
        <span class="subtitle-tag">src/sourdough/</span>
      </div>
      <div class="header-pills">
        <span class="hpill accent"><span class="hpill-dot"></span>IMPORTS FLOW DOWNWARD</span>
        <span class="hpill"><span class="hpill-dot"></span>SIBLINGS ISOLATED</span>
        <span class="hpill ok"><span class="hpill-dot"></span>CORE &lt;= 450 LOC / FILE</span>
      </div>
    </div>

    <!-- Left Import Bus Callout -->
    <div class="side-label-left">
      <div class="bus-kicker">Import Bus</div>
      <div class="bus-note">Every arrow runs strictly downward from outer surfaces into the living core.</div>
    </div>

    <div class="blocked-card">
      <div class="blocked-title">
        <span>&#10005;</span>
        <span>UPWARD BLOCKED</span>
      </div>
      <div class="blocked-sub">Upward or cross-slice imports fail CI via AST lint.</div>
    </div>

    <!-- Right Architectural Callouts -->
    <div class="right-card-lint">
      <div class="lint-title">AST Guarded</div>
      <div class="hooks-sub">Enforced offline on every commit with zero Postgres required.</div>
      <span class="lint-pill">test_layers.py</span>
    </div>

    <div class="right-card-hooks">
      <div class="hooks-title">POST-COMMIT HOOKS</div>
      <div class="hooks-sub">Isolated slices react to each other via <code>core/hooks.py</code> events, never direct imports.</div>
    </div>

    <!-- LAYER 4: surfaces/ -->
    <div class="bay bay-4">
      <div class="art-stage">
        <img src="{imgs["surfaces"]}" alt="">
      </div>
      <div class="bay-body">
        <div class="bay-head">
          <div class="bay-title-row">
            <span class="layer-num">LAYER 4</span>
            <span class="layer-path"><code>surfaces/</code></span>
          </div>
          <span class="badge-ok">HTTP + MCP + CLI</span>
        </div>
        <div class="layer-role">Thin outer shell wiring human screens, REST endpoints, CLI commands, and dual-era MCP transport.</div>
        <div class="chips">
          <span class="chip">FastAPI entrypoint</span>
          <span class="chip">Jinja2 HTML workbench</span>
          <span class="chip">Stateless /mcp</span>
          <span class="chip">sd CLI</span>
        </div>
      </div>
    </div>

    <!-- LAYER 3: features/<slug>/ -->
    <div class="bay bay-3">
      <div class="art-stage">
        <img src="{imgs["features"]}" alt="">
      </div>
      <div class="bay-body">
        <div class="bay-head">
          <div class="bay-title-row">
            <span class="layer-num">LAYER 3</span>
            <span class="layer-path"><code>features/&lt;slug&gt;/</code></span>
          </div>
          <span class="badge-danger">&#10005; NEVER IMPORT SIBLINGS</span>
        </div>
        <div class="layer-role">Self-contained vertical domain slices. Run <code>sd eject-example</code> and build your own slices side by side.</div>
        <div class="slices-row">
          <div class="slice-box starter">
            <div class="slice-name">example_notes/</div>
            <div class="slice-desc">Starter CRUD + gated dispatch slice</div>
          </div>
          <div class="wall-sep">
            <div class="wall-line"></div>
            <div class="wall-x">&#10005;</div>
          </div>
          <div class="slice-box">
            <div class="slice-name">your_slice_a/</div>
            <div class="slice-desc">Routes, SQL, MCP tools, actions</div>
          </div>
          <div class="wall-sep">
            <div class="wall-line"></div>
            <div class="wall-x">&#10005;</div>
          </div>
          <div class="slice-box">
            <div class="slice-name">your_slice_b/</div>
            <div class="slice-desc">Zero coupling to sibling folders</div>
          </div>
        </div>
      </div>
    </div>

    <!-- LAYER 2: domain/ -->
    <div class="bay bay-2">
      <div class="art-stage">
        <img src="{imgs["domain"]}" alt="">
      </div>
      <div class="bay-body">
        <div class="bay-head">
          <div class="bay-title-row">
            <span class="layer-num">LAYER 2</span>
            <span class="layer-path"><code>domain/</code></span>
          </div>
          <span class="badge-ok">POLICY GRAMMAR</span>
        </div>
        <div class="layer-role">Optional shared rules, agent capability roles, and System-1 referee prompts used across slices.</div>
        <div class="chips">
          <span class="chip">RoleSpec registry</span>
          <span class="chip">Decision questions</span>
          <span class="chip">Domain policy helpers</span>
        </div>
      </div>
    </div>

    <!-- LAYER 1: core/ -->
    <div class="bay bay-1">
      <div class="art-stage">
        <img src="{imgs["core"]}" alt="">
      </div>
      <div class="bay-body">
        <div class="bay-head">
          <div class="bay-title-row">
            <span class="layer-num">LAYER 1</span>
            <span class="layer-path"><code>core/</code></span>
          </div>
          <span class="badge-ok">&lt;= 450 LOC / MODULE</span>
        </div>
        <div class="layer-role">Deterministic security, multi-actor tenancy, approval latches, and agent auth. Zero server LLM loops.</div>
        <div class="chips">
          <span class="chip">Postgres 17 RLS</span>
          <span class="chip">OAuth 2.1 + PKCE</span>
          <span class="chip">Dual-Era MCP</span>
          <span class="chip">Actions &amp; Sweeper</span>
          <span class="chip">Decisions</span>
          <span class="chip">KB</span>
          <span class="chip">CSRF</span>
        </div>
      </div>
    </div>
  </div>
</body>
</html>
"""


def main() -> None:
    imgs = {
        "surfaces": _b64_png(ROOT / "demo/assets/demo-agents.png"),
        "features": _b64_png(ROOT / "assets/brand/icon-slice.png"),
        "domain": _b64_png(ROOT / "assets/brand/icon-dial.png"),
        "core": _b64_png(ROOT / "assets/brand/icon-starter.png"),
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        try:
            for theme in ("dark", "light"):
                page = browser.new_page(
                    viewport={"width": 1220, "height": 832},
                    device_scale_factor=2,
                )
                page.set_content(_build_html(theme, imgs), wait_until="networkidle")
                page.evaluate("() => document.fonts.ready")
                out = ROOT / "assets/brand" / f"layers-architecture-{theme}.png"
                page.screenshot(path=str(out), omit_background=False)
                page.close()
                print(f"Saved {out} ({out.stat().st_size // 1024} KB)")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
