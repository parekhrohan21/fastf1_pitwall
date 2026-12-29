"""
Global design tokens, canonical F1 colour palettes, theme state, and CSS / PWA injection.

Provides:
  - `TEAM_COLOURS`: Multi-era constructor livery hex lookup (2014–present + aliases).
  - `COMPOUND_COLOURS`: Single source of truth for Pirelli tyre compound `fill`, `text`,
    and `letter` tokens across all charts and badges.
  - `TRACK_STATUS_MAP` & `MATPLOTLIB_THEME`: FIA track-flag labels and transparent rcParams.
  - `_toggle_theme()` & `inject_styles()`: Dynamic constructor-accent CSS variables,
    high-contrast Dark/Light BaseWeb widget overrides, and links to the PWA manifest and icons in ./static.
"""

import streamlit as st
import streamlit.components.v1 as components
# ── Constants ─────────────────────────────────────────────────────────────────
TEAM_COLOURS = {
    # ── 2024–2025 active grid ─────────────────────────────────────────────────
    "Red Bull Racing":   "#3671C6",   # RB blue
    "Ferrari":           "#E8002D",   # Scuderia red
    "Mercedes":          "#27F4D2",   # silver-teal
    "McLaren":           "#FF8000",   # papaya orange
    "Aston Martin":      "#229971",   # British racing green
    "Alpine":            "#FF87BC",   # French blue/pink
    "Williams":          "#64C4FF",   # navy-sky blue
    "RB":                "#6692FF",   # 2024 AlphaTauri rebrand (VCARB)
    "Kick Sauber":       "#52E252",   # lime green (2024 Sauber rebrand)
    "Haas F1 Team":      "#B6BABD",   # silver-grey

    # ── 2020–2023 predecessor names ───────────────────────────────────────────
    "AlphaTauri":        "#4E7C9B",   # navy blue (2020–2023)
    "Alfa Romeo":        "#B12039",   # dark crimson (2019–2023)
    "Alfa Romeo Racing": "#B12039",   # alternate FastF1 name (2019–2020)
    "Racing Point":      "#F596C8",   # bubblegum pink (2019–2020)

    # ── 2018–2019 era ─────────────────────────────────────────────────────────
    "Renault":           "#FFF500",   # bright Renault yellow (2016–2020)
    "Force India":       "#F596C8",   # magenta pink (2008–2018)
    "Toro Rosso":        "#469BFF",   # powder blue (2006–2019)
    "Haas":              "#B6BABD",   # alternate short name for Haas
    "Sauber":            "#B12039",   # Sauber red (2010–2018 pre-Alfa livery)

    # ── 2015–2017 era ─────────────────────────────────────────────────────────
    "Manor Racing":      "#E8002D",   # inherited red from Marussia/Ferrari customer
    "Manor Marussia":    "#E8002D",   # 2015 transition name
    "Lotus F1 Team":     "#FFB800",   # black & gold (2012–2015)
    "Lotus":             "#FFB800",   # short-form used by FastF1
    "Red Bull":          "#3671C6",   # alternate short name FastF1 sometimes returns

    # ── 2014–2016 era ─────────────────────────────────────────────────────────
    "Marussia":          "#AE1B28",   # deep maroon red (2012–2014)
    "Caterham":          "#00A550",   # Caterham green (2012–2014)
    "HRT":               "#C0C0C0",   # silver-grey (Hispania Racing, 2010–2012)

    # ── Fallback aliases (FastF1 occasionally uses shortened names) ────────────
    "Mercedes AMG":      "#27F4D2",
    "Red Bull Racing Honda": "#3671C6",
    "Scuderia Ferrari":  "#E8002D",
    "McLaren Honda":     "#FF8000",
    "McLaren Renault":   "#FF8000",
    "Racing Bulls":      "#6692FF",   # 2024 mid-season rename of VCARB / RB
}


# Single source of truth for compound colours.
# Keys are UPPER-CASE compound names.
# fill   → background hex used in charts / badges
# text   → label text colour (for contrast on filled backgrounds)
# letter → single-character abbreviation shown on tyre badge
COMPOUND_COLOURS = {
    "SOFT":         {"fill": "#FF3333", "text": "#ffffff", "letter": "S"},
    "MEDIUM":       {"fill": "#FFD700", "text": "#111111", "letter": "M"},
    "HARD":         {"fill": "#CCCCCC", "text": "#111111", "letter": "H"},
    "INTERMEDIATE": {"fill": "#39B54A", "text": "#ffffff", "letter": "I"},
    "WET":          {"fill": "#0067FF", "text": "#ffffff", "letter": "W"},
    "UNKNOWN":      {"fill": "#888888", "text": "#ffffff", "letter": "?"},
}

TRACK_STATUS_MAP = {
    "1": ("🟢", "Clear"), "2": ("🟡", "Yellow"),
    "4": ("🚗", "Safety Car"), "5": ("🔴", "Red Flag"),
    "6": ("🐢", "VSC"), "7": ("🐢", "VSC End"),
}

MATPLOTLIB_THEME = {
    "font.family": "DejaVu Sans",
    "xtick.labelsize": 10, "ytick.labelsize": 10,
    "figure.facecolor": "none",
    "axes.facecolor": "none",
    "axes.edgecolor": "#888888",
    "text.color": "#888888",
    "axes.labelcolor": "#888888",
    "xtick.color": "#888888",
    "ytick.color": "#888888",
    "savefig.transparent": True,
}




# Initialize theme state early so CSS is applied on every render
if "dark_mode" not in st.session_state:
    st.session_state["dark_mode"] = True

# Material Design 3 layer (#224). Loaded after every other rule, so it decides the look of the
# page, sidebar and controls. The tokens match web/replay.css; keep the two in step. The team
# accent (--primary-color) still colours data: banners, chart lines and metric accents.
_MD_DARK = """
--md-primary: #ffb77c; --md-on-primary: #4d2700; --md-secondary-container: #5b4231; --md-on-secondary-container: #ffdcc3;
--md-surface: #17130f; --md-surface-low: #1f1b17; --md-surface-container: #231f1b; --md-surface-high: #2e2925; --md-surface-highest: #393430;
--md-on-surface: #ece0da; --md-on-surface-variant: #d6c3b6; --md-outline: #9e8e82; --md-outline-variant: #51443b;
"""
_MD_LIGHT = """
--md-primary: #8f4e00; --md-on-primary: #ffffff; --md-secondary-container: #fdddc6; --md-on-secondary-container: #2b170a;
--md-surface: #fff8f5; --md-surface-low: #fff1e9; --md-surface-container: #faebe2; --md-surface-high: #f4e5dc; --md-surface-highest: #eee0d7;
--md-on-surface: #211a15; --md-on-surface-variant: #51443b; --md-outline: #837469; --md-outline-variant: #d6c3b6;
"""
# Continues the ":root {" block that inject_styles opens with the tokens above
_MD_RULES = """
--md-emphasized: cubic-bezier(0.2, 0, 0, 1); --md-spring: cubic-bezier(0.34, 1.35, 0.64, 1);
}
/* Surfaces and type */
html, body, [data-testid="stAppViewContainer"], [data-testid="stAppViewContainer"] > .main, section.main > div.block-container,
[data-testid="stHeader"], [data-testid="stToolbar"], header[data-testid="stHeader"] {
background-color: var(--md-surface) !important; color: var(--md-on-surface) !important; border-bottom: 0 !important;
}
[data-testid="stDecoration"] { display: none; }
[data-testid="stSidebar"] { background-color: var(--md-surface-low) !important; border: 0 !important; }
body, button, input, textarea, p, li, label, td, th, h1, h2, h3, h4, h5, h6,
[data-testid="stMarkdownContainer"], [data-testid="stMarkdownContainer"] div { font-family: Roboto, system-ui, -apple-system, "Segoe UI", sans-serif; }
body, p, li, label, td { font-weight: 400; }
h1, h2, h3, h4 { font-weight: 500 !important; letter-spacing: 0 !important; }
label[data-baseweb] { text-transform: none; letter-spacing: 0; font-size: 14px !important; opacity: 1; }
[data-testid="stCaptionContainer"] { font-size: 12px; letter-spacing: 0; opacity: 1; }
[data-testid="stCaptionContainer"] p { color: var(--md-on-surface-variant) !important; }

/* Buttons: filled for the main action, tonal for the rest. Corners tighten while pressed. */
.stButton > button, .stDownloadButton > button, .stLinkButton > a, .stFormSubmitButton > button {
min-height: 48px; padding: 10px 24px; border: 0 !important; border-radius: 24px; box-shadow: none !important; letter-spacing: 0.1px;
background: var(--md-secondary-container) !important; transform: none !important;
transition: border-radius 0.3s var(--md-spring), filter 0.2s;
}
.stButton > button::after { display: none; }
.stButton > button *, .stDownloadButton > button *, .stLinkButton > a *, .stFormSubmitButton > button * { color: var(--md-on-secondary-container) !important; font-weight: 500; }
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primaryFormSubmit"] { background: var(--md-primary) !important; }
.stButton > button[kind="primary"] *, .stFormSubmitButton > button[kind="primaryFormSubmit"] * { color: var(--md-on-primary) !important; }
.stButton > button:hover, .stDownloadButton > button:hover, .stLinkButton > a:hover, .stFormSubmitButton > button:hover { filter: brightness(1.08); }
.stButton > button:active, .stDownloadButton > button:active, .stLinkButton > a:active, .stFormSubmitButton > button:active { border-radius: 12px; }
.stButton > button:disabled { opacity: 0.38; }
button:focus-visible, a:focus-visible, [role="tab"]:focus-visible { outline: 3px solid var(--md-primary) !important; outline-offset: 2px; }

/* Tabs */
[data-testid="stTabs"] [role="tablist"] { gap: 0; border-bottom: 1px solid var(--md-outline-variant) !important; }
[data-testid="stTabs"] [role="tab"] { height: 48px; padding: 0 16px !important; border-radius: 12px 12px 0 0; transition: background-color 0.2s; }
[data-testid="stTabs"] [role="tab"] p { font-size: 14px !important; font-weight: 500; color: var(--md-on-surface-variant) !important; }
[data-testid="stTabs"] [role="tab"]:hover { background: var(--md-surface-container); }
[data-testid="stTabs"] [role="tab"][aria-selected="true"] p { color: var(--md-primary) !important; }
[data-testid="stTabs"] [data-baseweb="tab-highlight"] { height: 3px; border-radius: 3px 3px 0 0; background: var(--md-primary) !important; transition: all 0.4s var(--md-emphasized) !important; }
[data-testid="stTabs"] [data-baseweb="tab-border"] { display: none; }
[data-testid="stTabs"] [role="tabpanel"] { animation: mdFadeThrough 0.3s var(--md-emphasized); }

/* Cards */
.metric-card, .driver-banner, .weather-strip, .tyre-badge, .session-info-header,
[data-testid="stExpander"], [data-testid="stExpander"] details, [data-testid="stExpander"] summary, [data-testid="stAlert"] > div {
background: var(--md-surface-container) !important; border-color: transparent !important; box-shadow: none !important;
}
.metric-card, .weather-strip, [data-testid="stExpander"], [data-testid="stExpander"] details { border-radius: 16px !important; }
.driver-banner, .session-info-header { border-radius: 28px !important; }
.metric-card { transition: background-color 0.2s; }
.metric-card:hover { transform: none; background: var(--md-surface-high) !important; }
.metric-value { font-weight: 500; }
.metric-label, .metric-sub, .section-title { letter-spacing: 0 !important; text-transform: none !important; color: var(--md-on-surface-variant) !important; }
.metric-label, .metric-sub { font-size: 12px !important; }
.section-title { font-size: 16px !important; font-weight: 500 !important; color: var(--md-on-surface) !important; }
[data-testid="stAlert"] { border: 0 !important; border-radius: 16px !important; }
[data-testid="stExpander"] summary { border-radius: 16px !important; }
[data-testid="stExpander"] summary:hover { background: var(--md-surface-high) !important; }
hr { border-color: var(--md-outline-variant) !important; }

/* Fields and menus */
[data-baseweb="select"] > div, [data-testid="stSidebar"] [data-baseweb="select"] > div, [data-testid="stSidebar"] [data-baseweb="select"] > div:hover,
[data-baseweb="input"], [data-baseweb="base-input"], [data-baseweb="textarea"], [data-testid="stTextInput"] input, [data-testid="stNumberInput"] input {
background-color: var(--md-surface-highest) !important; border-color: transparent !important; border-radius: 12px !important;
}
[data-testid="stSidebar"] [data-baseweb="select"] [role="combobox"], [data-baseweb="select"] > div > div { background-color: transparent !important; }
[data-baseweb="select"] > div:focus-within, [data-baseweb="input"]:focus-within { box-shadow: 0 0 0 2px var(--md-primary) !important; }
[data-baseweb="popover"] [data-baseweb="menu"], ul[data-testid="stSelectboxVirtualDropdown"], ul[data-testid="stSelectboxVirtualDropdown"] li,
[data-baseweb="popover"] li, [data-baseweb="menu"] li { background-color: var(--md-surface-container) !important; }
[data-baseweb="popover"] li:hover, [data-baseweb="popover"] li:hover > div, [data-baseweb="popover"] li[aria-selected="true"],
[data-baseweb="popover"] li[aria-selected="true"] > div { background-color: var(--md-surface-highest) !important; }
[data-baseweb="select"] input[role="combobox"] { background-color: transparent !important; }
[data-baseweb="select"] [data-baseweb="tag"] { background-color: var(--md-secondary-container) !important; border: 0 !important; border-radius: 8px; }
[data-baseweb="select"] [data-baseweb="tag"] * { color: var(--md-on-secondary-container) !important; -webkit-text-fill-color: currentColor !important; }
[data-testid="stSegmentedControl"] button, [data-testid="stButtonGroup"] button { min-height: 40px; border-color: var(--md-outline) !important; background: transparent !important; }
[data-testid="stButtonGroup"] button[kind$="Active"] { background: var(--md-secondary-container) !important; }
[data-testid="stButtonGroup"] button[kind$="Active"] p { color: var(--md-on-secondary-container) !important; }

@keyframes mdFadeThrough { from { opacity: 0; transform: translateY(8px); } }
@media (prefers-reduced-motion: reduce) {
*, *::before, *::after { animation-duration: 0.01ms !important; animation-iteration-count: 1 !important; transition-duration: 0.01ms !important; }
}
"""

# Light mode only: parts that Streamlit and Plotly draw with the dark base theme's colours
_MD_LIGHT_FIXES = """
.js-plotly-plot :is([class$="tick"], [class^="g-x"], [class^="g-y"], .angular-axis, .radial-axis, .colorbar, .textpoint) text,
.js-plotly-plot text:is(.gtitle, .legendtext, .legendtitletext, .bartext-outside),
.js-plotly-plot text.annotation-text:is([style*="fill: rgb(230, 234, 241)"], [style*="fill: rgb(232, 232, 232)"], [style*="fill: rgb(255, 255, 255)"]) { fill: var(--md-on-surface-variant) !important; }
[data-testid="stRadio"] label[data-baseweb="radio"] > div:first-child > div { background-color: transparent !important; }
[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) > div:first-child { background-color: var(--md-primary) !important; }
[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) > div:first-child > div { background-color: var(--md-surface) !important; }
[data-testid="stRadio"] label[data-baseweb="radio"]:not(:has(input:checked)) > div:first-child { box-shadow: inset 0 0 0 2px var(--md-on-surface-variant); background: transparent !important; }
[data-testid="stTooltipIcon"] svg { stroke: var(--md-on-surface-variant) !important; }
[data-testid="stTabs"] [data-testid^="stTabsScroll"] { background: var(--md-surface) !important; color: var(--md-on-surface) !important; }
"""


def _toggle_theme():
    """Called before rerun — so the CSS block above sees the new value immediately."""
    if "dark_mode" not in st.session_state:
        st.session_state["dark_mode"] = True
    st.session_state["dark_mode"] = not st.session_state["dark_mode"]

def inject_styles(primary_colour="#FF8700"):
    """
    Inject the W3C Progressive Web App manifest and global Dark/Light Pit Wall stylesheet.

    Applies `primary_colour` (resolved from Driver 1's constructor livery) as the active
    accent colour across cards, buttons, sliders, and BaseWeb dropdown portals.
    """
    if "dark_mode" not in st.session_state:
        st.session_state["dark_mode"] = True
    dark_mode = st.session_state["dark_mode"]
    # ── Progressive Web App (PWA) Injection ───────────────────────────────────────
    # Streamlit gives no access to the page <head>, so an invisible HTML component adds
    # the tags to the parent document. The manifest and icons are real files in ./static
    # (served at app/static/ because .streamlit/config.toml sets enableStaticServing).
    # Links are resolved from the page address, so they also work under a sub-path.
    # See #10 (first version) and #223 (served files instead of embedded data).
    components.html(
        """
        <script>
            (function() {
                const parentDoc = window.parent.document;
                const asset = name => new URL("app/static/" + name, parentDoc.baseURI).href;

                // Remove any stale manifest link before injecting a fresh one
                const existing = parentDoc.querySelector('link[rel="manifest"]');
                if (existing) existing.remove();
                const manifestLink = parentDoc.createElement("link");
                manifestLink.rel = "manifest";
                manifestLink.href = asset("manifest.json");
                // Send cookies, so it still loads when the host puts a login in front of the app
                manifestLink.crossOrigin = "use-credentials";
                parentDoc.head.appendChild(manifestLink);

                // ── Phones: close the sidebar once a load starts ─────────────────
                // It covers the whole dashboard there. The previous handler is replaced,
                // because one left by a removed iframe no longer runs.
                const win = window.parent;
                if (win.__pitwallLoadTap) parentDoc.removeEventListener("click", win.__pitwallLoadTap);
                win.__pitwallLoadTap = event => {
                    const btn = event.target.closest('[data-testid="stSidebar"] button');
                    if (!btn || !btn.textContent.includes("Load Session") || win.innerWidth > 768) return;
                    win.setTimeout(() => {
                        const close = parentDoc.querySelector('[data-testid="stSidebarCollapseButton"] button');
                        const open = parentDoc.querySelector('[data-testid="stSidebar"][aria-expanded="true"]');
                        if (open && close) close.click();
                    }, 300);   // after Streamlit has handled the tap
                };
                parentDoc.addEventListener("click", win.__pitwallLoadTap);

                // ── iOS Safari meta tags ─────────────────────────────────────────
                const iosMeta = {
                    "apple-mobile-web-app-capable": "yes",
                    "apple-mobile-web-app-status-bar-style": "black-translucent",
                    "apple-mobile-web-app-title": "Pit Wall",
                    "mobile-web-app-capable": "yes"
                };
                for (const [name, content] of Object.entries(iosMeta)) {
                    if (!parentDoc.querySelector(`meta[name="${name}"]`)) {
                        const meta = parentDoc.createElement("meta");
                        meta.name = name;
                        meta.content = content;
                        parentDoc.head.appendChild(meta);
                    }
                }

                // ── Apple Touch Icon (192 PNG) ───────────────────────────────────
                if (!parentDoc.querySelector('link[rel="apple-touch-icon"]')) {
                    const appleIcon = parentDoc.createElement("link");
                    appleIcon.rel = "apple-touch-icon";
                    appleIcon.href = asset("icon-192.png");
                    parentDoc.head.appendChild(appleIcon);
                }

                // ── Meta description ─────────────────────────────────────────────
                if (!parentDoc.querySelector('meta[name="description"]')) {
                    const desc = parentDoc.createElement("meta");
                    desc.name = "description";
                    desc.content = "Professional F1 telemetry dashboard built with FastF1 and Streamlit.";
                    parentDoc.head.appendChild(desc);
                }

                // ── OG / Twitter card tags for share previews ────────────────────
                const ogTags = [
                    {"property": "og:title",       "content": "Pit Wall — F1 Telemetry"},
                    {"property": "og:description",  "content": "Explore F1 lap telemetry, driver comparisons and race replays."},
                    {"property": "og:type",         "content": "website"},
                    {"name":     "twitter:card",    "content": "summary"}
                ];
                ogTags.forEach(({property, name, content}) => {
                    const attr = property || name;
                    const attrName = property ? "property" : "name";
                    if (!parentDoc.querySelector(`meta[${attrName}="${attr}"]`)) {
                        const tag = parentDoc.createElement("meta");
                        if (property) tag.setAttribute("property", property);
                        else tag.name = name;
                        tag.content = content;
                        parentDoc.head.appendChild(tag);
                    }
                });
            })();
        </script>
        """,
        height=0,
    )


    # ── Page-transition JS ────────────────────────────────────────────────────────
    # Streamlit re-renders by toggling a [data-stale="true"] attribute on the root.
    # We watch for that attribute flip and replay the pageEnter animation each time.
    components.html(
        """
        <script>
        (function () {
            const parentDoc = window.parent.document;

            function replayAnimation() {
                const targets = parentDoc.querySelectorAll(
                    'section.main > div.block-container, [data-testid="stMain"]'
                );
                targets.forEach(el => {
                    el.style.animation = 'none';
                    // Force reflow so the browser registers the reset
                    void el.offsetHeight;
                    el.style.animation = '';
                });
            }

            // Observe the stale attribute on the Streamlit root
            const root = parentDoc.querySelector('[data-testid="stApp"]')
                      || parentDoc.body;
            const observer = new MutationObserver((mutations) => {
                for (const m of mutations) {
                    if (m.attributeName === 'data-stale') {
                        const wasStale = m.oldValue === 'true';
                        const nowFresh = root.getAttribute('data-stale') === 'false';
                        if (wasStale && nowFresh) {
                            // A rerender just finished — replay transition
                            requestAnimationFrame(replayAnimation);
                        }
                    }
                }
            });
            observer.observe(root, { attributes: true, attributeOldValue: true });
        })();
        </script>
        """,
        height=0,
    )

    # ── Custom CSS ────────────────────────────────────────────────────────────────
    st.markdown("""<!-- ── Google Font: Roboto, the Material Design typeface ── -->
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Roboto:wght@400;500;700&display=swap" rel="stylesheet">
<style>
    :root {
    --primary-color: var(--primary-color);
    --primary-rgb: 255, 135, 0;
    }
    /* ═══════════════════════════════════════════════════════════
       KEYFRAME ANIMATIONS
    ═══════════════════════════════════════════════════════════ */
    @keyframes fadeIn {
    from { opacity: 0; }
    to   { opacity: 1; }
    }
    @keyframes slideUp {
    from { opacity: 0; transform: translateY(18px); }
    to   { opacity: 1; transform: translateY(0); }
    }
    @keyframes slideInLeft {
    from { opacity: 0; transform: translateX(-14px); }
    to   { opacity: 1; transform: translateX(0); }
    }
    @keyframes shimmer {
    0%   { background-position: -800px 0; }
    100% { background-position:  800px 0; }
    }
    @keyframes pulse {
    0%, 100% { opacity: 1; }
    50%       { opacity: 0.55; }
    }
    @keyframes accentGrow {
    from { width: 0; }
    to   { width: 100%; }
    }
    /* Rich page-enter: fade + rise + very subtle scale */
    @keyframes pageEnter {
    0%   { opacity: 0; transform: translateY(14px) scale(0.995); filter: blur(3px); }
    60%  { opacity: 1; filter: blur(0); }
    100% { opacity: 1; transform: translateY(0) scale(1); filter: blur(0); }
    }

    /* ═══════════════════════════════════════════════════════════
       BASE FONT
    ═══════════════════════════════════════════════════════════ */
    html, body, * {
    font-family: Roboto, -apple-system, BlinkMacSystemFont, "Segoe UI",
                 Roboto, Helvetica, Arial, sans-serif;
    font-weight: 300;
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
    }

    /* Restore Google Material Symbols icons */
    .material-symbols-rounded,
    .material-symbols-outlined,
    [data-testid="collapsedControl"] span,
    button[kind="header"] span {
    font-family: "Material Symbols Rounded", "Material Symbols Outlined" !important;
    font-weight: 400 !important;
    }

    /* ═══════════════════════════════════════════════════════════
       PAGE & SIDEBAR BASE
    ═══════════════════════════════════════════════════════════ */
    [data-testid="stAppViewContainer"] {
    background-color: var(--background-color);
    color: var(--text-color);
    /* smooth background when theme switches */
    transition: background-color 0.35s ease, color 0.35s ease;
    }
    /* Main content: rich entry every rerender */
    [data-testid="stMain"],
    section.main > div.block-container {
    animation: pageEnter 0.45s cubic-bezier(0.22, 1, 0.36, 1) both;
    /* smooth background when theme switches */
    transition: background-color 0.35s ease, color 0.35s ease;
    }
    [data-testid="stSidebar"] {
    background-color: var(--secondary-background-color) !important;
    border-right: 1px solid rgba(128,128,128,0.12) !important;
    transition: background-color 0.35s ease, transform 0.4s ease;
    }
    section[data-testid="stSidebar"][data-collapsed="false"] {
    animation: slideInLeft 0.4s cubic-bezier(0.22, 1, 0.36, 1) forwards;
    }
    [data-testid="stSidebar"] .stButton > button { width: 100%; }

    /* ═══════════════════════════════════════════════════════════
       IMAGES / MEDIA
    ═══════════════════════════════════════════════════════════ */
    img, canvas, video {
    max-width: 100% !important;
    height: auto !important;
    transition: opacity 0.3s ease;
    }

    /* ═══════════════════════════════════════════════════════════
       TYPOGRAPHY
    ═══════════════════════════════════════════════════════════ */
    h1, h2, h3 {
    letter-spacing: -0.5px;
    font-weight: 600;
    color: var(--text-color);
    }

    .section-title {
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 2px;
    text-transform: uppercase;
    color: var(--primary-color);
    margin: 36px 0 18px;
    display: flex;
    align-items: center;
    gap: 12px;
    animation: slideUp 0.4s ease both;
    opacity: 0.9;
    }
    .section-title::before {
    content: '';
    width: 3px;
    height: 14px;
    border-radius: 2px;
    background: var(--primary-color);
    flex-shrink: 0;
    }
    .section-title::after {
    content: '';
    flex: 1;
    height: 1px;
    background: linear-gradient(to right, rgba(var(--primary-rgb),0.25), rgba(128,128,128,0.08));
    }

    /* ═══════════════════════════════════════════════════════════
       METRIC CARDS
    ═══════════════════════════════════════════════════════════ */
    .metric-card {
    background: var(--secondary-background-color);
    border: 1px solid rgba(128,128,128,0.15);
    border-radius: 20px;
    padding: 18px 18px 16px;
    text-align: center;
    position: relative;
    overflow: hidden;
    min-width: 0;
    box-sizing: border-box;
    transition: transform 0.25s cubic-bezier(0.34,1.56,0.64,1),
                border-color 0.25s ease,
                box-shadow 0.25s ease;
    animation: slideUp 0.45s ease both;
    }
    .metric-card::before {
    /* Subtle top accent line */
    content: '';
    position: absolute;
    top: 0; left: 0; right: 0;
    height: 2px;
    background: linear-gradient(to right, var(--primary-color), transparent);
    opacity: 0;
    transition: opacity 0.3s ease;
    }
    .metric-card:hover {
    transform: translateY(-4px) scale(1.015);
    border-color: rgba(var(--primary-rgb),0.3);
    box-shadow: 0 12px 32px rgba(0,0,0,0.18), 0 0 0 1px rgba(var(--primary-rgb),0.12);
    }
    .metric-card:hover::before { opacity: 1; }

    .metric-label {
    font-size: 10px;
    color: #8e8e93;
    letter-spacing: 1.8px;
    text-transform: uppercase;
    font-weight: 500;
    }
    .metric-value {
    font-size: clamp(18px, 2.5vw, 26px);
    font-weight: 300;
    color: var(--text-color);
    margin-top: 10px;
    letter-spacing: -0.5px;
    transition: color 0.2s ease;
    }
    .metric-sub { font-size: 11px; color: #8e8e93; margin-top: 4px; font-weight: 300; }

    /* ═══════════════════════════════════════════════════════════
       DRIVER BANNER
    ═══════════════════════════════════════════════════════════ */
    .driver-banner {
    border-radius: 20px;
    padding: 16px 160px 16px 22px;
    margin-bottom: 14px;
    border: 1px solid rgba(128,128,128,0.15);
    background: var(--secondary-background-color);
    display: flex;
    align-items: center;
    gap: 14px;
    min-width: 0;
    box-sizing: border-box;
    flex-wrap: nowrap;
    transition: border-color 0.3s ease, box-shadow 0.3s ease;
    animation: slideUp 0.4s ease both;
    position: relative;
    overflow: visible;
    }
    .driver-banner::after {
    content: '';
    position: absolute;
    left: 0; top: 0; bottom: 0;
    width: 3px;
    background: var(--colour, var(--primary-color));
    border-radius: 0 2px 2px 0;
    }
    .driver-banner:hover {
    border-color: rgba(var(--primary-rgb),0.25);
    box-shadow: 0 6px 24px rgba(0,0,0,0.1);
    }
    .team-badge {
    position: absolute;
    top: 50%;
    right: 18px;
    transform: translateY(-50%);
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 6px;
    transition: transform 0.3s ease;
    z-index: 2;
    }
    .team-logo {
    height: 36px;
    width: 110px;
    background: right center / contain no-repeat;
    opacity: 0.85;
    filter: drop-shadow(0 2px 6px rgba(0,0,0,0.15));
    transition: opacity 0.3s ease;
    }
    .team-name-label {
    font-size: 9px;
    letter-spacing: 1.5px;
    text-transform: uppercase;
    color: #8e8e93;
    font-weight: 600;
    text-align: right;
    white-space: nowrap;
    }
    .driver-banner:hover .team-badge {
    transform: translateY(-50%) scale(1.04);
    }
    .driver-banner:hover .team-logo {
    opacity: 1;
    }
    .driver-code {
    font-size: clamp(26px, 4vw, 34px);
    font-weight: 200;
    letter-spacing: -1px;
    color: var(--colour, var(--primary-color));
    line-height: 1;
    }
    .driver-meta {
    font-size: 10px;
    color: #8e8e93;
    letter-spacing: 1.5px;
    text-transform: uppercase;
    font-weight: 500;
    }
    .driver-headshot {
    width: 64px;
    height: 64px;
    border-radius: 50%;
    object-fit: cover;
    object-position: top center;
    border: 2.5px solid var(--colour, var(--primary-color));
    box-shadow: 0 4px 16px rgba(0,0,0,0.25);
    flex-shrink: 0;
    transition: transform 0.3s ease, box-shadow 0.3s ease;
    background: rgba(128,128,128,0.08);
    }
    .driver-banner:hover .driver-headshot {
    transform: scale(1.06);
    box-shadow: 0 6px 22px rgba(0,0,0,0.35);
    }

    /* ═══════════════════════════════════════════════════════════
       TYRE BADGE
    ═══════════════════════════════════════════════════════════ */
    .tyre-badge {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    border-radius: 24px;
    padding: 5px 14px 5px 5px;
    font-size: 12px;
    font-weight: 600;
    background: var(--secondary-background-color);
    border: 1px solid rgba(128,128,128,0.25);
    max-width: 100%;
    box-sizing: border-box;
    transition: transform 0.2s ease, box-shadow 0.2s ease;
    }
    .tyre-badge:hover {
    transform: scale(1.04);
    box-shadow: 0 4px 12px rgba(0,0,0,0.12);
    }
    .tyre-dot {
    width: 26px; height: 26px; border-radius: 50%; flex-shrink: 0;
    display: flex; align-items: center; justify-content: center;
    font-size: 10px; font-weight: 800;
    box-shadow: 0 2px 6px rgba(0,0,0,0.25);
    }

    /* ═══════════════════════════════════════════════════════════
       WEATHER STRIP
    ═══════════════════════════════════════════════════════════ */
    .weather-strip {
    display: flex; gap: 18px; flex-wrap: wrap;
    background: var(--secondary-background-color);
    border: 1px solid rgba(128,128,128,0.15);
    border-radius: 20px;
    padding: 14px 20px;
    font-size: 13px;
    color: #a0a0a0;
    font-weight: 300;
    margin-top: 10px;
    width: 100%;
    box-sizing: border-box;
    animation: slideUp 0.5s ease both;
    transition: border-color 0.3s ease;
    }
    .weather-strip:hover { border-color: rgba(var(--primary-rgb),0.2); }
    .weather-item { display: flex; align-items: center; gap: 5px; flex-shrink: 0; }
    .weather-item strong { color: var(--text-color); font-weight: 500; }

    /* ═══════════════════════════════════════════════════════════
       BUTTONS  — McLaren Orange pill
    ═══════════════════════════════════════════════════════════ */
    .stButton > button {
    background: linear-gradient(135deg, var(--primary-color) 0%, var(--primary-color) 100%);
    color: #fff;
    border: none;
    border-radius: 40px;
    font-weight: 600;
    font-size: 14px;
    padding: 12px 28px;
    letter-spacing: 0.3px;
    transition: transform 0.18s cubic-bezier(0.34,1.56,0.64,1),
                box-shadow 0.2s ease,
                opacity 0.15s ease;
    box-shadow: 0 4px 14px rgba(var(--primary-rgb),0.35);
    width: 100%;
    position: relative;
    overflow: hidden;
    }
    .stButton > button::after {
    /* Shine sweep animation on hover */
    content: '';
    position: absolute;
    top: -50%; left: -60%;
    width: 30%; height: 200%;
    background: rgba(255,255,255,0.18);
    transform: skewX(-20deg);
    transition: left 0.4s ease;
    }
    .stButton > button:hover {
    transform: translateY(-2px) scale(1.02);
    box-shadow: 0 8px 22px rgba(var(--primary-rgb),0.45);
    }
    .stButton > button:hover::after { left: 130%; }
    .stButton > button:active {
    transform: translateY(0) scale(0.97);
    box-shadow: 0 2px 8px rgba(var(--primary-rgb),0.25);
    }

    /* ═══════════════════════════════════════════════════════════
       STREAMLIT TABS — polished, animated indicator
    ═══════════════════════════════════════════════════════════ */
    [data-testid="stTabs"] [role="tab"] {
    font-weight: 500 !important;
    font-size: 13px !important;
    letter-spacing: 0.3px;
    transition: color 0.2s ease;
    padding-bottom: 10px !important;
    }
    [data-testid="stTabs"] [role="tab"][aria-selected="true"] {
    color: var(--primary-color) !important;
    }
    [data-testid="stTabs"] [role="tablist"] {
    border-bottom: 1px solid rgba(128,128,128,0.15) !important;
    }

    /* ═══════════════════════════════════════════════════════════
       PLOTLY / PYPLOT CONTAINERS
    ═══════════════════════════════════════════════════════════ */
    [data-testid="stPlotlyChart"],
    [data-testid="stImage"],
    .element-container {
    animation: slideUp 0.5s ease both;
    }
    /* Subtle border + radius around charts */
    [data-testid="stPlotlyChart"] > div {
    border-radius: 16px;
    overflow: hidden;
    transition: box-shadow 0.3s ease;
    }
    [data-testid="stPlotlyChart"] > div:hover {
    box-shadow: 0 8px 32px rgba(0,0,0,0.12);
    }

    /* ═══════════════════════════════════════════════════════════
       MISCELLANEOUS
    ═══════════════════════════════════════════════════════════ */
    hr { border-color: rgba(128,128,128,0.15); margin: 24px 0; }

    /* Selectbox and widget labels */
    label[data-baseweb] {
    font-size: 11px !important;
    font-weight: 500;
    letter-spacing: 0.5px;
    text-transform: uppercase;
    opacity: 0.6;
    }

    /* Info/warning boxes */
    [data-testid="stAlert"] {
    border-radius: 14px !important;
    border-left: 3px solid var(--primary-color) !important;
    animation: slideUp 0.35s ease both;
    }

    /* Expander */
    [data-testid="stExpander"] {
    border-radius: 14px !important;
    border: 1px solid rgba(128,128,128,0.15) !important;
    transition: box-shadow 0.2s ease;
    }
    [data-testid="stExpander"]:hover {
    box-shadow: 0 4px 16px rgba(0,0,0,0.08);
    }

    /* Spinner */
    [data-testid="stSpinner"] {
    animation: pulse 1.4s ease-in-out infinite;
    }

    /* Caption / footnote */
    [data-testid="stCaptionContainer"] {
    font-size: 11px;
    opacity: 0.55;
    letter-spacing: 0.3px;
    }

    /* ── Back to Home Link ── */
    a.back-home-link {
    display: inline-flex !important;
    align-items: center !important;
    gap: 8px !important;
    padding: 6px 14px !important;
    background: rgba(128, 128, 128, 0.08) !important;
    border: 1px solid rgba(128, 128, 128, 0.2) !important;
    border-radius: 20px !important;
    color: var(--primary-color) !important;
    font-family: Roboto, sans-serif !important;
    font-size: 13px !important;
    font-weight: 600 !important;
    cursor: pointer !important;
    transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1) !important;
    text-decoration: none !important;
    margin-bottom: 20px !important;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.05) !important;
    }
    a.back-home-link:hover {
    background: rgba(128, 128, 128, 0.15) !important;
    border-color: var(--primary-color) !important;
    transform: translateY(-1px) !important;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1) !important;
    text-decoration: none !important;
    }
    a.back-home-link span {
    color: var(--primary-color) !important;
    display: inline-flex !important;
    align-items: center !important;
    }

    .main-back-home {
    display: none !important;
    }

    /* ═══════════════════════════════════════════════════════════
       RESPONSIVE
    ═══════════════════════════════════════════════════════════ */
    @media (max-width: 768px) {
    section.main > div.block-container {
        padding: 1.5rem 0.6rem 2rem !important;
    }

    .main-back-home {
        display: inline-flex !important;
        margin-bottom: 16px !important;
    }
    [data-testid="stSidebar"] a.back-home-link {
        display: none !important;
    }

    .landing-container {
        margin: 20px auto !important;
        padding: 0 10px !important;
    }

    .driver-code   { font-size: 20px !important; }
    .metric-value  { font-size: 14px !important; }
    .tyre-badge    { font-size: 11px !important; }
    .section-title { font-size: 10px !important; letter-spacing: 2px !important; }

    .driver-banner {
        padding: 14px !important;
        flex-direction: column !important;
        align-items: center !important;
        text-align: center !important;
        gap: 12px !important;
    }
    .team-badge {
        position: static !important;
        transform: none !important;
        align-items: center !important;
        margin-top: 8px !important;
    }
    .team-name-label {
        text-align: center !important;
    }
    .team-logo {
        background-position: center !important;
    }
    .driver-banner:hover .team-badge {
        transform: none !important;
    }

    .weather-strip {
        gap: 8px 12px !important;
        font-size: 11px !important;
        justify-content: center !important;
        padding: 10px 14px !important;
        border-radius: 14px !important;
    }
    .weather-strip .weather-item {
        margin-left: 0 !important;
    }

    /* Force standard columns to stack vertically on mobile */
    [data-testid="stHorizontalBlock"] {
        flex-direction: column !important;
        gap: 12px !important;
    }

    /* Keep metric cards as 2x2 grid on mobile */
    [data-testid="stHorizontalBlock"]:has(.metric-card) {
        flex-direction: row !important;
        flex-wrap: wrap !important;
    }
    [data-testid="stHorizontalBlock"]:has(.metric-card) > [data-testid="column"] {
        width: calc(50% - 6px) !important;
        min-width: calc(50% - 6px) !important;
        flex: 1 1 calc(50% - 6px) !important;
    }
    .metric-card {
        padding: 12px 8px 10px !important;
        border-radius: 12px !important;
    }
    .metric-label {
        font-size: 8px !important;
        letter-spacing: 1px !important;
    }
    .metric-value {
        font-size: 14px !important;
        margin-top: 6px !important;
    }
    .metric-sub {
        font-size: 9px !important;
        margin-top: 2px !important;
    }

    /* Matplotlib responsive container - allows shrinking to fit mobile */
    div.element-container:has([data-testid="stImage"]) {
        overflow: hidden !important;
        border-radius: 16px;
        border: 1px solid rgba(128,128,128,0.15);
        background: var(--secondary-background-color);
        padding: 8px;
        margin-bottom: 12px;
        box-sizing: border-box !important;
    }
    div.element-container [data-testid="stImage"] {
        width: 100% !important;
        min-width: auto !important;
    }
    div.element-container [data-testid="stImage"] img {
        max-width: 100% !important;
        height: auto !important;
        object-fit: contain !important;
    }

    /* Compact and scrollable tables on mobile screen sizes */
    table td, table th {
        padding: 4px 6px !important;
        font-size: 11px !important;
    }
    div.element-container:has(table) {
        overflow-x: auto !important;
        -webkit-overflow-scrolling: touch;
    }

    .session-info-header {
        padding: 12px 16px !important;
        gap: 16px !important;
        flex-direction: column !important;
        align-items: center !important;
        text-align: center !important;
    }
    .session-info-header div {
        text-align: center !important;
        justify-content: center !important;
    }
    }
</style>
""", unsafe_allow_html=True)

    if st.session_state.get("dark_mode", True):
        st.markdown("""
<style>
html, body, [data-testid="stAppViewContainer"], [data-testid="stAppViewContainer"] > .main,
section.main > div.block-container {
background-color: #0d0d0d !important;
color: #e8e8e8 !important;
}
html { color-scheme: dark !important; }
[data-testid="stSidebar"] {
background-color: #111111 !important;
}
[data-testid="stSidebar"] * {
color: #e8e8e8 !important;
}
.stSelectbox label, .stCheckbox label, div[data-baseweb] label,
p, span:not([class*="badge"]):not([class*="label"]) {
color: #e8e8e8 !important;
}
/* ── Selectbox control box ── */
[data-testid="stSidebar"] [data-baseweb="select"] > div,
[data-testid="stSidebar"] [data-baseweb="select"] > div:hover,
[data-testid="stSidebar"] [data-baseweb="select"] [role="combobox"] {
background-color: #1e1e1e !important;
border-color: rgba(255,255,255,0.12) !important;
color: #e8e8e8 !important;
}
/* ── Selectbox selected value text ── */
[data-testid="stSidebar"] [data-baseweb="select"] [data-testid="stMarkdownContainer"],
[data-testid="stSidebar"] [data-baseweb="select"] span,
[data-testid="stSidebar"] [data-baseweb="select"] div[class*="ValueContainer"] {
color: #e8e8e8 !important;
}
/* ── Dropdown popup list ── */
[data-baseweb="popover"] [data-baseweb="menu"],
ul[data-testid="stSelectboxVirtualDropdown"] {
background-color: #1a1a1a !important;
border: 1px solid rgba(255,255,255,0.1) !important;
}
[data-baseweb="popover"] li,
[data-baseweb="menu"] li,
ul[data-testid="stSelectboxVirtualDropdown"] li {
background-color: #1a1a1a !important;
color: #e8e8e8 !important;
}
[data-baseweb="popover"] li:hover,
[data-baseweb="menu"] li:hover,
ul[data-testid="stSelectboxVirtualDropdown"] li:hover {
background-color: #2a2a2a !important;
}
/* ── Radio buttons ── */
[data-testid="stSidebar"] [data-testid="stRadio"] label,
[data-testid="stSidebar"] .stRadio span { color: #e8e8e8 !important; }
/* ── Checkbox ── */
[data-testid="stSidebar"] [data-testid="stCheckbox"] label { color: #e8e8e8 !important; }
/* ── Spinner text ── */
[data-testid="stSidebar"] [data-testid="stSpinner"] p { color: #e8e8e8 !important; }
[data-testid="metric-container"] *, .stMetric * { color: #e8e8e8 !important; }
hr { border-color: rgba(255,255,255,0.1) !important; }
[data-testid="stDataFrame"], .dataframe { background: #1a1a1a !important; color: #e8e8e8 !important; }
/* ── Top toolbar / header bar ── */
[data-testid="stHeader"],
[data-testid="stToolbar"],
header[data-testid="stHeader"] {
background-color: #0d0d0d !important;
border-bottom: 1px solid rgba(255,255,255,0.06) !important;
}
[data-testid="stHeader"] * {
color: #e8e8e8 !important;
}
[data-testid="stHeader"] button,
[data-testid="stHeader"] svg {
fill: #e8e8e8 !important;
color: #e8e8e8 !important;
}
[data-testid="stDecoration"] {
background: linear-gradient(90deg, var(--primary-color), transparent) !important;
}
</style>
""", unsafe_allow_html=True)
    else:
        st.markdown("""
<style>
html, body, [data-testid="stAppViewContainer"], [data-testid="stAppViewContainer"] > .main,
section.main > div.block-container {
background-color: #f5f5f7 !important;
color: #111111 !important;
}
[data-testid="stSidebar"] {
background-color: #ffffff !important;
}
[data-testid="stSidebar"] * {
color: #111111 !important;
}
.stSelectbox label, .stCheckbox label, div[data-baseweb] label,
p, span:not([class*="badge"]):not([class*="label"]) {
color: #111111 !important;
}
/* ── Selectbox control box ── */
[data-testid="stSidebar"] [data-baseweb="select"] > div,
[data-testid="stSidebar"] [data-baseweb="select"] > div:hover,
[data-testid="stSidebar"] [data-baseweb="select"] [role="combobox"] {
background-color: #f0f0f0 !important;
border-color: rgba(0,0,0,0.15) !important;
color: #111111 !important;
}
/* ── Selectbox selected value text ── */
[data-testid="stSidebar"] [data-baseweb="select"] [data-testid="stMarkdownContainer"],
[data-testid="stSidebar"] [data-baseweb="select"] span,
[data-testid="stSidebar"] [data-baseweb="select"] div[class*="ValueContainer"] {
color: #111111 !important;
}
/* CHANGE: light-mode selectbox / input boxes rendered black or showed
   white-on-light text when the OS or Streamlit base theme is dark, because
   BaseWeb's atomic Styletron classes set explicit dark-theme text colours
   (#fafafa) on deeply nested value containers (e.g. StyledSingleValue at
   [data-baseweb="select"] > div > div > div). Force every descendant inside
   [data-baseweb="select"] to #111111 and declare a light colour-scheme. */
html { color-scheme: light !important; }  /* native widgets (scrollbars, inputs) draw light */
[data-baseweb="select"] > div,
[data-baseweb="select"] > div > div,
[data-baseweb="select"] [role="combobox"],
[data-baseweb="select"] input,
[data-baseweb="input"],
[data-baseweb="input"] > div,
[data-baseweb="base-input"],
[data-baseweb="base-input"] input,
[data-baseweb="textarea"],
[data-testid="stTextInput"] input,
[data-testid="stNumberInput"] input {
background-color: #f0f0f0 !important;
color: #111111 !important;
-webkit-text-fill-color: #111111 !important;  /* Safari/Chrome paint input text from this, not color */
border-color: rgba(0,0,0,0.15) !important;
}
[data-baseweb="select"],
[data-baseweb="select"] *,
[data-testid="stSelectbox"] [data-baseweb="select"] *,
[data-testid="stMultiSelect"] [data-baseweb="select"] * {
color: #111111 !important;
-webkit-text-fill-color: #111111 !important;
}
/* multiselect chips (e.g. telemetry channels): light orange instead of dark */
[data-baseweb="select"] [data-baseweb="tag"] {
background-color: rgba(255, 135, 0, 0.18) !important;
border: 1px solid rgba(255, 135, 0, 0.35) !important;
}
[data-baseweb="select"] svg { fill: #111111 !important; color: #111111 !important; }
[data-baseweb="select"] [data-testid="stMarkdownContainer"],
[data-baseweb="select"] span,
[data-baseweb="select"] div[class*="ValueContainer"],
[data-baseweb="select"] div[class*="singleValue"] {
color: #111111 !important;
-webkit-text-fill-color: #111111 !important;
}
/* CHANGE: checkbox squares rendered dark grey and the live-timing toggle track
   near-white on the light page. Give both an explicit light-mode look, with the
   brand orange when switched on (selected via :has on the hidden input). */
/* checkbox square: the <span> right inside the label */
[data-testid="stCheckbox"] label[data-baseweb="checkbox"] > span {
background-color: #ffffff !important;
border: 2px solid #6b6b73 !important;
}
[data-testid="stCheckbox"] label[data-baseweb="checkbox"]:has(input:checked) > span {
background-color: #FF8700 !important;
border-color: #FF8700 !important;
}
/* toggle switch track: a toggle's label starts with the track <div> followed by
   the text <div>; a plain checkbox's only <div> is its text, which
   :not(:last-child) excludes */
[data-testid="stCheckbox"] label[data-baseweb="checkbox"] > div:first-of-type:not(:last-child) {
background-color: #c4c4ca !important;
}
[data-testid="stCheckbox"] label[data-baseweb="checkbox"]:has(input:checked) > div:first-of-type:not(:last-child) {
background-color: #FF8700 !important;
}
/* CHANGE: expander headers (e.g. Live Streamer Controls) kept Streamlit's dark
   summary background in light mode, hiding their dark text. */
[data-testid="stExpander"] details,
[data-testid="stExpander"] summary {
background-color: #ffffff !important;
color: #111111 !important;
}
[data-testid="stExpander"] summary:hover { background-color: #f0f0f0 !important; }
[data-testid="stExpander"] summary svg { fill: #111111 !important; color: #111111 !important; }
/* Radio / segmented / toggle option labels */
[data-testid="stRadio"] label, [data-testid="stRadio"] label p,
[data-testid="stSegmentedControl"] button, [data-testid="stSegmentedControl"] p {
color: #111111 !important;
}
/* ── Dropdown popup list ── */
/* CHANGE: BaseWeb mounts dropdown menus in a portal at the root of <body>
   (outside stAppViewContainer and stSidebar) and styles nested containers
   (Inner, StyledDropdownContainer, stTooltipHoverTarget, StyledEllipsizedDiv)
   with dark-theme white text (#fafafa) and dark surfaces. Force a light
   background (#ffffff) and high-contrast dark text (#111111) across all
   popover/listbox containers, option rows, and nested descendants. */
[data-baseweb="popover"],
[data-baseweb="popover"] > div,
[data-baseweb="popover"] > div > div,
[data-baseweb="popover"] [data-baseweb="menu"],
[data-baseweb="menu"],
[role="listbox"],
ul[data-testid="stSelectboxVirtualDropdown"],
ul[data-testid="stSelectboxVirtualDropdown"] > div,
ul[data-testid="stSelectboxVirtualDropdown"] > div > div {
background-color: #ffffff !important;
color: #111111 !important;
-webkit-text-fill-color: #111111 !important;
border-color: rgba(0,0,0,0.12) !important;
}
[data-baseweb="popover"] *,
[data-baseweb="menu"] *,
[role="listbox"] *,
ul[data-testid="stSelectboxVirtualDropdown"] *,
[role="option"],
[role="option"] * {
color: #111111 !important;
-webkit-text-fill-color: #111111 !important;
}
[data-baseweb="popover"] li,
[data-baseweb="menu"] li,
ul[data-testid="stSelectboxVirtualDropdown"] li,
[role="option"] {
background: #ffffff !important;
background-color: #ffffff !important;
color: #111111 !important;
-webkit-text-fill-color: #111111 !important;
}
[data-baseweb="popover"] li > div,
[data-baseweb="menu"] li > div,
ul[data-testid="stSelectboxVirtualDropdown"] li > div,
[role="option"] > div {
background: transparent !important;
background-color: transparent !important;
}
[data-baseweb="popover"] li:hover,
[data-baseweb="popover"] li:hover > div,
[data-baseweb="popover"] li[aria-selected="true"],
[data-baseweb="popover"] li[aria-selected="true"] > div,
[data-baseweb="menu"] li:hover,
[data-baseweb="menu"] li:hover > div,
ul[data-testid="stSelectboxVirtualDropdown"] li:hover,
ul[data-testid="stSelectboxVirtualDropdown"] li:hover > div,
ul[data-testid="stSelectboxVirtualDropdown"] li[aria-selected="true"],
ul[data-testid="stSelectboxVirtualDropdown"] li[aria-selected="true"] > div,
[role="option"]:hover,
[role="option"]:hover > div,
[role="option"][aria-selected="true"],
[role="option"][aria-selected="true"] > div {
background: #f0f0f0 !important;
background-color: #f0f0f0 !important;
color: #111111 !important;
-webkit-text-fill-color: #111111 !important;
}
/* ── Radio buttons ── */
[data-testid="stSidebar"] [data-testid="stRadio"] label,
[data-testid="stSidebar"] .stRadio span { color: #111111 !important; }
/* ── Checkbox ── */
[data-testid="stSidebar"] [data-testid="stCheckbox"] label { color: #111111 !important; }
[data-testid="metric-container"] *, .stMetric * { color: #111111 !important; }
.metric-card { background: #ffffff !important; border-color: rgba(0,0,0,0.08) !important; }
.metric-value, .metric-label, .metric-sub { color: #111111 !important; }
.driver-banner { background: #ffffff !important; }
.section-title { color: #111111 !important; }
.weather-strip { background: #ffffff !important; }
hr { border-color: rgba(0,0,0,0.1) !important; }
/* ── Top toolbar / header bar ── */
[data-testid="stHeader"],
[data-testid="stToolbar"],
header[data-testid="stHeader"] {
background-color: #f5f5f7 !important;
border-bottom: 1px solid rgba(0,0,0,0.08) !important;
}
[data-testid="stHeader"] * {
color: #111111 !important;
}
[data-testid="stHeader"] button,
[data-testid="stHeader"] svg {
fill: #111111 !important;
color: #111111 !important;
}
[data-testid="stDecoration"] {
background: linear-gradient(90deg, var(--primary-color), transparent) !important;
}
</style>
""", unsafe_allow_html=True)
    dark = st.session_state.get("dark_mode", True)
    tokens, fixes = (_MD_DARK, "") if dark else (_MD_LIGHT, _MD_LIGHT_FIXES)
    st.markdown("<style>\n:root {" + tokens.rstrip() + _MD_RULES + fixes + "</style>", unsafe_allow_html=True)
