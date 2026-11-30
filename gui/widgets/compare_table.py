"""The profile chooser: presets and their measured estimates, ONE widget (W1-13).

The window used to render the same four-way decision twice — a row of preset
cards with blurbs stacked directly above a table whose rows repeated the same
presets with better, measured data. That cost 400-500px of the ~430px that a
150%-scaled 1366x768 laptop has for the whole page, and produced three
competing "Suggested" assertions. The merge keeps both halves' contracts:

- selection (was PresetSelector): ``current_profile()``, ``select()``,
  ``set_tool_availability()``, ``set_recommendation()``, ``profileChanged``,
  and a ``cards`` mapping for the window's tab order;
- estimates (was CompareTable): ``set_rows()``, ``rows()``, ``profileChosen``,
  exactly one accent row, and the one-sentence accessible name per row that
  carries the reason AND the caveat — pinned by tests/test_gui_compare.py.

Before any files are dropped the chooser shows the four profiles with their
honest one-line blurbs and missing-tool notes ("estimates appear after you add
files") — it never blanks, because it is now the only place a profile can be
picked. Numbers arrive pre-formatted from ``gui.suggest.profile_comparison``;
no estimation, rounding or prose decisions live in this file. Selection is
carried by text (a filled/empty radio glyph), never by colour alone.

Under the rows sits one line of prose, ``reason_line``: why the suggested row
is suggested (it used to be that row's tooltip and nothing else), led by "Using
Fast, which you picked last time ..." while the window has pre-selected a past
choice. The sentence comes from ``gui.suggest.suggestion_line``.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from excmp.planner import Profile
from excmp.tools import ToolInfo

from ..icons import preset_icon
from ..suggest import ComparisonRow, comparison_caption, suggestion_line
from ..theme import CARD_MARGINS, GAP_INTRA, GAP_TIGHT, repolish, tokens

# (header, stretch). Shared by the header strip and every row, which is what
# keeps the columns lined up without a grid.
#
# The weights were 3/3/3/2/3/2. They are the same proportions on a finer
# scale, with one change: Peak RAM is 12 where the old scale would say 9.3.
# The name column now has a floor (CompareTable._fit_name_column), and at
# narrow widths the other five pay for it. The first attempt at that fix (a
# heavier name column) cut "90.3 MB – 111.0 MB" to "90.3 MB – 111.0 …" in a
# 1,001 px window, so the RAM column gets a little more. Rendered at 1,001
# and 1,300 px with these weights: every number on the fixture is whole.
_COLUMNS: tuple[tuple[str, int], ...] = (
    ("Profile", 14),
    ("What runs", 14),
    ("Estimated size", 14),
    ("Saved", 10),     # 1 of the old 16 clipped "51% or better" - the honesty wording
    ("Estimated time", 14),
    # Nobody else shows this before the job starts except 7-Zip's own Add
    # dialog, and on a 16 GB two-core target it is the number that decides
    # whether a profile is usable at all (doc 19 section 3).
    ("Peak RAM", 12),
)

# U+25CF / U+25CB - in every Windows UI font, so never tofu.
_RADIO_ON, _RADIO_OFF = "●", "○"


def _glyph_color(recommended: bool, theme: str) -> str:
    """Which theme token tints a row's icon.

    The recommended row's glyph goes green with its name; everything else is
    muted. Colour is never the only signal here - the word "(suggested)" is
    already in the label and in the spoken sentence.
    """
    palette = tokens(theme)
    # $text, not $muted, for the rest: a muted glyph on $surface is very nearly
    # invisible in dark mode - the first render had three ghosts beside one
    # green flame, which is worse than the emoji it replaced.
    return palette["ok"] if recommended else palette["text"]


class _ElidingLabel(QLabel):
    """A label that ends in "…" instead of being sliced mid-word.

    Cells cannot word-wrap (a wrapping QLabel reports a minimum height that
    assumes wrapping at minimum width, and QScrollArea sizes the page by
    MINIMUM hint - four rows of wrapped labels manufactured a scrollbar the
    real layout never needed). The old answer was to let long text clip at the
    column edge, which rendered "zpaqfranz missing — runs as E:" - a truncated
    honesty note that looked like a bug rather than a truncation. Eliding
    makes the cut visible, and the full sentence is still in the row's spoken
    name and its tooltip.
    """

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full = text
        self.setToolTip(text)

    def setText(self, text: str) -> None:   # noqa: N802 - Qt naming
        self._full = text
        self.setToolTip(text)
        super().setText(text)

    def paintEvent(self, event) -> None:    # noqa: N802 - Qt naming
        metrics = self.fontMetrics()
        elided = metrics.elidedText(self._full, Qt.TextElideMode.ElideRight,
                                    self.width())
        if elided != super().text():
            super().setText(elided)
        super().paintEvent(event)


class _WrappingNote(QLabel):
    """A cell's second line that wraps instead of being cut.

    For the missing-tool note ("zpaqfranz missing — runs as Extreme"): it says
    what a profile will really do on this machine, and below a 1,300 px window
    its column was too narrow for it, so it was cut to "zpaqfranz missing — …".

    A plain word-wrapped QLabel cannot be used in a cell (see _ElidingLabel):
    its *minimum* height is the height it would need at its narrowest, and the
    scrolling page is sized by minimums. This one asks for a single line as
    its hint and its minimum, and gives the layout its real height for the
    width it is handed, so a row grows by a line only where the note really
    wraps, and only while it does.
    """

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full = text           # same attribute the eliding labels expose
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setToolTip(text)

    def _one_line(self) -> int:
        return self.fontMetrics().lineSpacing()

    def sizeHint(self) -> QSize:            # noqa: N802 - Qt naming
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + 2,
                     self._one_line())

    def minimumSizeHint(self) -> QSize:     # noqa: N802 - Qt naming
        return QSize(0, self._one_line())

    def hasHeightForWidth(self) -> bool:    # noqa: N802 - Qt naming
        return True

    def heightForWidth(self, width: int) -> int:    # noqa: N802 - Qt naming
        flags = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft)
        box = self.fontMetrics().boundingRect(0, 0, max(1, width), 10_000,
                                              flags, self._full)
        return max(self._one_line(), box.height())


def _cell(text: str, sub: str = "", parent: QWidget | None = None,
          bold: bool = False, tone: str = "", quiet: bool = False,
          sub_tone: str = "", wrap_sub: bool = False) -> QWidget:
    """A two-line cell: the value, and underneath it the range or the caveat.

    ``quiet`` paints the value in the muted secondary style (the "What runs"
    column: worth having, not worth the same ink as the size and the time).
    ``sub_tone`` tones the second line on its own, so a warning can sit under
    a quiet value, and ``wrap_sub`` lets that line wrap instead of being cut
    (the missing-tool note). The two labels are left on the holder as
    ``main_label`` and ``sub_label`` (None without a second line).
    """
    holder = QWidget(parent)
    holder.setObjectName("Plain")
    holder.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    box = QVBoxLayout(holder)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(1)

    main = _ElidingLabel(text, holder)
    if quiet:
        main.setObjectName("CellQuiet")
    if bold:
        main.setStyleSheet("font-weight: 600;")
    if tone:
        main.setProperty("tone", tone)
        repolish(main)
    box.addWidget(main)
    holder.main_label = main
    holder.sub_label = None

    if sub:
        note = (_WrappingNote if wrap_sub else _ElidingLabel)(sub, holder)
        note.setObjectName("CellSub")
        if sub_tone:
            note.setProperty("tone", sub_tone)
            repolish(note)
        box.addWidget(note)
        holder.sub_label = note
    holder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
    return holder


class ProfileRow(QFrame):
    """One profile: radio selection plus its estimate (or its blurb, before
    analysis). Clickable and keyboard-reachable — seeing that a cheaper
    profile wins is only useful if picking it is one press away."""

    clicked = Signal(object)   # Profile

    def __init__(self, row: ComparisonRow, parent: QWidget | None = None,
                 theme: str = "dark") -> None:
        super().__init__(parent)
        self.profile = row.profile
        self._recommended = row.recommended
        self._title_text = row.title
        self._selected = False
        self._note_label: QLabel | None = None
        # A row is taller than the 32px floor for exactly one honest reason:
        # its cells carry a second line — because the estimate is a range, or
        # (I6) because a measured saving needs the word "measured" under it so
        # nobody has to guess which of the two kinds of number they are reading.
        self._has_range = bool(row.size_range or row.time_range
                               or row.measured_note or row.measured_size_text)
        # Its own objectName, not #Card: the row needs a 2px border in every
        # state so selection recolours instead of reflowing (W2-4).
        self.setObjectName("ProfileRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if row.recommended:
            self.setProperty("tone", "accent")
            repolish(self)

        stack = QVBoxLayout(self)
        # 6px vertical, not 8: with the 2px border and a ~19px content line
        # that lands the plain rows on 31px, against the 32px control floor.
        stack.setContentsMargins(12, 6, 12, 6)
        stack.setSpacing(2)

        values = QWidget(self)
        values.setObjectName("Plain")
        values.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        line = QHBoxLayout(values)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(14)

        name = self.tr("%s (suggested)") % row.title if row.recommended else row.title
        # Kept apart from the label's text: an eliding label's text() is
        # whatever fitted at the last paint, and set_selected() rebuilds from
        # this. Eliding is the safety net below the widths the column was
        # sized for - "Extreme (sugg…" reads as a cut, "(suggeste" as a bug.
        self._name_base = name
        self._name = _ElidingLabel(f"{_RADIO_OFF}  {name}", values)
        self._name.setStyleSheet("font-weight: 600;")
        if row.recommended:
            self._name.setProperty("tone", "ok")
            repolish(self._name)
        name_holder = QWidget(values)
        name_holder.setObjectName("Plain")
        nbox = QHBoxLayout(name_holder)
        nbox.setContentsMargins(0, 0, 0, 0)
        nbox.setSpacing(6)
        # W2-5: a tinted Fluent SVG where an emoji used to be. It sits BESIDE
        # the name, never instead of it - the icon is decoration, the word is
        # the label, which is also why it carries no accessible name of its own.
        self.glyph = QLabel(name_holder)
        self.glyph.setObjectName("Plain")
        self.glyph.setFixedSize(18, 18)
        self.glyph.setAccessibleName("")
        nbox.addWidget(self.glyph)
        nbox.addWidget(self._name)
        name_holder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self._name_holder = name_holder
        self.retint(theme)

        if row.size_text:
            # I6: once a profile has actually been run, its measured saving
            # REPLACES the estimated one in this column rather than sitting
            # beside it. Showing both invites the reader to average two
            # numbers that answer different questions, and the estimate is
            # still on the row anyway, in "Estimated size".
            saved_main = row.measured_saved_text or row.saved_text
            # The size column only goes measured when the whole input was
            # run. Otherwise it keeps the estimate, and the two cells are
            # answering about different byte counts — which is why the word
            # "measured" is printed under each cell that earned it rather
            # than once per row.
            size_main = row.measured_size_text or row.size_text
            size_sub = row.measured_note if row.measured_size_text else row.size_range
            # The tools in order are secondary to the three numbers, so they
            # are painted muted. The missing-tool note under them is what has
            # to be seen, so IT is the orange line - it used to be the other
            # way round, an orange chain over a grey note.
            chain_cell = _cell(row.chain, row.caveat, values, quiet=True,
                               sub_tone="warn", wrap_sub=True)
            cells = (
                name_holder,
                chain_cell,
                _cell(size_main, size_sub, values,
                      bold=bool(row.measured_size_text)),
                _cell(saved_main, row.measured_note, values,
                      bold=bool(row.measured_note)),
                _cell(row.time_text, row.time_range, values,
                      tone="warn" if row.note else ""),
                _cell(row.ram_text or "—", row.ram_range, values),
            )
            for cell, (_header, stretch) in zip(cells, _COLUMNS):
                if cell in (name_holder, chain_cell):
                    line.addWidget(cell, stretch)
                else:
                    # Centred at their own height: when the missing-tool note
                    # wraps, the row is a line taller than these cells, and a
                    # cell stretched to the row pulls its value and its range
                    # apart. (Not the chain cell: it is the one that grows.)
                    line.addWidget(cell, stretch, Qt.AlignmentFlag.AlignVCenter)
        else:
            # Placeholder mode (before analysis): no numbers exist, so the
            # blurb spans their columns on ONE line - four wrapped blurbs used
            # to cost the empty state 190px it does not have at 125% scaling.
            line.addWidget(name_holder, _COLUMNS[0][1])
            # Not quiet here: before analysis the blurb is the only thing the
            # row says. Only the missing-tool note under it is toned.
            chain_cell = _cell(row.chain, row.caveat, values, sub_tone="warn",
                               wrap_sub=True)
            line.addWidget(chain_cell, sum(stretch for _h, stretch in _COLUMNS[1:]))
        #: The "What runs" text (the blurb, before analysis) and the
        #: missing-tool note under it, or None when no tool is missing.
        self.chain_label: _ElidingLabel = chain_cell.main_label
        self.caveat_label: _WrappingNote | None = chain_cell.sub_label
        stack.addWidget(values)

        # The warning goes on its own full-width line, never inside a column -
        # wrapping prose into a 110px cell once made a row 600px tall. A row can
        # be both recommended AND conditionally warned; both must show.
        if row.note:
            prose = QLabel(row.note, self)
            prose.setObjectName("Subtitle")
            prose.setWordWrap(True)
            prose.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            prose.setProperty("tone", "warn")
            repolish(prose)
            stack.addWidget(prose)
            self._note_label = prose

        # One accessible sentence per row - a screen reader should not have to
        # stitch five cells together to learn what the row says.
        if row.size_text:
            spoken = self.tr("%s: %s, %s, saves %s, takes %s") % (
                row.title, row.chain, row.size_text, row.saved_text, row.time_text)
            if row.ram_range:
                spoken += self.tr(", needs %s of memory") % row.ram_range
            elif row.ram_text:
                spoken += self.tr(", needs about %s of memory") % row.ram_text
            # A number a sighted reader can see and a screen-reader user
            # cannot is the exact defect the caveat line already recorded
            # here once. The measured saving says it in words, and says that
            # it is measured, because that is the whole of its meaning.
            if row.measured_saved_text:
                spoken += self.tr(", measured at %s saved on the sample") % (
                    row.measured_saved_text)
            if row.measured_size_text:
                spoken += self.tr(", measured archive %s") % row.measured_size_text
        else:
            spoken = f"{row.title}: {row.chain}"
        # The caveat is the missing-tool sentence ("zpaqfranz missing - runs as
        # Extreme"). It used to be spoken ONLY in placeholder mode, so the
        # moment estimates arrived a screen-reader user stopped being told that
        # a profile silently degrades - and that is the one thing the caveat
        # exists to say. Found by the elision test, not by an audit.
        if row.caveat:
            spoken += " " + row.caveat
        if row.note:
            spoken += " " + row.note
        if row.recommended and row.reason:
            spoken += " " + self.tr("Suggested: %s") % row.reason
        self._spoken = spoken
        self.setAccessibleName(spoken)
        self.setAccessibleDescription(spoken)
        # The reason is on screen too now (the line under the rows); the
        # tooltip stays for people who hover. The missing-tool note is added
        # because its cell can cut it short at narrow widths, and a row that
        # also had a reason then had no way to show the rest of it.
        tip = row.reason or row.note
        if row.caveat and row.caveat != tip:
            tip = f"{tip}\n{row.caveat}" if tip else row.caveat
        self.setToolTip(tip)

    def retint(self, theme: str) -> None:
        """Re-colour the glyph for a palette. An emoji could never do this -
        it is a colour bitmap and stayed orange in both themes."""
        color = _glyph_color(self._recommended, theme)
        self.glyph.setPixmap(
            preset_icon(self.profile.value, color, 18).pixmap(18, 18))

    def name_width(self) -> int:
        """What the icon and the full name need, in pixels. The font comes
        from the stylesheet, so it is only right once the label is polished."""
        self._name.ensurePolished()
        metrics = self._name.fontMetrics()
        # Either radio glyph: the two are not the same width in every font,
        # and selecting a row must not be what clips its name.
        text = max(metrics.horizontalAdvance(f"{glyph}  {self._name_base}")
                   for glyph in (_RADIO_ON, _RADIO_OFF))
        return self.glyph.width() + self._name_holder.layout().spacing() + text + 2

    def set_name_column(self, width: int) -> None:
        """Floor for the first column. Every row and the header get the same
        one, which is what keeps the columns lined up."""
        self._name_holder.setMinimumWidth(width)

    def shows_range(self) -> bool:
        """True when the estimate is a span rather than a single number - the
        rows that legitimately need a second text line."""
        return self._has_range

    def has_note(self) -> bool:
        """True when this row carries a full-width warning line - the rows
        that are legitimately taller than the 32px floor."""
        return self._note_label is not None

    # -- selection -----------------------------------------------------------
    def set_selected(self, selected: bool) -> None:
        """Radio state, carried by the glyph and the spoken text - the border
        colour is the second signal, never the only one."""
        self._selected = selected
        glyph = _RADIO_ON if selected else _RADIO_OFF
        self._name.setText(f"{glyph}  {self._name_base}")
        self.setProperty("selected", "true" if selected else "false")
        repolish(self)
        prefix = self.tr("Selected. ") if selected else ""
        self.setAccessibleName(prefix + self._spoken)

    def is_selected(self) -> bool:
        return self._selected

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit(self.profile)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self.profile)
            return
        super().keyPressEvent(event)


class CompareTable(QFrame):
    """The chooser panel. Always visible; the estimate columns fill in once
    analysis has run and revert to blurbs when the input is cleared."""

    profileChosen = Signal(object)    # Profile - any click on a row
    profileChanged = Signal(object)   # Profile - selection actually moved
    rowsRebuilt = Signal()            # rows are NEW widgets - re-apply tab order

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setAccessibleName(self.tr("Choose a profile — estimated size and "
                                       "time for each"))
        self._current = Profile.NORMAL
        self._tools: dict[str, ToolInfo | None] = {}
        self._estimated = False
        self._theme = "dark"
        self._row_data: list[ComparisonRow] = []
        # J5: the sentence saying a past choice was pre-selected, and the
        # profile it is about. Shown only while that profile is the selection.
        self._note_profile: Profile | None = None
        self._note_text = ""

        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(*CARD_MARGINS)
        # 4, not GAP_INTRA: this column holds seven children in a panel that
        # has to fit a 321px viewport, so the gaps alone were 48px of it. The
        # rows carry their own 2px borders, which reads as separation already.
        self._column.setSpacing(GAP_TIGHT)

        # No "Pick a profile" title, and no row of its own for the disclosure:
        # the column header immediately below reads "Profile | What runs |
        # Estimated size | Saved | Estimated time", which says everything a
        # heading would, and the (i) toggle rides on that same strip. Two rows
        # that each restated the table cost 56px this page cannot spare.
        #
        # W1-13 specified the disclosure as "click-to-toggle, not a tooltip -
        # keyboard users and screenshots lose tooltips". It shipped as a
        # permanently visible 68px paragraph instead; this is the missing half.
        #
        # B23: the toggle takes the first header cell (the rows' first column is
        # self-evidently the profiles), because beside the header it made the
        # header narrower than every row by its own width, and each label sat
        # left of its values, more so toward the right. Its text is short enough
        # for a column; the sentence is its tooltip and accessible name.
        self.info_toggle = QPushButton(self.tr("ⓘ  How measured"), self)
        self.info_toggle.setObjectName("SectionToggle")
        self.info_toggle.setCheckable(True)
        self.info_toggle.setToolTip(self.tr("How these are measured"))
        self.info_toggle.setAccessibleName(self.tr("How these are measured"))
        self.info_toggle.toggled.connect(self._set_info_open)

        self._caption = QLabel("", self)
        self._caption.setObjectName("Subtitle")
        self._caption.setWordWrap(True)
        self._column.addWidget(self._caption)

        self._head = QWidget(self)
        self._head.setObjectName("Plain")
        head_line = QHBoxLayout(self._head)
        head_line.setContentsMargins(12, 0, 12, 0)
        head_line.setSpacing(14)
        self._head_labels: list[QLabel] = []     # the columns after the first
        for position, (header, stretch) in enumerate(_COLUMNS):
            if position == 0:
                # The disclosure rides in the first cell; the header spans the
                # rows' whole width, with the same column stretches, so the
                # labels stay over their values.
                self.info_toggle.setParent(self._head)
                self.info_toggle.setMinimumWidth(1)     # clip, never widen the column
                self.info_toggle.setSizePolicy(QSizePolicy.Policy.Ignored,
                                               QSizePolicy.Policy.Minimum)
                head_line.addWidget(self.info_toggle, stretch)
                continue
            label = QLabel(self.tr(header), self._head)
            label.setObjectName("Muted")
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
            head_line.addWidget(label, stretch)
            self._head_labels.append(label)
        self._column.addWidget(self._head)

        self._rows: list[ProfileRow] = []
        # Why the suggested row is suggested, in words, on screen. It was the
        # row's tooltip and nothing else: a hover-only answer to the first
        # question the green row raises. Under the rows rather than inside the
        # suggested one, so it also has room for "Using Fast, which you picked
        # last time" (which is about the SELECTED row) and so no row grows
        # past its measured height. Hidden while it has nothing to say.
        self.reason_line = QLabel("", self)
        self.reason_line.setObjectName("Subtitle")
        self.reason_line.setWordWrap(True)
        self.reason_line.setTextFormat(Qt.TextFormat.PlainText)
        self.reason_line.setVisible(False)
        self._column.addWidget(self.reason_line)

        self._footnote = QLabel(
            self.tr("Measured from samples of your files, not from a lookup table. "
                    "The ranges are the honest answer — the exact ratio is only "
                    "known once the data has been through the codec."), self)
        self._footnote.setObjectName("Subtitle")
        self._footnote.setWordWrap(True)
        self._footnote.setVisible(False)
        self._column.addWidget(self._footnote)

        self.select(Profile.NORMAL)
        self._show_placeholders()

    def _set_info_open(self, open_: bool) -> None:
        self.info_toggle.setText(self.tr("ⓘ  How measured") if not open_
                                 else self.tr("ⓘ  Hide"))
        self.info_toggle.setToolTip(self.tr("How these are measured") if not open_
                                    else self.tr("Hide how these are measured"))
        self._footnote.setVisible(open_ and self._estimated)

    # -- selection API (was PresetSelector) -----------------------------------
    def current_profile(self) -> Profile:
        return self._current

    def select(self, profile: Profile, emit: bool = False) -> None:
        changed = profile is not self._current
        self._current = profile
        for row in self._rows:
            row.set_selected(row.profile is profile)
        self._refresh_reason()
        if emit and changed:
            self.profileChanged.emit(profile)

    def set_tool_availability(self, tools: dict[str, ToolInfo | None]) -> None:
        """Say up front what a preset will really do on this machine."""
        self._tools = dict(tools)
        if not self._estimated:
            self._show_placeholders()

    def set_recommendation(self, profile: Profile, reason: str) -> None:
        # The recommendation badge itself rides in on set_rows(); this hop
        # exists so the analysis handler can move the selection onto it —
        # emitting, because the plan shown was made against the OLD selection.
        self.select(profile, emit=True)

    def set_selection_note(self, profile: Profile | None, text: str = "") -> None:
        """Say why ``profile`` is selected when it is not the suggestion.

        The window calls this when it pre-selects what was picked last time
        (J5). The sentence leads the reason line while ``profile`` stays
        selected, and is dropped for good the moment a row is clicked: after
        that the selection is the owner's, not the app's. ``None`` clears it.
        """
        self._note_profile = profile if text else None
        self._note_text = text if profile is not None else ""
        self._refresh_reason()

    def _refresh_reason(self) -> None:
        """Repaint the line under the rows from what is true right now."""
        text = ""
        if self._estimated:
            noted = self._note_text if self._note_profile is self._current else ""
            text = suggestion_line(self._row_data, remembered=noted)
        self.reason_line.setText(text)
        # Set explicitly, so the accessible text is this sentence and never a
        # leftover; and the chooser describes itself with it. (The suggested
        # row's own spoken sentence still ends with its reason, as before.)
        self.reason_line.setAccessibleName(text)
        self.setAccessibleDescription(text)
        self.reason_line.setVisible(bool(text))

    @property
    def cards(self) -> dict[Profile, ProfileRow]:
        """Compat for the window's explicit tab order."""
        return {row.profile: row for row in self._rows}

    # -- population -----------------------------------------------------------
    def set_rows(self, rows: list[ComparisonRow],
                 measured_caption: str = "") -> None:
        if not rows:
            self._estimated = False
            self._show_placeholders()
            return
        self._estimated = True
        # The caption earns its 34px only when it is pointing at a flagged row.
        # Its generic form ("ranges, not promises") says exactly what the (i)
        # disclosure says at greater length, so showing both is 34px spent
        # repeating yourself on the page with the tightest height budget.
        #
        # I6 buys the same 34px on a different argument: once numbers on this
        # panel are measured rather than estimated, what they were measured
        # ON is not a footnote, it is the scope of the claim. That sentence
        # wins the slot outright — the flagged-row pointer is already repeated
        # verbatim on the row it points at, and this is stated nowhere else.
        flagged = any(row.note for row in rows)
        if measured_caption:
            caption = measured_caption
        elif flagged:
            caption = comparison_caption(rows)
        else:
            caption = ""
        self._caption.setText(caption)
        self._caption.setVisible(bool(caption))
        self._row_data = list(rows)
        self._rebuild(rows)

    def rows(self) -> list[ProfileRow]:
        """The estimate rows — empty while the chooser shows placeholders, so
        tests can tell the two states apart."""
        return list(self._rows) if self._estimated else []

    def clear(self) -> None:
        """Back to the pre-analysis blurbs. The chooser never disappears — it
        is the only place a profile can be picked."""
        self._estimated = False
        self._show_placeholders()

    def _show_placeholders(self) -> None:
        from .preset_cards import PRESETS   # deferred: avoids an import cycle

        self._caption.setVisible(True)
        self._caption.setText(
            self.tr("Estimates for your files appear here after you add them."))
        placeholder_rows = []
        for profile, glyph, title, blurb, needed in PRESETS:
            missing = [n for n in needed if self._tools.get(n) is None]
            caveat = (self.tr("missing: %s") % ", ".join(missing)) if missing else ""
            placeholder_rows.append(ComparisonRow(
                profile=profile, title=title, chain=blurb,
                size_text="", size_range="", saved_text="",
                time_text="", time_range="", caveat=caveat,
            ))
        # Nothing is suggested before there are files, and a remembered
        # choice belongs to the files it was offered for.
        self._row_data = []
        self._note_profile, self._note_text = None, ""
        self._rebuild(placeholder_rows)

    def _set_headers(self, measured: bool) -> None:
        """I6: a column that is showing a measured archive size must not be
        titled "Estimated size".

        Only the size column changes, and only when a measured size is
        actually in it. "Saved" was already neutral, and "Estimated time"
        stays honest because time is never measured here - a sample's
        stopwatch says nothing about the whole job's duration.
        """
        for label, (header, _stretch) in zip(self._head_labels, _COLUMNS[1:]):
            if header == "Estimated size" and measured:
                label.setText(self.tr("Size"))
            else:
                label.setText(self.tr(header))

    def _rebuild(self, rows: list[ComparisonRow]) -> None:
        self._set_headers(any(r.measured_size_text for r in rows))
        for widget in self._rows:
            self._column.removeWidget(widget)
            widget.setParent(None)
            widget.deleteLater()
        self._rows.clear()

        rows_end = self._column.indexOf(self.reason_line)
        for offset, row in enumerate(rows):
            widget = ProfileRow(row, self, self._theme)
            widget.clicked.connect(self._on_row_clicked)
            self._column.insertWidget(rows_end + offset, widget)
            self._rows.append(widget)
        self._fit_name_column()
        self._refresh_reason()
        self._footnote.setVisible(self._estimated and self.info_toggle.isChecked())
        self.info_toggle.setVisible(self._estimated)
        # Column headers describe the estimate columns; in placeholder mode
        # those show nothing, so the header row is pure height.
        self._head.setVisible(self._estimated)
        for row_widget in self._rows:
            row_widget.set_selected(row_widget.profile is self._current)
        self.setVisible(True)
        # Every rebuild deletes the old row widgets, which severs any explicit
        # tab order routed through them - the window re-applies it on this.
        self.rowsRebuilt.emit()

    def _fit_name_column(self) -> None:
        """Never let the name column be narrower than its longest name.

        The six columns share the width by weight alone, so at a 900 px window
        the first one was 146 px and the bold "Extreme (suggested)" beside its
        icon was sliced to "Extreme (suggeste". A share is still what the
        column gets when there is room; this is only its floor. The header's
        first cell takes the same floor, or its labels would drift off their
        columns (B23).
        """
        width = max((row.name_width() for row in self._rows), default=0)
        for row in self._rows:
            row.set_name_column(width)
        self.info_toggle.setMinimumWidth(max(1, width))

    def showEvent(self, event) -> None:        # noqa: N802 - Qt naming
        # The rows are first built before the window's stylesheet is applied,
        # and the stylesheet is what sets the font the floor is measured in.
        super().showEvent(event)
        self._fit_name_column()

    def retint(self, theme: str) -> None:
        """Called by the window on every theme toggle (W2-5)."""
        self._theme = theme
        for row in self._rows:
            row.retint(theme)

    def _on_row_clicked(self, profile: object) -> None:
        if isinstance(profile, Profile):
            # From here the selection is the owner's own, so "Using Fast,
            # which you picked last time" stops being what is happening.
            self._note_profile, self._note_text = None, ""
            self.profileChosen.emit(profile)
            self.select(profile, emit=True)
