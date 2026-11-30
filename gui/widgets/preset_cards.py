"""The preset catalogue + the Advanced expander.

The four-card PresetSelector that used to live here was merged into the
profile chooser (widgets/compare_table.py, W1-13 in research/23): the cards
and the estimate table rendered the same decision twice. What remains is the
catalogue the chooser renders from - honest one-liners, no silent degrading -
and the Advanced panel.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QSpinBox,
                               QToolButton, QVBoxLayout, QWidget)

from excmp.planner import Profile

from excmp.ram import (MIB, dict_choices as _dict_choices, fmt_dict,
                       lzma2_compress_ram, lzma2_decompress_ram)

from ..format import fmt_size
from ..theme import CARD_MARGINS, GAP_BLOCK, GAP_INTRA, GUTTER


def _parse_dict(text: str) -> int:
    """"256m" -> bytes. The inverse of excmp.ram.fmt_dict."""
    text = text.strip().lower()
    unit = text[-1:]
    number = int(text[:-1] or 0)
    return number * (1 << 30) if unit == "g" else number * MIB


# (profile, glyph, title, honest one-liner, tools it wants)
#
# W2-5: `glyph` is retained as the accessible-text fallback and for the CLI,
# but the GUI no longer renders it - gui/icons.py paints a theme-tinted Fluent
# SVG instead. Emoji rendered as Windows 10's 2016 flat set beside Windows
# 11's Fluent set, could not follow the theme, and made a screen reader say
# "high voltage Fast".
PRESETS: list[tuple[Profile, str, str, str, tuple[str, ...]]] = [
    (Profile.FAST, "⚡", "Fast",
     "Quickest. Best when time matters more than size.", ()),
    (Profile.NORMAL, "⚖️", "Normal",
     "The everyday choice. Small files in reasonable time.", ("7z",)),
    (Profile.EXTREME, "🔥", "Extreme",
     "Smaller still. Slow, and needs free disk space while it works.",
     ("7z", "precomp")),
    (Profile.INSANE, "🌙", "Insane",
     "The smallest possible. Can take hours: leave it running overnight.",
     ("7z", "precomp", "zpaqfranz")),
]


class _FitScrollArea(QScrollArea):
    """A scroll area that asks for exactly its content.

    QScrollArea's own size hint is capped at 24 text lines and its minimum is
    a few dozen pixels, neither of which is what a panel wants: this one wants
    to be as tall as what is in it, and may be squeezed down to ``FLOOR`` (two
    rows and a heading) before it stops giving way. It never scrolls sideways;
    its minimum width is its content's.
    """

    FLOOR = 120

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._sized = False
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def sizeHint(self) -> QSize:                # noqa: N802 - Qt naming
        inner = self.widget()
        if inner is None:
            return super().sizeHint()
        hint = inner.sizeHint()
        # Wrapped notes make the content's height depend on its width, and a
        # plain size hint guesses that width. Once this area has a real one,
        # ask for the height the content needs at it.
        if self._sized and inner.hasHeightForWidth():
            hint.setHeight(inner.heightForWidth(self.viewport().width()))
        return hint

    def resizeEvent(self, event) -> None:       # noqa: N802 - Qt naming
        super().resizeEvent(event)
        if not self._sized or event.size().width() != event.oldSize().width():
            self._sized = True
            self.updateGeometry()

    def eventFilter(self, watched, event) -> bool:      # noqa: N802 - Qt naming
        # The content changed size (a note appeared): QScrollArea adjusts its
        # scroll bars for that, but this area's own hint has changed too.
        if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()
        return super().eventFilter(watched, event)

    def minimumSizeHint(self) -> QSize:         # noqa: N802 - Qt naming
        inner = self.widget()
        if inner is None:
            return super().minimumSizeHint()
        return QSize(inner.minimumSizeHint().width(),
                     min(self.FLOOR, inner.sizeHint().height()))


class AdvancedPanel(QFrame):
    """Progressive disclosure: everything here has a sane default."""

    #: True just before the panel is shown, False just after it is hidden. The
    #: window uses it to let the page above give way while the panel is open.
    shownChanged = Signal(bool)

    def __init__(self, default_temp: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setVisible(False)

        from excmp.ram import physical_cores
        #: The Settings tab's thread count, wired in by MainWindow: the job
        #: runs `this panel or Settings`, so the RAM note has to as well.
        self.fallback_threads = lambda: 0
        cores = os.cpu_count() or 2
        self.threads = QSpinBox(self)
        self.threads.setRange(0, max(2, cores * 4))
        self.threads.setValue(0)
        # Auto is one thread per physical core (measured best for 7-Zip; see
        # tests/test_default_threads.py), so the label can name that count.
        self.threads.setSpecialValueText(
            self.tr("auto (%d cores)") % physical_cores())
        self.threads.setAccessibleName(self.tr("Worker threads"))
        self.threads.setToolTip(self.tr(
            "Auto gives 7-Zip and zpaqfranz one thread per physical core. "
            "Lower it to keep the machine usable during a long job."))

        # Empty on purpose: a folder typed here is a one-off override for the next job, and a pre-filled box
        # always won over Settings > Temporary folder (found by the user guide). The hint shows what applies.
        self.temp_dir = QLineEdit("", self)
        self.temp_dir.setPlaceholderText(str(default_temp))
        self.temp_dir.setAccessibleName(self.tr("Temporary directory"))
        self.temp_dir.setToolTip(self.tr(
            "Precomp can inflate data 2–5× mid-pipeline. Point this at a "
            "drive with room."))
        temp_browse = QPushButton(self.tr("Browse…"), self)
        temp_browse.setAccessibleDescription(self.tr("Choose the temporary directory"))
        temp_browse.clicked.connect(self._pick_temp)
        self._temp_browse = temp_browse

        # The level/dictionary knobs (research/23 section 5). Both default to
        # "profile decides" so the common path is unchanged; the dictionary
        # list is capped by B9's RAM rule, because a choice the machine cannot
        # run is not a choice.
        self.level = QSpinBox(self)
        self.level.setRange(0, 9)
        self.level.setValue(0)
        self.level.setSpecialValueText(self.tr("profile default"))
        self.level.setAccessibleName(self.tr("Compression level"))
        self.level.setToolTip(self.tr(
            "Higher is smaller and slower. The profile already picks a sane "
            "one; this overrides it for this job only."))

        self.dict_size = QComboBox(self)
        self.dict_size.addItem(self.tr("profile default"), "")
        for size in _dict_choices():
            self.dict_size.addItem(fmt_dict(size), fmt_dict(size))
        self.dict_size.setAccessibleName(self.tr("LZMA2 dictionary size"))
        self.dict_size.setToolTip(self.tr(
            "Bigger finds matches further apart, and costs roughly 13x its "
            "own size in RAM while compressing. The list stops where this "
            "machine would run out."))
        self.dict_size.currentIndexChanged.connect(self._show_ram)
        # The thread count changes the figure as much as the dictionary does.
        self.threads.valueChanged.connect(self._show_ram)

        self.params = QLineEdit("", self)
        self.params.setPlaceholderText(self.tr("extra 7-Zip switches, e.g. -mqs"))
        self.params.setAccessibleName(self.tr("Extra parameters"))
        self.params.setToolTip(self.tr(
            "Method switches only. -p, -o, -w and @listfile are refused: they "
            "would move the output or put a password in the log, and the "
            "verified publish depends on knowing where the file went."))
        self.params.textChanged.connect(self._show_ram)

        self.ram_note = QLabel("", self)
        self.ram_note.setObjectName("Subtitle")
        self.ram_note.setWordWrap(True)

        # --- F1/F3/G3/G4: everything below shipped CLI-only first ----------
        # All four belong in Advanced because each has a sane default and none
        # is needed for the ordinary job. The password is deliberately two
        # inline fields rather than a dialog: this app has a no-modal rule, and
        # a mistyped password is unrecoverable, so it gets confirmed here.
        self.password = QLineEdit(self)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        # F5. The old text was "leave empty for no password", which is the
        # only string visible in this field before a user types and framed the
        # choice as an opt-in convenience with no consequence. The consequence
        # is the whole point.
        self.password.setPlaceholderText(
            self.tr("empty for none - if set, there is no recovery"))
        self.password.setAccessibleName(self.tr("Archive password"))
        # F5. The honest sentence lives in a tooltip, and a tooltip needs a
        # mouse hover - so a keyboard or screen-reader user could set a
        # password having never been told it is unrecoverable. The description
        # is the accessibility layer's own channel for exactly this, announced
        # after the name rather than instead of it.
        self.password.setAccessibleDescription(self.tr(
            "There is no backdoor, no reset and no recovery. If you lose "
            "this password the data in the archive is gone."))
        self.password.setToolTip(self.tr(
            "Encrypts the whole archive - filenames and hashes included - with "
            "Argon2id and AES-256-GCM. There is no backdoor and no reset: if "
            "you lose this password the data is gone."))
        self.password_confirm = QLineEdit(self)
        self.password_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_confirm.setPlaceholderText(self.tr("type it again"))
        self.password_confirm.setAccessibleName(self.tr("Confirm archive password"))
        self.password_confirm.setAccessibleDescription(self.tr(
            "Typed twice because a typo here cannot be recovered by anybody."))

        self.protect_note = QLabel("", self)
        self.protect_note.setObjectName("Subtitle")
        self.protect_note.setWordWrap(True)
        self.password.textChanged.connect(self._show_protect)
        self.password_confirm.textChanged.connect(self._show_protect)

        self.recovery = QComboBox(self)
        self.recovery.addItem(self.tr("none"), None)
        for pct in (1, 3, 5, 10):
            self.recovery.addItem(self.tr("%d%% of the archive") % pct, pct)
        self.recovery.setAccessibleName(self.tr("Recovery records"))
        self.recovery.setToolTip(self.tr(
            "Extra PAR2 data stored beside the archive so a bad sector or a "
            "truncated download can be repaired, not just detected. Costs that "
            "percentage in disk space."))

        self.split = QLineEdit("", self)
        self.split.setPlaceholderText(self.tr("one file"))
        self.split.setAccessibleName(self.tr("Split into volumes of"))
        self.split.setToolTip(self.tr(
            "Break the finished archive into numbered parts, e.g. 100m or 4g. "
            "Useful for FAT32 drives and flaky uploads. Extraction only needs "
            "the .001 - it finds the rest."))

        self.format_box = QComboBox(self)
        self.format_box.addItem(self.tr(".excmp (verified)"), "excmp")
        self.format_box.addItem(self.tr(".7z (compatible)"), "7z")
        self.format_box.addItem(self.tr(".zip (compatible)"), "zip")
        self.format_box.setAccessibleName(self.tr("Archive format"))
        self.format_box.setToolTip(self.tr(
            "Our .excmp keeps a per-file SHA-256 ledger, so the restore can be "
            "re-verified any time. A plain .7z or .zip opens in any tool but "
            "carries no ledger, so it cannot be re-checked later - it is still "
            "extracted and hashed before we hand it over."))

        self.output_dir = QLineEdit("", self)
        self.output_dir.setPlaceholderText(self.tr("next to the first input"))
        self.output_dir.setAccessibleName(self.tr("Output folder"))
        out_browse = QPushButton(self.tr("Browse…"), self)
        out_browse.setAccessibleDescription(self.tr("Choose the output folder"))
        out_browse.clicked.connect(self._pick_output)
        self._out_browse = out_browse

        # Notifications and the tray moved to Settings in wave 3c. Advanced is
        # for *per-job overrides* - threads, temp folder, where this archive
        # goes. "Do you want a toast when jobs finish" is an app preference and
        # was being asked in two places, only one of which was remembered.

        # Four labelled sections in two columns. The panel used to be one
        # flat list of twelve rows: nothing said which rows went together, and
        # it stood 506 px tall, which made a 721 px window 940 px tall when it
        # opened. It is 326 px now (351 with both notes showing), and the
        # window no longer grows for it at all: see the scroll area below and
        # MainWindow._make_room_for_advanced. The controls are the same
        # objects under the same attribute and accessible names; only where
        # they sit changed.
        #
        # The two notes are hidden while empty. Each used to hold a blank row
        # open in the list.
        self.ram_note.setVisible(False)
        self.protect_note.setVisible(False)

        #: title -> its group box, in reading order (down the left column,
        #: then down the right).
        self.sections: dict[str, QGroupBox] = {}
        self._field_labels: list[QLabel] = []
        self._grids: list[QGridLayout] = []

        speed = self._section(self.tr("Speed and memory"))
        self._field(speed, self.tr("Threads"), self.threads)
        self._field(speed, self.tr("Level"), self.level)
        self._field(speed, self.tr("Dictionary"), self.dict_size)
        speed.addWidget(self.ram_note, speed.rowCount(), 1, 1, 2)
        self._field(speed, self.tr("Parameters"), self.params)

        places = self._section(self.tr("Where files go"))
        self._field(places, self.tr("Output folder"), self.output_dir, out_browse)
        self._field(places, self.tr("Temp folder"), self.temp_dir, temp_browse)

        shape = self._section(self.tr("Format and parts"))
        self._field(shape, self.tr("Format"), self.format_box)
        self._field(shape, self.tr("Split into"), self.split)

        # The password and its confirmation are stacked, not side by side: in
        # a half-width column the first field's placeholder ("empty for none -
        # if set, there is no recovery") is the only warning on screen before
        # anything is typed (F5), and two fields on one line clipped it.
        protect = self._section(self.tr("Password and repair"))
        self._field(protect, self.tr("Password"), self.password)
        self._field(protect, "", self.password_confirm)
        protect.addWidget(self.protect_note, protect.rowCount(), 1, 1, 2)
        self._field(protect, self.tr("Recovery"), self.recovery)

        # The groups sit in a scroll area whose size hint is its content, so
        # with room the whole panel shows and nothing scrolls. Without room (a
        # 1366x768 screen at 125% or 150% scaling) the panel gets shorter and
        # scrolls, where it used to push the window off the screen.
        body = QWidget(self)
        body.setObjectName("Plain")
        self.scroll = _FitScrollArea(self)
        self.scroll.setWidget(body)
        self.scroll.viewport().setObjectName("Plain")
        frame = QVBoxLayout(self)
        frame.setContentsMargins(1, 1, 1, 1)       # inside the card's own border
        frame.addWidget(self.scroll)

        columns = QHBoxLayout(body)
        columns.setContentsMargins(*CARD_MARGINS)
        columns.setSpacing(GUTTER + GAP_INTRA)
        titles = list(self.sections)
        for column_titles in (titles[:2], titles[2:]):
            column = QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(GAP_BLOCK)
            for title in column_titles:
                column.addWidget(self.sections[title])
            column.addStretch(1)
            columns.addLayout(column, 1)

        # Tab follows the reading order above. Qt's default is the order the
        # widgets were created in, which is the old flat list's.
        chain = self.tab_chain()
        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)

    def _section(self, title: str) -> QGridLayout:
        """A labelled group of rows. A QGroupBox, so the accessibility layer
        is handed a real group with the heading as its name (pinned in
        tests/test_gui_ui_polish.py; not yet tried with a screen reader). The
        visible heading is our own label, because a styled group-box title
        cannot be laid out on the grid."""
        box = QGroupBox(self)
        box.setObjectName("Section")
        box.setFlat(True)
        box.setAccessibleName(title)
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(GAP_BLOCK)
        grid.setVerticalSpacing(GAP_INTRA)
        grid.setColumnStretch(1, 1)
        head = QLabel(title, box)
        head.setObjectName("SectionHead")
        grid.addWidget(head, 0, 0, 1, 3)
        self.sections[title] = box
        self._grids.append(grid)
        return grid

    def _field(self, grid: QGridLayout, label: str, control: QWidget,
               button: QWidget | None = None) -> None:
        """One row: the label, the control, and a Browse button if it has one."""
        row = grid.rowCount()
        name = QLabel(label, grid.parentWidget())
        grid.addWidget(name, row, 0)
        self._field_labels.append(name)
        if button is None:
            grid.addWidget(control, row, 1, 1, 2)
        else:
            grid.addWidget(control, row, 1)
            grid.addWidget(button, row, 2)

    def tab_chain(self) -> list[QWidget]:
        """Every control Tab stops on, in reading order. The window splices
        this between the Advanced button and the buttons after it."""
        return [self.threads, self.level, self.dict_size, self.params,
                self.output_dir, self._out_browse, self.temp_dir, self._temp_browse,
                self.format_box, self.split,
                self.password, self.password_confirm, self.recovery]

    def showEvent(self, event) -> None:        # noqa: N802 - Qt naming
        """Give every section the same label column, so the fields line up
        down each column. Done here, not in the constructor: the stylesheet's
        font is only applied once the widget is polished."""
        super().showEvent(event)
        width = max((label.sizeHint().width() for label in self._field_labels),
                    default=0)
        for grid in self._grids:
            grid.setColumnMinimumWidth(0, width)

    def setVisible(self, visible: bool) -> None:       # noqa: N802 - Qt naming
        """Tell the window BEFORE the panel appears, and after it has gone.

        The order is the point. Announced from showEvent, the window's layout
        had already been activated with the panel in it and the page above at
        its full minimum, which raised the window's minimum height and grew a
        480 px window to 558 before the page could give way.
        """
        if visible:
            self.shownChanged.emit(True)
        super().setVisible(visible)
        if not visible:
            self.shownChanged.emit(False)

    def _show_ram(self) -> None:
        """Say what the current dictionary will cost before the job starts."""
        chosen = self.dict_size.currentData() or ""
        self.ram_note.setVisible(bool(chosen))
        if not chosen:
            self.ram_note.setText("")
            return
        size = _parse_dict(chosen)
        # Same order the job uses: this panel, then the Settings tab, then one
        # thread per physical core.
        from excmp.ram import physical_cores
        threads = (self.threads.value() or self.fallback_threads()
                   or physical_cores())
        self.ram_note.setText(self.tr(
            "About %s of memory while compressing, %s to extract.")
            % (fmt_size(lzma2_compress_ram(size, threads)),
               fmt_size(lzma2_decompress_ram(size))))

    def _show_protect(self) -> None:
        """Say the unrecoverable part while they are still typing it.

        F5 made this match its own docstring. It used to *replace* the
        consequence with "The two entries do not match yet." for the entire
        time the user was typing the confirmation - which is exactly the
        moment they are deciding whether to encrypt at all. The consequence
        now stands from the first keystroke and the mismatch notice is
        appended to it, so the two pieces of news never compete for the same
        label.
        """
        first = self.password.text()
        self.protect_note.setVisible(bool(first))
        if not first:
            self.protect_note.setText("")
            return
        note = self.tr(
            "This archive will need this password to open. There is no "
            "backdoor and no reset - if it is lost, so is the data.")
        if self.password_confirm.text() != first:
            note += "  " + self.tr("The two entries do not match yet.")
        self.protect_note.setText(note)

    def password_value(self) -> str | None:
        """The password for this job, or None. Raises ValueError if the two
        fields disagree, because writing an archive whose password the user
        did not intend is the one mistake that cannot be undone."""
        first = self.password.text()
        if not first:
            return None
        if self.password_confirm.text() != first:
            raise ValueError(
                "the two passwords do not match - type the same one twice")
        return first

    def forget_password(self) -> None:
        """Clear the secret, keep the preferences.

        A password is per-job; recovery, split size and format are settings
        somebody may well want again. Until this existed, typing one password
        silently encrypted every later archive with it - and since the field
        renders as dots there was nothing on screen to notice.
        """
        self.password.clear()
        self.password_confirm.clear()
        self.protect_note.setText("")
        self.protect_note.setVisible(False)

    def recovery_percent(self) -> int | None:
        return self.recovery.currentData()

    def split_size(self) -> int | None:
        """Bytes per volume, or None. Raises ValueError with a readable
        reason, which the caller shows the way it shows a bad Parameters line."""
        text = self.split.text().strip()
        if not text:
            return None
        from excmp.volumes import VolumeError, parse_size
        try:
            return parse_size(text)
        except VolumeError as exc:
            # This panel's contract with the window is ValueError-with-a-reason
            # - the same one `stage_options()` uses for a bad Parameters line,
            # and what the inline error banner already knows how to show.
            # Translating here keeps that promise in one place instead of
            # teaching the caller about a second exception type.
            raise ValueError(str(exc)) from exc

    def archive_format(self) -> str:
        return self.format_box.currentData() or "excmp"

    def job_extras(self) -> dict:
        """Everything the queue needs from this panel beyond StageOptions.

        One accessor rather than four scattered reads, so a caller cannot
        quietly forget the password and write an unencrypted archive the user
        asked to protect.
        """
        return {
            "password": self.password_value(),
            "recovery": self.recovery_percent(),
            "split": self.split_size(),
            "archive_format": self.archive_format(),
        }

    def stage_options(self):
        """The engine's StageOptions for this panel, or raise ValueError with
        a reason the Parameters line can show."""
        from excmp.engine import StageOptions
        from excmp.ram import parse_extra_args

        return StageOptions(
            level=self.level.value() or None,
            dict_size=self.dict_size.currentData() or None,
            extra_args=tuple(parse_extra_args(self.params.text())),
        )

    def _pick_temp(self) -> None:
        name = QFileDialog.getExistingDirectory(
            self, self.tr("Temporary folder"), self.temp_dir.text())
        if name:
            self.temp_dir.setText(name)

    def _pick_output(self) -> None:
        name = QFileDialog.getExistingDirectory(
            self, self.tr("Output folder"), self.output_dir.text() or str(Path.home()))
        if name:
            self.output_dir.setText(name)


class AdvancedToggle(QToolButton):
    """The ▸/▾ disclosure control for :class:`AdvancedPanel`."""

    def __init__(self, panel: AdvancedPanel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._panel = panel
        self.setCheckable(True)
        self.setText("▸  " + self.tr("Advanced"))
        self.setAccessibleName(self.tr("Show advanced options"))
        self.toggled.connect(self._on_toggled)

    def _on_toggled(self, shown: bool) -> None:
        self._panel.setVisible(shown)
        self.setText(("▾  " if shown else "▸  ") + self.tr("Advanced"))
        self.setAccessibleName(
            self.tr("Hide advanced options") if shown
            else self.tr("Show advanced options"))
