"""Design tokens and the QSS built from them.

Hand-rolled on purpose: the obvious Qt "Fluent" widget packs are GPLv3 and
this repo is MIT. Two palettes are defined from day one so a light-mode
toggle never means rewriting the stylesheet - only the token table changes.

Widgets opt into styling through ``objectName`` (``Card``, ``Hero``, ...) and
dynamic properties (``variant``, ``tone``, ``dragActive``). After changing a
dynamic property call :func:`repolish` or Qt will not restyle the widget.
"""

from __future__ import annotations

from string import Template

from PySide6.QtWidgets import QWidget

DARK: dict[str, str] = {
    "bg": "#12141a",
    "surface": "#1a1d26",
    "surface2": "#232733",
    "surface3": "#2b3040",
    "border": "#2e3342",
    "border_hi": "#3d445a",
    "text": "#e6e9f0",
    "muted": "#98a1b6",
    "accent": "#4c8dff",
    "accent_hi": "#6ba0ff",
    "accent_dim": "#1e3a6b",
    # Text painted ON an accent fill. White on #4c8dff is 3.2:1 - fails WCAG AA
    # at body size - so dark mode uses near-black ink (~6.5:1), the Win11 idiom.
    "on_accent": "#0b0d12",
    "ok": "#3ecf8e",
    "warn": "#f5a524",
    # #f04f5b measured 4.24:1 on surface2 - found by the AA test, not the
    # audit. One step lighter passes on every surface it sits on.
    "danger": "#f2606b",
}

LIGHT: dict[str, str] = {
    "bg": "#f3f5f9",
    "surface": "#ffffff",
    "surface2": "#eceff5",
    "surface3": "#e0e5ee",
    "border": "#d5dae4",
    "border_hi": "#b9c1d0",
    "text": "#141821",
    "muted": "#5b6478",
    "accent": "#2f6fe0",
    "accent_hi": "#1f5bc4",
    "accent_dim": "#d6e3fb",
    "on_accent": "#ffffff",   # white on #2f6fe0 is 4.9:1 - passes
    # ok/warn darkened from #15a06a / #a86a00 (3.35:1 / 4.4:1 on white - both
    # under the 4.5:1 AA floor at 10pt body size).
    "ok": "#0e7a52",
    "warn": "#8a5700",
    "danger": "#c62835",   # #cf2f3b was 4.42:1 on surface2 - the test caught it
}
# (the unused `shadow` token is gone - elevation comes from layout, not fakes)

# Non-colour tokens are shared by both palettes. Radii are the Windows
# geometry values (W2-4): OverlayCornerRadius 8 for containers,
# ControlCornerRadius 4 for buttons, inputs, checkboxes and progress chunks.
# learn.microsoft.com/windows/apps/design/signature-experiences/geometry
METRICS: dict[str, str] = {
    "radius": "8px",
    "radius_sm": "4px",
    "font": '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif',
}

# Touch floor from learn.microsoft.com/windows/apps/develop/input/touch-
# interactions: "32 epx tall if the width is at least 120 epx". Controls used
# to land on 32-34px by accident, depending on which padding rule won.
CONTROL_HEIGHT = 32

# Layout constants (px). Imported by widgets so setContentsMargins/setSpacing
# calls stop inventing numbers - six different card paddings coexisted before
# these. 4px grid per the Windows guidance; GUTTER is HORIZONTAL only, page
# vertical margins are VGAP (the 150%-scaling height budget in research/23
# section 2.4 depends on that split).
GUTTER = 20
# 8, not 12: page top/bottom margins are pure chrome and the 150% budget
# counts every one of them. Horizontal breathing room (GUTTER) is unchanged.
VGAP = 8
GAP_BLOCK = 12
GAP_INTRA = 8
# 4px: the tightest step on the grid, for dense panels where the gaps
# themselves became a measurable share of the height budget.
GAP_TIGHT = 4
CARD_MARGINS = (16, 12, 16, 12)

_QSS = Template("""
QWidget {
    background: $bg;
    color: $text;
    font-family: $font;
    font-size: 10pt;
}
QToolTip {
    background: $surface3;
    color: $text;
    border: 1px solid $border_hi;
    padding: 6px 8px;
    border-radius: $radius_sm;
}

/* ---- surfaces -------------------------------------------------------- */
QFrame#Card {
    background: $surface;
    border: 1px solid $border;
    border-radius: $radius;
}
QFrame#Card[tone="accent"] { border-color: $accent; background: $surface2; }
QFrame#Divider { background: $border; max-height: 1px; border: none; }

/* Layout-only containers. The base QWidget rule paints $bg, which shows up
   as a dark band when such a container sits inside a lighter card - these
   opt out. Named rather than matched by descendant selector so it cannot
   accidentally out-specify the button and input rules below. */
QWidget#Plain { background: transparent; }

/* ---- typography ------------------------------------------------------ */
QLabel { background: transparent; }
QLabel#Hero {
    font-size: 21pt;
    font-weight: 600;
    color: $text;
    padding: 2px 0;
}
QLabel#HeroSub  { font-size: 12pt; color: $muted; }
QLabel#Title    { font-size: 13pt; font-weight: 600; }
QLabel#Subtitle { font-size: 10pt; color: $muted; }
/* Chooser cell sub-lines (ranges, caveats). 9pt is the caption step and the
   12px legibility floor - regular weight, never lighter. */
QLabel#CellSub  { font-size: 9pt; color: $muted; }
/* The chooser's "What runs" value: the tools are secondary to the size, the
   saving and the time, so they get the caption step and the muted colour.
   $muted is AA on every surface; 9pt is the floor, never smaller. The smaller
   step also lets "tar → Precomp → zpaqfranz" fit a 1,000 px window. */
QLabel#CellQuiet { font-size: 9pt; color: $muted; }
/* Section headings inside a panel (Advanced). */
QLabel#SectionHead { color: $muted; font-weight: 600; }
QGroupBox#Section { background: transparent; border: none; margin: 0; padding: 0; }
QLabel#Muted    { color: $muted; }
QLabel#Mono {
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 9pt;
    color: $muted;
}
QLabel[tone="ok"]     { color: $ok; }
QLabel[tone="warn"]   { color: $warn; }
QLabel[tone="danger"] { color: $danger; }
/* ID selectors (specificity 101) beat attribute selectors (11), so the toned
   variants of named labels need their own ID+attribute rules (111) or a
   FAILURE hero renders in celebratory green and every toned Subtitle note
   silently falls back to muted grey. Pinned by test_gui_theme.py. */
QLabel#Hero[tone="ok"],     QLabel#Subtitle[tone="ok"]     { color: $ok; }
QLabel#Hero[tone="warn"],   QLabel#Subtitle[tone="warn"]   { color: $warn; }
QLabel#CellSub[tone="warn"] { color: $warn; }
QLabel#Hero[tone="danger"], QLabel#Subtitle[tone="danger"] { color: $danger; }
/* A one-sentence result said inside a card (the Restore tab's folder comparison). */
QLabel#Verdict { font-size: 11pt; font-weight: 600; }
QLabel#Verdict[tone="ok"]     { color: $ok; }
QLabel#Verdict[tone="warn"]   { color: $warn; }
QLabel#Verdict[tone="danger"] { color: $danger; }

/* ---- drop zone ------------------------------------------------------- */
QFrame#DropZone {
    background: $surface;
    border: 2px dashed $border_hi;
    border-radius: $radius;
}
QFrame#DropZone[dragActive="true"] {
    border-color: $accent;
    background: $accent_dim;
}

/* ---- buttons --------------------------------------------------------- */
QPushButton {
    background: $surface2;
    border: 1px solid $border;
    border-radius: $radius_sm;
    padding: 5px 14px;
    min-height: 20px;   /* + 2x5 padding + 2x1 border = the 32px control box */
    color: $text;
}
QPushButton:hover:enabled  { background: $surface3; border-color: $border_hi; }
QPushButton:pressed        { background: $surface; }
QPushButton:disabled       { color: $muted; background: $surface; }
QPushButton[variant="primary"] {
    background: $accent;
    border-color: $accent;
    color: $on_accent;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover:enabled { background: $accent_hi; }
QPushButton[variant="primary"]:disabled {
    background: $surface2; border-color: $border; color: $muted;
}
/* Danger is a RESTING state, not a hover surprise - colour-only-on-hover
   would skirt the no-colour-only rule for keyboard and touch users. */
QPushButton[variant="danger"] { border-color: $danger; color: $danger; }
QPushButton[variant="danger"]:hover:enabled { background: $danger; color: $on_accent; }
/* The queue's cancel glyph: kill the 7px 14px padding that clipped the x
   into an empty pill inside its 28px fixed box. */
QPushButton#CancelJob { padding: 2px; font-weight: 600; }

/* Collapsible section headings (W2-3). A button that reads as a heading:
   no chrome at rest, but it focuses and hovers like the control it is. */
QPushButton#SectionToggle {
    background: transparent;
    border: 1px solid transparent;
    border-radius: $radius_sm;
    padding: 2px 6px;
    color: $text;
    font-weight: 600;
    text-align: left;
}
QPushButton#SectionToggle:hover:enabled { background: $surface2; }
QPushButton#SectionToggle:focus { border: 2px solid $accent_hi; padding: 1px 5px; }

QToolButton {
    background: transparent;
    /* Permanent transparent border: focus recolors it without reflowing. */
    border: 1px solid transparent;
    border-radius: $radius_sm;
    padding: 4px 6px;
    color: $muted;
}
QToolButton:hover  { background: $surface2; color: $text; }
QToolButton:focus  { border: 1px solid $accent; }

/* ---- menus (context menus + the corner action button) ----------------- */
QMenu {
    background: $surface2;
    color: $text;
    border: 1px solid $border_hi;
    border-radius: $radius_sm;
    padding: 4px;
}
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 4px; background: transparent; }
QMenu::item:selected { background: $accent_dim; }
QMenu::item:disabled { color: $muted; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }

/* ---- the profile chooser's rows --------------------------------------- */
/* Selection is carried by the radio glyph in the row's own text; the border
   is the second signal. Recommended rows keep their accent tone.

   W2-4: the border is 2px in EVERY state and only its colour changes. It used
   to be 1px at rest and 2px when selected, so picking a profile shifted every
   cell in that row by one pixel and nudged the three rows below it - a jiggle
   you feel more than see. */
QFrame#ProfileRow {
    background: $surface;
    border: 2px solid $border;
    border-radius: $radius;
}
QFrame#ProfileRow[tone="accent"]    { border-color: $accent; background: $surface2; }
QFrame#ProfileRow[selected="true"]  { border-color: $accent_hi; }

/* ---- inputs ---------------------------------------------------------- */
QLineEdit, QSpinBox, QComboBox {
    background: $surface2;
    border: 1px solid $border;
    border-radius: $radius_sm;
    padding: 6px 8px;
    selection-background-color: $accent;
    selection-color: #ffffff;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: $accent; }
QLineEdit:disabled, QSpinBox:disabled { color: $muted; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background: $surface2;
    border: 1px solid $border_hi;
    selection-background-color: $accent;
}

QCheckBox { spacing: 8px; background: transparent; }
QCheckBox:disabled { color: $muted; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border: 1px solid $border_hi;
    border-radius: 4px;
    background: $surface2;
}
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }
QCheckBox::indicator:disabled { background: $surface; border-color: $border; }
/* the tick boxes inside a list (Restore > What's inside): without this they fall back to the platform's drawing, a dark
   square on a dark row */
QTreeView::indicator {
    width: 16px; height: 16px;
    border: 1px solid $border_hi;
    border-radius: 4px;
    background: $surface2;
}
QTreeView::indicator:checked { background: $accent; border-color: $accent; }
QTreeView::indicator:disabled { background: $surface; border-color: $border; }

/* ---- progress -------------------------------------------------------- */
QProgressBar {
    background: $surface3;
    border: none;
    border-radius: 5px;
    height: 10px;
    text-align: center;
    color: $text;
}
QProgressBar::chunk { background: $accent; border-radius: 5px; }
QProgressBar[tone="ok"]::chunk     { background: $ok; }
QProgressBar[tone="danger"]::chunk { background: $danger; }

/* ---- queue ----------------------------------------------------------- */
QTreeWidget {
    background: $surface;
    border: 1px solid $border;
    border-radius: $radius;
    outline: none;
    alternate-background-color: $surface2;
}
QTreeWidget::item { padding: 6px 4px; border: none; }
QTreeWidget::item:selected { background: $accent_dim; color: $text; }
QHeaderView::section {
    background: $surface2;
    color: $muted;
    border: none;
    border-bottom: 1px solid $border;
    padding: 7px 6px;
    font-weight: 600;
}

QPlainTextEdit {
    background: $bg;
    border: 1px solid $border;
    border-radius: $radius_sm;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 9pt;
    color: $muted;
}

/* ---- the fixed action bar (W1-2) -------------------------------------- */
QFrame#ActionBar {
    background: $surface;
    border: none;
    border-top: 1px solid $border;
}

/* ---- the inline banner (W2-9) — the widget that replaced the modals ----
   A left accent stripe rather than a flooded background: the strip sits
   above the whole window and a saturated 48px band reads as an error even
   when it is only saying "note". Tone tints the stripe and the glyph; the
   sentence always says it too. */
QFrame#Banner {
    background: $surface2;
    border: none;
    border-left: 4px solid $accent;
    border-bottom: 1px solid $border;
}
QFrame#Banner[tone="warn"]   { border-left-color: $warn; }
QFrame#Banner[tone="danger"] { border-left-color: $danger; }
QFrame#Banner[tone="ok"]     { border-left-color: $ok; }
QLabel#BannerGlyph { font-size: 13pt; color: $accent; }
QFrame#Banner[tone="warn"]   QLabel#BannerGlyph { color: $warn; }
QFrame#Banner[tone="danger"] QLabel#BannerGlyph { color: $danger; }
QFrame#Banner[tone="ok"]     QLabel#BannerGlyph { color: $ok; }

/* ---- the persistent status strip (W2-1) -------------------------------
   The job line is a flat button, not a label: it navigates to Activity, so
   it must be focusable and announce itself as the control it is. */
QPushButton#StatusJob {
    background: transparent;
    border: 1px solid transparent;
    border-radius: $radius_sm;
    padding: 2px 8px;
    color: $text;
    font-weight: 600;
    text-align: left;
}
QPushButton#StatusJob:hover:enabled { background: $surface2; }
QPushButton#StatusJob:focus { border: 2px solid $accent_hi; padding: 1px 7px; }

/* ---- tabs ------------------------------------------------------------ */
QTabWidget::pane { border: none; top: -1px; }
QTabBar::tab {
    background: transparent;
    color: $muted;
    padding: 9px 18px;
    border: none;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:hover     { color: $text; }
QTabBar::tab:selected  { color: $text; border-bottom: 2px solid $accent; }

/* ---- scrollbars ------------------------------------------------------ */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical   { background: transparent; width: 10px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: $border_hi; border-radius: 5px; min-height: 28px; min-width: 28px;
}
QScrollBar::handle:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ---- focus ring: keyboard users must always see where they are -------
   2px accent_hi with padding compensated 1px, so focusing never reflows -
   and because the PRIMARY button's resting border is already $accent, a
   1px $accent ring on it was literally invisible. Tabs thicken their
   underline instead of growing a box. */
QPushButton:focus {
    border: 2px solid $accent_hi;
    padding: 6px 13px;
}
QPushButton#CancelJob:focus { padding: 1px; }
QCheckBox:focus, QTreeWidget:focus { border: 1px solid $accent; }
QTabBar::tab:focus { border-bottom: 3px solid $accent_hi; }
""")


def qss(theme: str = "dark") -> str:
    """Full stylesheet for ``"dark"`` (default) or ``"light"``."""
    tokens = dict(DARK if theme == "dark" else LIGHT)
    tokens.update(METRICS)
    return _QSS.substitute(tokens)


def tokens(theme: str = "dark") -> dict[str, str]:
    """Raw token table - for widgets that paint themselves (the type bars)."""
    merged = dict(DARK if theme == "dark" else LIGHT)
    merged.update(METRICS)
    return merged


def repolish(widget: QWidget) -> None:
    """Re-evaluate the stylesheet after a dynamic property changed.

    Qt caches the resolved style per widget; setting ``dragActive`` or
    ``variant`` at runtime has no visible effect until the style is asked
    to unpolish/polish the widget again.
    """
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
