"""The window must fit the screen it opens on. (UI v3, wave 1 blocker.)

The target machine's primary display is 1366x768. The window used to open at a
hard-coded 1080x900 - 132px taller than that entire screen - which is the
loudest UI complaint on record: "its too big for screen". No design decision
can override this; whatever layout ships, it ships inside the display.
"""

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QApplication  # noqa: E402

from gui.mainwindow import MainWindow       # noqa: E402


@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    yield win
    win.queue.shutdown()


def test_the_window_opens_inside_the_available_screen(window):
    screen = QApplication.primaryScreen()
    avail = screen.availableGeometry()

    assert window.width() <= avail.width(), (
        f"window {window.width()}px wide on a {avail.width()}px screen")
    assert window.height() <= avail.height(), (
        f"window {window.height()}px tall on a {avail.height()}px screen")


def test_the_window_never_hardcodes_a_size_taller_than_small_laptops(window):
    """768 logical pixels of height is the floor this app targets (i7-3540M-era
    panels). Whatever the screen under test reports, the *requested* size must
    stay under that floor when the screen is small - pin the arithmetic."""
    from gui.mainwindow import initial_size

    w, h = initial_size(1366, 768)
    assert h <= 768 and w <= 1366
    # And with the taskbar eating ~40px, still no clipping.
    w, h = initial_size(1366, 728)
    assert h <= 728

    # A big desktop monitor should not get a postage stamp either.
    w, h = initial_size(2560, 1440)
    assert h >= 900 and w >= 1100


def test_the_window_has_a_sane_minimum_so_scaling_cannot_trap_it(window):
    """At 125-150% Windows scaling the logical screen shrinks to ~910x512. A
    minimumSize larger than that makes the window unresizable into view."""
    assert window.minimumWidth() <= 900
    assert window.minimumHeight() <= 520


# ---------------------------------------------------------------------------
# W1-11: the fit regression gate. This class of bug shipped once already.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("size", [(1180, 721), (1092, 614), (910, 512)],
                         ids=["1366x768@100%", "1366x768@125%", "1366x768@150%"])
def test_the_empty_compress_page_needs_no_scrolling(window, qtbot, size,
                                                    reference_fonts):
    """Before a single file is dropped there is nothing that can justify a
    scrollbar - yet at 125% the old layout overflowed even when empty."""
    window.resize(*size)
    window.show()
    qtbot.waitExposed(window)
    assert window._scroll.verticalScrollBar().maximum() == 0, (
        f"empty state scrolls at {size}")


# ---------------------------------------------------------------------------
# The height budget, in measured pixels rather than intentions.
#
# Everything below is measured with the REAL Windows fonts (conftest sets
# QT_QPA_FONTDIR). That matters more than it sounds: Qt's offscreen plugin
# renders tofu boxes of the wrong width without it, and these gates spent
# wave 1 measuring tofu - the populated page reported 669px when it was
# really 748px.
#
# Wave 2a (Activity tab) took the populated page 869 -> 748px. Wave 2b's
# compaction took it 748 -> 415px:
#
#   drop zone  116 ->  40   intake chip once files are in
#   analysis   200 ->  99   details behind a disclosure
#   chooser    401 -> 236   (i) disclosure merged onto the column-header strip,
#                           no "Pick a profile" heading restating that strip,
#                           4px gaps, no caption duplicating the disclosure
#
# The EMPTY page now fits 150% scaling, which it never has before - that gate
# is parametrized above and is no longer an aspiration.
#
# The POPULATED page does not, and research/23 §2.4's <=300px target cannot be
# reached without giving up something the product has decided to keep. The
# arithmetic, with every item already at its compacted size:
#
#     intake chip                 40   (32px touch floor + border + margins)
#     analysis card               99   (headline + bar + gain note; the rest
#                                       is already behind Details)
#     chooser                    236   (4 rows = 168 of it)
#     page margins + 2 gaps       40
#                              -----
#                                415
#
# Reaching 300 means cutting 115px, and there are only three places to get
# it: show two profile rows instead of four (-84, but comparing four IS the
# chooser), collapse the analysis card entirely (-99, that card is why the
# app exists), or take rows below the 32px touch floor W2-4 just adopted from
# the Windows guidance. §2.4's budget and §3.3's control-height rule cannot
# both hold. Recorded rather than fudged; the target stays as a strict xfail
# so re-opening it is a deliberate act.
# ---------------------------------------------------------------------------

# 2026-08-07 this measured 415 and the guard sat at 420. B8 moved it to 447,
# and the cause is worth recording because it is not drift:
#
# Before B8 the estimator's `low` and `high` collapsed to the same value on
# this fixture, so `suggest._span` returned "" and each profile row rendered a
# single number with no range line. B8 made the codec factor depend on
# compressibility - fixing an estimate that had been excluding the truth on 3
# of 4 profiles - and the ranges are no longer degenerate, so every row now
# carries the second line it always should have.
#
# The alternative was to suppress the range to keep the page short. That was
# rejected: J1 exists so the product stops presenting a guess as a single
# number, and hiding the uncertainty to save 27px would undo the phase.
# `_span` was compacted instead ("38.1 - 85.9 MB", one unit rather than two),
# which is where some of the width went back.
#
# Kept at the exact measured height rather than rounded up, so any *further*
# growth still trips this.
#
# B17 moved it to 504, for the same kind of reason. Insane's time used to come
# from a 2.5 MB/s fallback, because `_CODEC_RATE` had no key for its chain; it
# is now measured (0.091 MB/s at -m58). On this fixture that makes Insane
# ~24x slower than Extreme for the same result, and the chooser says so: a
# one-line note on the Insane row (+19px: 69 against the other rows' 50) and
# the caption that points at it (+38px). Measured both ways on 2026-09-27:
# with that note suppressed the page is exactly 447, identical to main. So
# every pixel of the growth is the warning. Hiding a true warning to keep the
# page short was rejected for the same reason B8 rejected hiding the ranges.
#
# 2026-11-30 moved it to 510, for the line under the rows that says why the
# suggested profile is suggested. That reason was a tooltip and nothing else,
# and the owner's UI audit asked for it on screen. Measured both ways on this
# fixture, same machine, same minute: 472 without the line (the 504 ceiling
# had 32px of slack by then) and 510 with it. On screen the line is one row of
# text, +21px (page 447 -> 468 at 910x512); the hint says +38 because a
# word-wrapped label's size hint assumes a narrower width than it is given.
# The line is hidden, and costs nothing, while there is no suggestion.
POPULATED_PAGE_MEASURED = 510
POPULATED_PAGE_TARGET = 300       # research/23 §2.4


def _populate(window, qtbot, tmp_path):
    src = tmp_path / "data"
    src.mkdir()
    (src / "a.txt").write_text("compress me. " * 4000)
    (src / "b.bin").write_bytes(bytes(range(256)) * 500)

    window.resize(910, 512)
    window.show()
    qtbot.waitExposed(window)
    with qtbot.waitSignal(window.analysisFinished, timeout=60_000):
        window.add_paths([src])
    qtbot.wait(50)
    return window._scroll.widget()


def test_the_populated_compress_page_never_grows_again(window, qtbot, tmp_path,
                                                       reference_fonts):
    page = _populate(window, qtbot, tmp_path)
    height = page.sizeHint().height()
    assert height <= POPULATED_PAGE_MEASURED, (
        f"populated Compress page grew to {height}px "
        f"(ceiling {POPULATED_PAGE_MEASURED}px; it measured 415 on 2026-08-07)")


@pytest.mark.xfail(strict=True, reason=(
    "415px after wave 2b's compaction. The remaining 115px only exists in "
    "places the product has decided to keep: four comparable profile rows, "
    "an always-visible analysis card, and the 32px touch floor. See the "
    "arithmetic above - §2.4 and §3.3 of research/23 contradict each other, "
    "and this xfail is the record of that, not a to-do."))
def test_the_populated_compress_page_meets_the_150_percent_budget(
        window, qtbot, tmp_path):
    page = _populate(window, qtbot, tmp_path)
    assert page.sizeHint().height() <= POPULATED_PAGE_TARGET


def test_the_page_fits_910_logical_pixels_of_width(window, qtbot,
                                                   reference_fonts):
    """150% scaling leaves 910 logical px. The widest label used to force the
    page minimum to 939px and grow a horizontal scrollbar."""
    page = window._scroll.widget()
    assert page.minimumSizeHint().width() <= 900, (
        f"page minimum width {page.minimumSizeHint().width()}px")


def test_the_commit_button_never_scrolls_away(window, qtbot, tmp_path):
    """W1-2: the action bar lives outside the scrolling page, so the Compress
    button is on screen in EVERY configuration - it used to sit 428-860px
    below the fold as soon as analysis populated."""
    window.resize(1180, 721)
    window.show()
    qtbot.waitExposed(window)
    assert window.compress_button.isVisible()
    # The button must NOT be a descendant of the scroll area.
    parent = window.compress_button.parent()
    while parent is not None:
        assert parent is not window._scroll.widget()
        parent = parent.parent()


def test_the_action_bar_follows_the_compress_tab(window, qtbot):
    window.show()
    qtbot.waitExposed(window)
    assert window.action_bar.isVisible()
    window.tabs.setCurrentWidget(window.extract_tab)
    assert not window.action_bar.isVisible()
    window.tabs.setCurrentWidget(window._scroll)
    assert window.action_bar.isVisible()


def test_a_hostile_archive_name_blocks_compression_with_words(window, qtbot, tmp_path):
    """The editable name goes through safepath - the app must not create a
    file it would refuse to read - and the refusal is textual, not a colour."""
    src = tmp_path / "data"
    src.mkdir()
    (src / "a.txt").write_text("x" * 1000)
    with qtbot.waitSignal(window.analysisFinished, timeout=60_000):
        window.add_paths([src])
    assert window.compress_button.isEnabled()

    window.name_edit.setText("evil:name")
    assert not window.compress_button.isEnabled()
    assert window._name_error.isVisibleTo(window.action_bar)

    window.name_edit.setText("fine name")
    assert window.compress_button.isEnabled()
    out = window._output_path_for(window._pending)
    assert out.name == "fine name.excmp"


def test_the_action_registry_exists_and_fires_the_same_slots(window, qtbot):
    """W1-9: QActions behind the tab-corner hamburger - no QMenuBar row, the
    150% height budget has no room for one."""
    assert window.tabs.cornerWidget() is window.menu_button
    for key in ("add-files", "add-folder", "open-archive", "pause",
                "clear-finished", "theme", "about", "exit"):
        assert key in window.actions, f"missing action {key}"

    before = window.theme_name
    window.actions["theme"].trigger()
    assert window.theme_name != before

    window.actions["about"].trigger()
    assert window._about_card is not None
    assert window._about_card.isVisibleTo(window)
    assert "v0" in window._about_card.findChild(type(window.queue_status)).text()


def test_copy_as_command_reproduces_the_job(window):
    from gui.models import Job, JobKind
    from excmp.planner import Profile
    from pathlib import Path as P

    job = Job(kind=JobKind.COMPRESS, inputs=[P("C:/in/data")],
              out_path=P("C:/out/data.excmp"), profile=Profile.EXTREME)
    cmd = window._job_as_command(job)
    assert cmd == ('python -m excmp compress "C:\\in\\data" '
                   '-o "C:\\out\\data.excmp" -p extreme')


# ---------------------------------------------------------------------------
# W1-1: geometry persistence (the first QSettings in the app)
# ---------------------------------------------------------------------------

def _fresh_window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    return win


def test_window_geometry_survives_a_relaunch(qtbot, tmp_path):
    # 640x480 fits every screen including the offscreen platform's default -
    # anything bigger would (correctly) trip the clamp and hide the point.
    first = _fresh_window(qtbot)
    first.resize(640, 480)
    first.close()
    first.queue.shutdown()

    second = _fresh_window(qtbot)
    try:
        assert (second.width(), second.height()) == (640, 480)
    finally:
        second.queue.shutdown()


def test_settings_land_in_the_isolated_ini_not_the_registry(qtbot, tmp_path):
    win = _fresh_window(qtbot)
    win.resize(700, 500)
    win.close()
    win.queue.shutdown()
    ini_files = list(tmp_path.rglob("*.ini"))
    assert ini_files, "geometry was not written through the isolated QSettings"


def test_a_stored_geometry_bigger_than_the_screen_is_clamped(qtbot):
    """A window remembered from a big monitor must not reopen 900px tall on a
    1366x768 laptop - that is the original bug wearing a QSettings coat."""
    from PySide6.QtCore import QSettings

    first = _fresh_window(qtbot)
    first.resize(700, 500)
    first.close()
    first.queue.shutdown()
    # Sabotage the stored size to something no screen here can show.
    settings = QSettings()
    assert settings.contains("window/geometry")
    first2 = _fresh_window(qtbot)
    first2.resize(5000, 4000)
    first2.close()
    first2.queue.shutdown()

    second = _fresh_window(qtbot)
    try:
        avail = QApplication.primaryScreen().availableGeometry()
        assert second.width() <= avail.width()
        assert second.height() <= avail.height()
    finally:
        second.queue.shutdown()
