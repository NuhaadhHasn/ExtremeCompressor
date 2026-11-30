"""Three layout fixes from the owner's UI audit, on the Compress tab.

1. **The reason for the suggestion is on screen.** It used to live only in the suggested row's
   tooltip, so a keyboard user, a touch user and a screenshot never had it. A line under the rows
   now says it, and keeps saying it when another row is picked and when the app pre-selects what
   was picked last time.
2. **"What runs" is quiet.** The tool chain was the same weight as the size, the saving and the
   time. It is now the muted secondary style, and the missing-tool note is the orange thing (it
   used to be the other way round: an orange chain over a grey note).
3. **Advanced is grouped.** Twelve controls in one flat list became four labelled sections in two
   columns. Every control kept its attribute name, its accessible name and its behaviour.

Two things the first of these uncovered are pinned here too: a profile "picked last time" was
announced in a banner but never stayed selected, and a long-job warning could outlive the long
profile it was about.

The colour checks render the widget and sample pixels, because a stylesheet that reads right can
still lose the cascade (tests/test_gui_theme.py is the record of that).
"""

from __future__ import annotations

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtGui import QAccessible, QColor                   # noqa: E402
from PySide6.QtWidgets import QGroupBox, QLabel                 # noqa: E402

from excmp.analyzer import Category                             # noqa: E402
from excmp.planner import Profile                               # noqa: E402
from gui.mainwindow import MainWindow                           # noqa: E402
from gui.suggest import ComparisonRow                           # noqa: E402
from gui.theme import qss, tokens                               # noqa: E402
from gui.widgets.compare_table import CompareTable              # noqa: E402
from gui.widgets.preset_cards import AdvancedPanel              # noqa: E402

REASON = "Small enough that the full chain costs seconds, so take the best ratio."
REMEMBERED = "Using Fast, which you picked last time for files that were mostly video."


def _row(profile=Profile.NORMAL, **kw):
    base = dict(profile=profile, title=profile.value.title(), chain="7-Zip",
                size_text="about 701.0 MB", size_range="667 – 710 MB",
                saved_text="3%", time_text="about 1 minute", time_range="34s – 2 min",
                ram_text="1.2 GB")
    base.update(kw)
    return ComparisonRow(**base)


def _four(**extreme):
    """Four rows with Extreme suggested."""
    return [_row(Profile.FAST, chain="Zstandard"), _row(Profile.NORMAL),
            _row(Profile.EXTREME, chain="tar → Precomp → 7-Zip", recommended=True,
                 reason=REASON, **extreme),
            _row(Profile.INSANE, chain="tar → Precomp → 7-Zip",
                 caveat="zpaqfranz missing — runs as Extreme")]


def _table(qtbot, theme="dark", rows=None):
    table = CompareTable()
    qtbot.addWidget(table)
    table.setStyleSheet(qss(theme))
    table.retint(theme)
    table.resize(1100, 400)
    table.show()
    if rows is not None:
        table.set_rows(rows)
    qtbot.waitExposed(table)
    return table


@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    yield win
    win.queue.shutdown()


def _reason(table) -> str:
    """The suggested row's reason, from the rows the chooser was given. (Not the row's tooltip:
    on a machine with a tool missing the tooltip carries the missing-tool note as well.)"""
    return next((r.reason for r in table._row_data if r.recommended), "")


def _text_folder(tmp_path):
    src = tmp_path / "notes"
    src.mkdir()
    (src / "a.txt").write_text("compress me. " * 4000)
    (src / "b.log").write_text("line\n" * 9000)
    return src


# ---------------------------------------------------------------------------
# 1. the reason, visible
# ---------------------------------------------------------------------------

def test_the_line_is_plain_prose_built_from_the_existing_reason():
    """No new heuristic: the sentence is the suggested row's own reason, with the profile named
    because the line sits under the table, not inside the row."""
    from gui.suggest import suggestion_line

    assert suggestion_line(_four()) == "Why Extreme is suggested: " + REASON
    assert suggestion_line([_row(p) for p in Profile]) == "", "no suggestion, nothing to say"
    assert suggestion_line([]) == ""
    both = suggestion_line(_four(), remembered=REMEMBERED)
    assert both == REMEMBERED + " Why Extreme is suggested: " + REASON


def test_the_remembered_sentence_uses_the_names_people_see():
    """It used to print the enum values: "Using fast ... for mostly compressed_archive files"."""
    from gui.suggest import remembered_choice_line

    assert remembered_choice_line(Profile.FAST, Category.VIDEO) == REMEMBERED
    line = remembered_choice_line(Profile.EXTREME, Category.COMPRESSED_ARCHIVE)
    assert line == "Using Extreme, which you picked last time for files that were mostly archives."


def test_the_reason_is_on_screen_without_hovering(qtbot):
    table = _table(qtbot, rows=_four())
    line = table.reason_line
    assert line.isVisibleTo(table)
    assert REASON in line.text() and "Extreme" in line.text()
    # under the rows, not above the numbers
    lowest_row = max(row.geometry().bottom() for row in table.rows())
    assert line.geometry().top() >= lowest_row
    # the tooltip stays for the people who do hover
    suggested = table.cards[Profile.EXTREME]
    assert suggested.toolTip() == REASON


def test_the_reason_stays_when_another_row_is_picked(qtbot):
    table = _table(qtbot, rows=_four())
    table.cards[Profile.FAST].clicked.emit(Profile.FAST)
    assert table.current_profile() is Profile.FAST
    assert table.reason_line.isVisibleTo(table)
    assert table.reason_line.text() == "Why Extreme is suggested: " + REASON


def test_no_suggestion_yet_means_no_line_and_no_gap(qtbot):
    table = _table(qtbot)
    assert table.reason_line.text() == ""
    assert not table.reason_line.isVisibleTo(table), "an empty line still costs its height"

    table.set_rows(_four())
    assert table.reason_line.isVisibleTo(table)
    table.clear()
    assert table.reason_line.text() == ""
    assert not table.reason_line.isVisibleTo(table)


def test_a_pre_selected_past_choice_is_said_in_the_line(qtbot):
    table = _table(qtbot, rows=_four())
    table.select(Profile.FAST)
    table.set_selection_note(Profile.FAST, REMEMBERED)
    text = table.reason_line.text()
    assert text.startswith(REMEMBERED)
    assert text.endswith("Why Extreme is suggested: " + REASON), "the suggestion still shows"

    # rows are rebuilt on every re-estimate: the sentence has to survive that
    table.set_rows(_four())
    assert table.reason_line.text().startswith(REMEMBERED)

    # the owner picks for themselves: "Using Fast" is no longer what is happening
    table.cards[Profile.NORMAL].clicked.emit(Profile.NORMAL)
    assert table.reason_line.text() == "Why Extreme is suggested: " + REASON
    table.cards[Profile.FAST].clicked.emit(Profile.FAST)
    assert "picked last time" not in table.reason_line.text()


def test_the_remembered_sentence_never_describes_another_row(qtbot):
    """If anything else moves the selection, "Using Fast" must not sit under a selected Insane."""
    table = _table(qtbot, rows=_four())
    table.select(Profile.FAST)
    table.set_selection_note(Profile.FAST, REMEMBERED)
    table.select(Profile.INSANE)
    assert "Using Fast" not in table.reason_line.text()


def test_a_screen_reader_gets_the_same_sentence(qtbot):
    table = _table(qtbot, rows=_four())
    spoken = table.reason_line.accessibleName()
    assert spoken == "Why Extreme is suggested: " + REASON
    assert "<" not in spoken, "markup must never reach the spoken text"
    iface = QAccessible.queryAccessibleInterface(table.reason_line)
    assert iface.text(QAccessible.Text.Name) == spoken
    # the chooser as a whole describes itself with the same sentence
    assert REASON in table.accessibleDescription()
    # and the row still carries its own reason, as before
    assert REASON in table.cards[Profile.EXTREME].accessibleName()

    table.clear()
    assert table.accessibleDescription() == ""


def test_the_window_shows_the_reason_after_a_real_analysis(window, qtbot, tmp_path):
    with qtbot.waitSignal(window.analysisFinished, timeout=60_000):
        window.add_paths([_text_folder(tmp_path)])
    table = window.compare_table
    suggested = next(r for r in table.rows() if r.property("tone") == "accent")
    reason = _reason(table)
    assert reason, "the fixture has a suggestion with a reason"
    assert table.reason_line.isVisibleTo(window)
    assert reason in table.reason_line.text()
    assert suggested.toolTip().startswith(reason), "the tooltip is kept"

    window.clear_pending()
    assert not table.reason_line.isVisibleTo(window)


def test_a_past_choice_is_really_pre_selected_and_the_line_says_so(window, qtbot, tmp_path):
    """The app said "Using fast, which you picked last time" in a banner and then selected its own
    suggestion anyway: the recommendation was applied after the remembered choice and overwrote
    it. Measured on main 2026-11-30 before this test existed."""
    from gui.prefs import remember_profile

    for category in Category:
        remember_profile(category, Profile.FAST)
    with qtbot.waitSignal(window.analysisFinished, timeout=60_000):
        window.add_paths([_text_folder(tmp_path)])
    table = window.compare_table
    suggested = next(r for r in table.rows() if r.property("tone") == "accent")
    if suggested.profile is Profile.FAST:
        pytest.skip("the fixture's suggestion is the remembered profile; nothing to pre-select")

    assert table.current_profile() is Profile.FAST, "the remembered choice was overwritten"
    assert table.cards[Profile.FAST].is_selected()
    line = table.reason_line.text()
    assert line.startswith("Using Fast, which you picked last time")
    assert _reason(table) in line
    # one place says it, and it is not a banner that the next notice replaces
    assert "picked last time" not in window.banner.text()

    # the owner clicks the suggested row: the sentence about the past choice goes
    table.cards[suggested.profile].clicked.emit(suggested.profile)
    assert table.current_profile() is suggested.profile
    assert "picked last time" not in table.reason_line.text()
    assert _reason(table) in table.reason_line.text()


def test_the_apps_own_suggestion_does_not_count_as_the_owner_choosing(window, qtbot, tmp_path):
    """Selecting the suggested row is the app's doing. It used to set the "the owner touched the
    chooser" flag, which switched the remembered choice off until a job was started."""
    with qtbot.waitSignal(window.analysisFinished, timeout=60_000):
        window.add_paths([_text_folder(tmp_path)])
    assert not getattr(window, "_profile_touched", False)

    other = next(p for p in Profile if p is not window.compare_table.current_profile())
    window.compare_table.cards[other].clicked.emit(other)
    assert window._profile_touched

    window.clear_pending()
    assert not window._profile_touched, "a new drop starts fresh"


def test_a_long_job_warning_does_not_outlive_the_long_profile(window):
    """With a past choice really pre-selected, "this job is about 3 hours" (said for the suggested
    row a moment earlier) would sit above a selected Fast. The warning goes when the selected
    profile is no longer a long one, and nothing else in the strip is touched."""
    from types import SimpleNamespace

    rows = [SimpleNamespace(profile=Profile.EXTREME, time_seconds=3 * 3600.0),
            SimpleNamespace(profile=Profile.FAST, time_seconds=20.0)]
    window.compare_table.select(Profile.EXTREME)
    window._warn_if_long(rows)
    assert window.banner.isVisibleTo(window) and "hours" in window.banner.text()

    window.compare_table.select(Profile.FAST)
    window._warn_if_long(rows)
    assert not window.banner.isVisibleTo(window), "the 3-hour warning is still up beside Fast"

    # a different notice is not this function's to remove
    window.compare_table.select(Profile.EXTREME)
    window._warn_if_long(rows)
    window.banner.show_message("Something else entirely.", tone="info")
    window.compare_table.select(Profile.FAST)
    window._warn_if_long(rows)
    assert window.banner.isVisibleTo(window)
    assert window.banner.text() == "Something else entirely."


# ---------------------------------------------------------------------------
# 2. a quieter "What runs"
# ---------------------------------------------------------------------------

def _has_color(widget, expected_hex: str, tolerance: int = 25) -> bool:
    """True if the widget, as painted on its real background, has a pixel near this colour.

    Grabbed out of the top-level widget, not on its own: a label has no background, and a lone
    grab leaves almost-transparent edge pixels that read back as pure white.
    """
    from PySide6.QtCore import QPoint, QRect

    top = widget.window()
    image = top.grab(QRect(widget.mapTo(top, QPoint(0, 0)), widget.size())).toImage()
    want = QColor(expected_hex)
    for x in range(image.width()):
        for y in range(image.height()):
            got = image.pixelColor(x, y)
            if (abs(got.red() - want.red()) <= tolerance
                    and abs(got.green() - want.green()) <= tolerance
                    and abs(got.blue() - want.blue()) <= tolerance):
                return True
    return False


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_what_runs_is_painted_in_the_muted_token(qtbot, theme):
    palette = tokens(theme)
    table = _table(qtbot, theme, _four())
    qtbot.wait(50)
    for row in table.rows():
        chain = row.chain_label
        assert _has_color(chain, palette["muted"]), f"{row.profile.value}: not muted"
        assert not _has_color(chain, palette["text"]), (
            f"{row.profile.value}: the tool chain is still as loud as the numbers")
    # the numbers people care about keep the full text colour
    fast = table.cards[Profile.FAST]
    numbers = [w for w in fast.findChildren(QLabel) if w.text() == "about 701.0 MB"]
    assert numbers and _has_color(numbers[0], palette["text"])


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_missing_tool_note_is_the_orange_thing(qtbot, theme):
    palette = tokens(theme)
    table = _table(qtbot, theme, _four())
    qtbot.wait(50)
    insane = table.cards[Profile.INSANE]
    note = insane.caveat_label
    assert note is not None and note._full == "zpaqfranz missing — runs as Extreme"
    assert note.isVisibleTo(table)
    assert _has_color(note, palette["warn"]), "the missing-tool note lost its orange"
    # and the chain above it is quiet like every other row's, not orange
    assert not _has_color(insane.chain_label, palette["warn"])
    assert table.cards[Profile.FAST].caveat_label is None


def test_quieter_does_not_mean_less_is_said(qtbot):
    table = _table(qtbot, rows=_four(caveat="Precomp missing — runs as Normal"))
    insane = table.cards[Profile.INSANE]
    assert insane.chain_label._full == "tar → Precomp → 7-Zip"
    spoken = insane.accessibleName()
    assert "tar → Precomp → 7-Zip" in spoken
    assert "zpaqfranz missing — runs as Extreme" in spoken
    # Hovering gives the note too - also on the suggested row, whose tooltip used to be the
    # reason and nothing else.
    assert insane.toolTip() == "zpaqfranz missing — runs as Extreme"
    assert table.cards[Profile.EXTREME].toolTip() == (
        REASON + "\nPrecomp missing — runs as Normal")


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_before_any_files_the_blurb_stays_readable_and_the_note_orange(qtbot, theme):
    """With a tool missing, the whole blurb used to turn orange and the note itself stayed grey."""
    palette = tokens(theme)
    table = _table(qtbot, theme)
    table.set_tool_availability({"7z": None, "precomp": None, "zpaqfranz": None})
    qtbot.wait(50)
    extreme = table.cards[Profile.EXTREME]
    assert extreme.caveat_label is not None and "precomp" in extreme.caveat_label._full
    assert _has_color(extreme.caveat_label, palette["warn"])
    assert _has_color(extreme.chain_label, palette["text"]), "the blurb is the row's main text here"


@pytest.mark.parametrize("width", [760, 900, 1300])
def test_the_suggested_name_is_never_sliced_mid_letter(qtbot, width):
    """At 900 px the name column cut "Extreme (suggested)" to "Extreme (suggeste"."""
    table = _table(qtbot, rows=_four())
    table.resize(width - 50, 400)       # the window minus its two 20 px gutters and a scroll bar
    qtbot.wait(100)
    for selected in (Profile.FAST, Profile.EXTREME):     # the radio glyph changes the text
        table.select(selected)
        qtbot.wait(30)
        name = table.cards[Profile.EXTREME]._name
        name.grab()
        assert name.width() >= name.fontMetrics().horizontalAdvance(name._full), (
            f"{name._full!r} needs more than the {name.width()}px it has")
        assert not name.text().endswith("…")


def test_the_name_floor_keeps_the_headers_over_their_columns(qtbot):
    """The header's first cell has to take the same floor as the rows' (B23)."""
    from PySide6.QtCore import QPoint

    table = _table(qtbot, rows=_four())
    table.resize(760, 400)
    qtbot.wait(100)

    def lefts(widget):
        origin = widget.mapTo(table, QPoint(0, 0)).x()
        layout = widget.layout()
        return [origin + layout.itemAt(i).geometry().x() for i in range(layout.count())]

    heads = lefts(table._head)
    cells = lefts(table.rows()[0].layout().itemAt(0).widget())
    assert len(heads) == len(cells) == 6
    assert all(abs(h - c) <= 3 for h, c in zip(heads, cells)), (heads, cells)


# ---------------------------------------------------------------------------
# 3. Advanced, grouped
# ---------------------------------------------------------------------------

@pytest.fixture
def panel(qtbot, tmp_path):
    p = AdvancedPanel(tmp_path)
    qtbot.addWidget(p)
    p.resize(1000, 400)
    p.setVisible(True)
    qtbot.waitExposed(p)
    return p


#: section title -> the controls in it, in reading order
SECTIONS = {
    "Speed and memory": ("threads", "level", "dict_size", "params"),
    "Where files go": ("output_dir", "temp_dir"),
    "Format and parts": ("format_box", "split"),
    "Password and repair": ("password", "password_confirm", "recovery"),
}


def test_advanced_has_four_labelled_sections(panel):
    assert list(panel.sections) == list(SECTIONS)
    for title, names in SECTIONS.items():
        box = panel.sections[title]
        assert isinstance(box, QGroupBox)
        # a visible heading, and the same words for a screen reader (a group box is announced
        # as a group when focus enters one of its controls)
        headings = [w for w in box.findChildren(QLabel) if w.objectName() == "SectionHead"]
        assert [h.text() for h in headings] == [title]
        assert headings[0].isVisibleTo(panel)
        assert box.accessibleName() == title
        # what the accessibility layer is really handed: a group, with that name
        iface = QAccessible.queryAccessibleInterface(box)
        assert iface.role() == QAccessible.Role.Grouping
        assert iface.text(QAccessible.Text.Name) == title
        for name in names:
            assert box.isAncestorOf(getattr(panel, name)), f"{name} is not under {title!r}"


def test_every_control_is_in_exactly_one_section(panel):
    for names in SECTIONS.values():
        for name in names:
            homes = [t for t, box in panel.sections.items()
                     if box.isAncestorOf(getattr(panel, name))]
            assert len(homes) == 1, (name, homes)
    # the two notes sit with the controls they talk about
    assert panel.sections["Speed and memory"].isAncestorOf(panel.ram_note)
    assert panel.sections["Password and repair"].isAncestorOf(panel.protect_note)


def test_grouping_renamed_nothing(panel):
    """The accessible names are what a screen reader says and what the tests and the guide use."""
    assert {name: getattr(panel, name).accessibleName()
            for names in SECTIONS.values() for name in names} == {
        "threads": "Worker threads", "level": "Compression level",
        "dict_size": "LZMA2 dictionary size", "params": "Extra parameters",
        "output_dir": "Output folder", "temp_dir": "Temporary directory",
        "format_box": "Archive format", "split": "Split into volumes of",
        "password": "Archive password", "password_confirm": "Confirm archive password",
        "recovery": "Recovery records",
    }
    labels = {w.text() for w in panel.findChildren(QLabel)}
    for visible in ("Threads", "Temp folder", "Output folder", "Level", "Dictionary",
                    "Parameters", "Format", "Password", "Recovery", "Split into"):
        assert visible in labels, f"the {visible!r} label is gone"


def _next_tab_stop(widget):
    """Where the Tab key goes from ``widget``: the next widget in Qt's focus chain that is
    shown, enabled, takes Tab focus and is not just the inside of another control."""
    from PySide6.QtCore import Qt

    top = widget.window()
    candidate = widget.nextInFocusChain()
    for _ in range(2000):
        if (candidate.isVisibleTo(top) and candidate.isEnabled()
                and candidate.focusProxy() is None
                and candidate.focusPolicy() & Qt.FocusPolicy.TabFocus):
            return candidate
        candidate = candidate.nextInFocusChain()
    raise AssertionError("no Tab stop found")


def test_tab_walks_the_sections_in_reading_order(panel):
    order = panel.tab_chain()
    names = {id(getattr(panel, n)): n for names in SECTIONS.values() for n in names}
    assert [names[id(w)] for w in order if id(w) in names] == [
        n for group in SECTIONS.values() for n in group]

    # and that is where the Tab key really goes
    walked, widget = [order[0]], order[0]
    for _ in order[1:]:
        widget = _next_tab_stop(widget)
        walked.append(widget)
    assert walked == order


def test_tab_from_the_advanced_button_goes_into_the_open_panel(window, qtbot):
    window.show()
    qtbot.waitExposed(window)
    chain = window.advanced_panel.tab_chain()
    # Closed: Tab leaves the Advanced button for whatever comes after the panel. (Which button
    # that is depends on what is enabled; with no files added the bar's own buttons are not.)
    after = _next_tab_stop(window.advanced_toggle)
    assert not window.advanced_panel.isAncestorOf(after), "a hidden control took the focus"

    window.advanced_toggle.setChecked(True)
    assert _next_tab_stop(window.advanced_toggle) is chain[0]
    assert _next_tab_stop(chain[-1]) is after


def test_the_notes_cost_no_height_while_they_have_nothing_to_say(panel, qtbot):
    """The two empty note labels each held a blank row open in the old list."""
    assert not panel.ram_note.isVisibleTo(panel)
    assert not panel.protect_note.isVisibleTo(panel)
    panel.dict_size.setCurrentIndex(panel.dict_size.count() - 1)
    assert panel.ram_note.isVisibleTo(panel) and "memory" in panel.ram_note.text()
    panel.password.setText("hunter2")
    assert panel.protect_note.isVisibleTo(panel)
    assert "no backdoor" in panel.protect_note.text()
    panel.forget_password()
    panel.dict_size.setCurrentIndex(0)
    assert not panel.ram_note.isVisibleTo(panel)
    assert not panel.protect_note.isVisibleTo(panel)


def test_the_grouped_panel_is_shorter_than_the_flat_list(panel, qtbot, reference_fonts):
    """The flat list measured 506 px at every width (2026-11-30, this machine), which made a
    721 px window 940 px tall. Two columns of sections measure 326; they must not give that back."""
    for width in (860, 1260):
        panel.resize(width, panel.sizeHint().height())
        qtbot.wait(30)
        assert panel.sizeHint().height() <= 360, (width, panel.sizeHint().height())


def test_the_password_hint_is_not_clipped_at_the_narrow_width(panel, qtbot, reference_fonts):
    """The placeholder is the only warning visible before typing (F5), so it has to fit."""
    panel.resize(860, panel.sizeHint().height())
    qtbot.wait(50)
    box = panel.password
    needed = box.fontMetrics().horizontalAdvance(box.placeholderText())
    assert box.width() - 20 >= needed, (box.width(), needed)


# ---------------------------------------------------------------------------
# 4. what the first pass left: a chosen profile, the 1366x768 screen, the path, the note
# ---------------------------------------------------------------------------

def _analyse(window, qtbot, paths):
    with qtbot.waitSignal(window.analysisFinished, timeout=60_000):
        window.add_paths(paths)
    return next(r.profile for r in window.compare_table._row_data if r.recommended)


def _other_than(*profiles):
    return next(p for p in (Profile.FAST, Profile.NORMAL, Profile.INSANE) if p not in profiles)


def test_compress_again_keeps_the_profile_the_past_job_used(window, qtbot, tmp_path):
    """It selected the past job's profile and the analysis then replaced it with the suggestion
    (fast -> extreme, reproduced on 8a4abeb)."""
    from types import SimpleNamespace

    src = _text_folder(tmp_path)
    suggested = _analyse(window, qtbot, [src])
    window.clear_pending()
    past = _other_than(suggested)

    entry = SimpleNamespace(inputs=[str(src)], profile=past.value, split=None, encrypted=False)
    with qtbot.waitSignal(window.analysisFinished, timeout=60_000):
        window._compress_again(entry)
    table = window.compare_table
    assert table.current_profile() is past, "the analysis replaced the past job's profile"
    assert table.cards[past].is_selected()
    # the suggestion is still shown and explained, it is just not applied
    assert table.cards[suggested].property("tone") == "accent"
    assert _reason(table) in table.reason_line.text()
    # and the card and the plan are for the profile that will run
    assert window._summary == window._summary_for(past)


def test_a_profile_picked_before_the_files_survives_the_analysis(window, qtbot, tmp_path):
    src = _text_folder(tmp_path)
    suggested = _analyse(window, qtbot, [src])
    window.clear_pending()
    mine = _other_than(suggested)

    window.compare_table.cards[mine].clicked.emit(mine)        # picked on the empty page
    assert _analyse(window, qtbot, [src]) is suggested
    assert window.compare_table.current_profile() is mine
    assert window._summary == window._summary_for(mine)


def test_a_picked_profile_survives_adding_more_files(window, qtbot, tmp_path):
    src = _text_folder(tmp_path)
    suggested = _analyse(window, qtbot, [src])
    mine = _other_than(suggested)
    window.compare_table.cards[mine].clicked.emit(mine)

    more = tmp_path / "more"
    more.mkdir()
    (more / "c.txt").write_text("another file. " * 3000)
    again = _analyse(window, qtbot, [more])
    assert window.compare_table.current_profile() is mine, (suggested, again)


def test_with_nothing_chosen_the_suggestion_still_applies(window, qtbot, tmp_path):
    src = _text_folder(tmp_path)
    suggested = _analyse(window, qtbot, [src])
    assert window.compare_table.current_profile() is suggested
    # Clear forgets the choice with the files: the next drop is suggested afresh
    mine = _other_than(suggested)
    window.compare_table.cards[mine].clicked.emit(mine)
    window.clear_pending()
    assert _analyse(window, qtbot, [src]) is suggested
    assert window.compare_table.current_profile() is suggested


# -- the whole window on a 1366x768 screen (about 728 px after the taskbar) ---

def _open_advanced_with_notes(window, qtbot):
    window.banner.hide_banner()
    window.advanced_toggle.setChecked(True)
    panel = window.advanced_panel
    panel.dict_size.setCurrentIndex(panel.dict_size.count() - 1)
    panel.password.setText("hunter2")
    qtbot.wait(150)
    return panel


def test_the_window_fits_1366x768_with_advanced_open(window, qtbot, reference_fonts):
    """Opening Advanced made a 721 px window 940 px tall, then 758 after the grouping - still
    more than the 728 px this screen has under the taskbar."""
    from gui.mainwindow import initial_size

    size = initial_size(1366, 728)
    window.resize(*size)
    window.show()
    qtbot.waitExposed(window)
    panel = _open_advanced_with_notes(window, qtbot)

    assert window.minimumSizeHint().height() <= 700, window.minimumSizeHint().height()
    assert (window.width(), window.height()) == size, "opening Advanced resized the window"
    # nothing is scrolled away at this size: the whole panel is on screen
    assert panel.scroll.verticalScrollBar().maximum() == 0
    assert panel.recovery.isVisibleTo(window)
    bar = window.action_bar
    assert bar.mapTo(window, bar.rect().bottomLeft()).y() <= window.height()
    # and the page above keeps enough room to show what is being compressed
    assert window.tabs.height() >= 160

    # the same when the window is maximised on that screen
    window.resize(1366, 728)
    qtbot.wait(100)
    assert (window.width(), window.height()) == (1366, 728)
    assert panel.scroll.verticalScrollBar().maximum() == 0


def test_a_short_window_scrolls_the_panel_instead_of_growing(window, qtbot, reference_fonts):
    """1366x768 at 150% scaling is 910x512 logical pixels, about 472 under the taskbar: the panel
    cannot fit, so it scrolls. (It grew such a window to 940 px.)"""
    window.show()
    qtbot.waitExposed(window)
    window.banner.hide_banner()         # the first-run notice has its own height
    qtbot.wait(50)                      # ...which the window's minimum gives back on the next pass
    window.resize(910, 472)
    qtbot.wait(50)
    assert window.height() == 472
    panel = _open_advanced_with_notes(window, qtbot)
    assert window.height() == 472, window.height()
    assert panel.scroll.verticalScrollBar().maximum() > 0
    assert window.tabs.height() >= 160
    # the last control can still be reached: the scroll area follows the focus
    panel.scroll.ensureWidgetVisible(panel.recovery)
    qtbot.wait(50)
    assert not panel.recovery.visibleRegion().isEmpty()


def test_closing_advanced_gives_the_pages_their_minimum_back(window, qtbot):
    window.show()
    qtbot.waitExposed(window)
    window.banner.hide_banner()
    before = (window.tabs.sizePolicy().verticalPolicy(), window.tabs.minimumHeight(),
              window.minimumSizeHint().height())
    window.advanced_toggle.setChecked(True)
    qtbot.wait(50)
    window.advanced_toggle.setChecked(False)
    qtbot.wait(50)
    assert (window.tabs.sizePolicy().verticalPolicy(), window.tabs.minimumHeight(),
            window.minimumSizeHint().height()) == before
    # and the same when the panel is shown without the button (the "Open Advanced" notice)
    window._focus_params()
    qtbot.wait(50)
    assert window.advanced_toggle.isChecked(), "the button still said closed"
    window.advanced_toggle.setChecked(False)
    qtbot.wait(50)
    assert window.minimumSizeHint().height() == before[2]


# -- the destination path ----------------------------------------------------

def _deep_folder(tmp_path):
    deep = tmp_path / "a folder with a long name" / "and another one inside it" / "project files"
    deep.mkdir(parents=True)
    (deep / "a.txt").write_text("compress me. " * 4000)
    return deep


def test_a_long_destination_does_not_set_the_windows_minimum_width(window, qtbot, tmp_path):
    """The label could not be narrower than its text (up to 430 px), so a populated window
    measured 952 to 1,001 px at its narrowest."""
    window.show()
    qtbot.waitExposed(window)
    _analyse(window, qtbot, [_deep_folder(tmp_path)])
    qtbot.wait(50)
    assert window.minimumSizeHint().width() <= 900, window.minimumSizeHint().width()
    window.resize(900, 600)
    qtbot.wait(100)
    assert window.width() == 900


def test_the_destination_is_elided_in_the_middle_and_kept_in_full_elsewhere(window, qtbot,
                                                                              tmp_path):
    window.show()
    qtbot.waitExposed(window)
    _analyse(window, qtbot, [_deep_folder(tmp_path)])
    window.resize(900, 600)
    qtbot.wait(100)
    label = window._dest_label
    label.grab()                                   # force a paint at this width
    shown = label.displayed_text()
    full = str(window._output_path_for(window._pending))
    assert "…" in shown and not shown.endswith("…"), shown
    assert shown.endswith(".excmp"), "the file name is the part that must stay readable"
    assert label.fontMetrics().horizontalAdvance(shown) <= label.width()
    assert label.toolTip() == full
    assert label.text() == "→  " + full, "text() is the truth, not what fitted"
    assert full in label.accessibleName()
    # the name box keeps a usable width instead of being squeezed to one letter
    assert window.name_edit.width() >= 120


# -- the missing-tool note ---------------------------------------------------

def test_the_missing_tool_note_wraps_instead_of_being_cut(qtbot):
    table = _table(qtbot, rows=_four())
    insane = table.cards[Profile.INSANE]
    note = insane.caveat_label
    table.resize(1300, 400)
    qtbot.wait(100)
    wide = insane.height()
    one_line = note.height()
    assert note.fontMetrics().horizontalAdvance(note.text()) <= note.width(), "fits when wide"

    table.resize(850, 400)                         # a 900 px window
    qtbot.wait(100)
    assert note.text() == "zpaqfranz missing — runs as Extreme", "nothing is cut"
    assert note.wordWrap()
    assert note.height() > one_line, "the note did not take a second line"
    assert insane.height() > wide
    # every line of it is inside the row
    assert note.mapTo(insane, note.rect().bottomLeft()).y() <= insane.height()
    assert insane.toolTip() == "zpaqfranz missing — runs as Extreme"


def test_a_wrapping_note_does_not_inflate_the_minimum_height(qtbot):
    """A plain word-wrapped QLabel reports the height it would need at its narrowest, and the
    scrolling page is sized by minimums: four such labels once made a scrollbar out of nothing.
    This one asks for one line as its minimum and tells the layout its real height per width."""
    table = _table(qtbot, rows=_four())
    insane = table.cards[Profile.INSANE]
    note = insane.caveat_label
    line = note.fontMetrics().lineSpacing()
    assert note.minimumSizeHint().height() <= line + 2
    assert note.sizeHint().height() <= line + 2
    assert note.hasHeightForWidth()
    assert note.heightForWidth(2000) <= line + 2
    assert note.heightForWidth(110) >= 2 * line
    assert insane.minimumSizeHint().height() <= table.cards[Profile.EXTREME].sizeHint().height()
