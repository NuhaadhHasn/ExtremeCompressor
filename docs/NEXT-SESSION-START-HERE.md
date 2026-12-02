# 🚦 START HERE — handoff (rewritten 2026-12-02: Explorer submenu built and reviewed but NOT merged; flat icon and research merged; older blocks below are history)

> **State at the end of 2026-12-02. Released version is still 0.1.5 (nothing newer is published).**
>
> **Merged to `main` since 0.1.5 (not yet in a release):**
> - **Flat app icon** (`packaging/draw_icon.py` draws `assets/app-icon-512.png`; `packaging/make_icon.py` builds `assets/app.ico`; two new tests in
>   `tests/test_app_icon.py`). A solid blue tile, a white document pinched from both sides, one orange bolt. Looked at 16-64 px on light and dark.
>   NOT yet checked in the installed app or in Explorer, and the guide/README pictures were not regenerated (run `tools/guide_shots.py` and
>   `tools/shots.py` before the next release if the window icon shows in them).
> - **Research note** `docs/research/25-archiver-gap-analysis-2026-12.md` (PeaZip, 7-Zip, WinRAR, Bandizip, UniExtract2 gap analysis; many
>   facts are unverified and listed in the note). Its top recommendations after the menu: opt-in file associations; "Test" for foreign archives
>   (the menu branch already does this); passwords on .7z/.zip output; Convert/Repair in the window; a filter box in "What's inside".
>
> **Branch `explorer-menu` (pushed to origin, NOT merged; local worktree `.claude/worktrees/agent-a8b37e79870b0d836`, locked).** One cascading
> "ExtremeCompressor" entry in the per-user Explorer menu (HKCU, no administrator). On files and folders: "Compress…" and "Compress to an
> .excmp here". On the 30 archive types 7-Zip opens (through `SystemFileAssociations`, so no other program's default is touched): "Extract here",
> "Extract to a new folder", "Extract…", "Test archive", "Open as archive", and for `.excmp` also "Compare with a folder…". Five commits
> (eda4000 to 37cf438). It went through THREE independent adversarial reviews; each found real defects that were fixed test-first.
> Round 1: "Extract here" could overwrite via Windows device names (aux, com1…), touched bystander files' zone marks, failed with more than
> 64 MiB of other files in the folder, quick compress merged unrelated requests, a zip containing `manifest.json` could not be tested.
> Round 2: a wrong-password retry reopened an overwrite, a held handle destroyed a finished restore, a failed take-back split an archive and
> said success, Mark of the Web was lost. Round 3: a kept restore was swept after a day, a failed stage lost its marker, the Restore tab said
> "verified" under a foreign archive, password questions were lost. Round 3 found NO overwrite path and no SHA-256 weakening.
> Design now: both extract entries restore into a private `~x-<hex>\c` folder beside the archive and move items in with a no-replace rename
> (a taken name sends the whole archive to a new folder); a blocked rename keeps the complete restore and says where
> (`RESTORE COMPLETE - read me.txt`); stale stage folders are swept after a day only with our marker; "Test archive" on a foreign archive says
> "7-Zip's test found no error", never "verified"; the installer runs `shell install` on a first install only and `shell repair` on updates.
>
> **Not yet done on this branch (do these first next session):**
> 1. **The full suite has NOT passed LOCALLY on it.** (CI on the branch PASSED: run 46836196832, 3,328 passed, 109 skipped, 1 xfailed, 14 min, no abort;
>    the skips are the tests that need the real tools and the owner's real files, so CI is not a substitute for the local run. That CI passed with no abort
>    makes memory pressure on the owner's PC the likelier cause, but that is unproven.) A full local run died with `Fatal Python error: Aborted` at about 46% (inside pytest-qt's teardown
>    `_process_events`, in the span of the new window tests). `tests/test_explorer_verbs_gui.py` passes ALONE (53 tests), so it is an
>    interaction with an earlier test (a Qt object or timer left running). A verbose re-run was killed by the low-memory reaper at 35%, so the
>    culprit is not yet named. Look at CI first (`gh run list --branch explorer-menu`: it runs the full suite on GitHub's machine), then find
>    it by running the window test files in slices, or one verbose run on a quiet machine (about 12 min quiet; 80 min when memory is tight).
>    The corpus guard was clean (233 files, 0 added, 0 removed, 0 modified).
> 2. A **real Explorer click** by the owner: does Explorer show ONE entry (not two) on an archive (the same key name sits under `*` and under
>    the type)? Does the menu vanish above 15 selected items (no `MultiSelectModel`)? The fake registry cannot show this. The installer was
>    compiled with ISCC but never run, and `packaging/smoke_test.py` has not been run against a build with the new menu.
> 3. Open points the reviewers left: finished jobs keep a password in memory (already so on main); the size guard is blind on a re-restore of
>    the oldest archives (ledgers without a route); the Restore tab's listing-password question is not re-asked after a displaced banner;
>    rar, iso, msi, vhd and arj were not run through the engine (only zip, 7z, tar, gz, tgz, bz2, tbz2, xz, txz, lzma, zst, tzst, wim, cab).
> 4. After merge: version 0.1.6 with the usual verified release recipe (bump `excmp/__init__.py`, `installer.iss` twice, CHANGELOG; CI; build;
>    a REAL in-app update test with the old window ready; uninstall; smoke test; reinstall `/TASKS=contextmenu`; sign; verify; `gh release
>    create`; clean-machine workflow). Regenerate the screenshots and the guide. Delete the local `explorer-menu` and `worktree-agent-*`
>    branches and the locked worktree only after the usual inventory (`git worktree list`, `git status`, unlink junctions first).
>
> **Plan agreed with the owner on 2026-12-02 (two sessions, in this order):**
> - **Session A, "finish and release the menu":** on a quiet PC (other apps closed) run the corpus guard + full suite on `explorer-menu`; if the
>   Qt abort repeats, slice the window test files to name the culprit and fix it; the owner does the one real right-click check (one entry or two on
>   an archive; behaviour above 15 selected files); merge (`--no-ff`), regenerate screenshots, release 0.1.6 (new flat icon + Explorer submenu) with the full
>   verified recipe, then check winget #494013 and add the 0.1.6 manifest only after #494013 merges.
> - **Session B, "the five ideas" (owner agenda, one branch and one merge per item, in this order):** (1) the Word-at-Extreme time estimate (quiet
>   machine; recipe in the benchmark note); (2) `excmp compare ARCHIVE FOLDER --restore-to DIR`; (3) the Explorer "Compare with a folder…" verb is ALREADY in
>   `explorer-menu`, so only check it once more after release; (4) the opt-in Recycle Bin of originals (default off; only after a verified archive and a
>   clean compare; Recycle Bin, never a permanent delete; the guide and CLAUDE.md note must say it relaxes "inputs never modified"); (5) a design study for
>   incremental update and scheduled backups BEFORE any code (a format change). Then, from research note 25: opt-in file associations, passwords on .7z/.zip
>   output, Convert/Repair in the window, a filter box in "What's inside".
>
> **The owner's requests of 2026-12-01/02 and where each stands:**
>
> | Request | Status |
> |---|---|
> | Do the "5 ideas" | (1) Word-at-Extreme time estimate: NOT done (needs a quiet machine; recipe in `docs/benchmarks/2026-11-30-second-corpus-estimator-check.md`). (2) CLI `compare --restore-to`: NOT done. (3) Explorer "Compare with a folder…": built, in the `explorer-menu` branch. (4) Opt-in Recycle Bin of originals: NOT done (the owner said yes; it must be opt-in, default off, only after a verified archive and a clean compare, Recycle Bin and not a permanent delete; document that it relaxes "inputs never modified"). (5) Incremental update and scheduled backups: NOT started (design study first; it is a format change). |
> | PeaZip-style cascading Explorer menu for all archive types | Built and reviewed 3 times; branch unmerged (above). |
> | Research PeaZip, WinRAR, 7-Zip and others for features and UI ideas | Done: research note 25 on main. |
> | Flat logo instead of 3D | Done and merged; not in a release; screenshots not regenerated. |
> | Fill the SignPath form | Submitted by the owner on 2026-12-02 (Download URL left blank: that page must mention SignPath code signing; the Reputation text says honestly that the project is new and cites the winget PR). Wait for their reply; do not publish the signing-policy page before an approval. |
> | winget | PR **#494013** (0.1.5) is the live one (the old #491011 was auto-closed by the bot when its files were swapped and cannot be reopened). Its CLA check passes, the Azure pipeline passed, and it waits for a volunteer moderator. Check it from time to time: `gh pr view 494013 --repo microsoft/winget-pkgs`. |
> | Self-signed certificate | Answered: no trust benefit (still "unknown publisher"). |
>
> **Loose ends on this machine (Claude scratchpad, not the repo):** probe folders (`probe-*`, `run-*`, `review*`) left by the review agents; two
> hold a file named like a Windows device (`COM¹`) that ordinary `rmtree` cannot delete (use the `\\?\` prefix). Tests wrote nothing to the real
> registry keys; the owner's PC still has the 0.1.5 flat menu installed.

# 🚦 START HERE — handoff (rewritten 2026-12-01: 0.1.5 released; restore-the-differences, doctor, regenerable screenshots; older blocks below are history)

> **2026-12-01: v0.1.5 is PUBLISHED and installed** (https://github.com/NuhaadhHasn/ExtremeCompressor/releases/tag/v0.1.5; signature verified
> against the built-in key). Checks, all passed: the full suite (3,049 passed, 1 skipped, 1 xfailed; 80 min because memory was tight) with the
> corpus guard clean, CI green, the real in-app update 0.1.4 -> 0.1.5 (the first attempt exited 1 because the old window was still starting
> and ignored the close request: Setup waited its 20 s and refused cleanly, which is the designed behaviour; the rerun, waiting until the
> window was ready, exited 0), the smoke test (33 checks), and `clean-machine.yml` on the released file. New in 0.1.5:
> - **Restore just the differences** (Restore tab, after a comparison): the archive's own copy of the missing and changed files, through
>   the ordinary checked restore, into the folder under "Restore to"; refuses a destination that is the compared folder, inside it or holding
>   it; offers nothing when the engine could not keep every difference. Found along the way and fixed: the selected-restore path read a solid
>   archive's cost only from the "What's inside" list, so a restore started from a comparison replayed the whole archive without saying so.
> - **`excmp doctor` and Settings > Copy diagnostics** (`excmp/doctor.py`): version, Windows build, cores/RAM, free space, tools found. No file
>   names, nothing personal (home shown as `~`). The bug form asks for it (it asked installed-app users to run a Python one-liner in the repo).
> - **`tools/guide_shots.py`** regenerates every guide picture (16, incl. the compare screen) from the QA sweep in one command, with a test
>   that keeps its mapping in step with the guide; the README shots and GIF come from `tools/shots.py` (both regenerated for the current UI).
>
> **The top open ESTIMATOR item (measured, not fixed):** Extreme on WORD files takes about 6-11x the time the app shows (three runs: 4 s est vs
> 23-46 s, 39 s est vs 414 s; roughly 0.1 MB/s of input against the model's ~1 MB/s). Sizes are sound (7 of 7 inside the range or smaller);
> Insane on a PowerPoint set landed inside both ranges (13.4 MB, 1,284 s); PowerPoint times are inside. Record, data and the exact fix recipe:
> `docs/benchmarks/2026-11-30-second-corpus-estimator-check.md` (give `.docx` its own Extreme rates in `excmp/estimate.py`, with the
> compress/verify split from `profile_job.py EXTREME`, and update the pins in `tests/test_b29_docx_by_content.py` in the same change). Needs a
> quiet-machine protocol, so it was not tuned on a guess.
>
> **winget:** PR #491011 (0.1.2) still waits for a volunteer moderator (no human reply as of 2026-12-01). The 0.1.3-0.1.5 manifests are NOT
> submitted: one update PR for the latest version after it merges (or replace its files, with the owner's agreement).
> **Signing:** unchanged: the owner applies to SignPath (`docs/signing/SIGNPATH-APPLICATION-DRAFT.md`).
>
> **Ideas, not started (ranked):** (1) fix the Word-at-Extreme time estimate (above); (2) "compare" and "restore the differences" on the command
> line (`excmp compare --restore-to DIR`); (3) an Explorer "Compare with an archive…" verb; (4) an opt-in "move the originals to the Recycle Bin after a
> verified archive" (NEEDS THE OWNER: it breaks the product rule "inputs are never modified"; compare + verify make it safe enough to ask);
> (5) incremental update of an existing archive (adds only changed files; a format change, the biggest feature); (6) scheduled backup jobs
> (Task Scheduler). Not verified on this PC: Python 3.11, real FAT/exFAT drives, a real screen reader, OneDrive placeholders, `winget install`
> from the manifest.

# 🚦 START HERE — handoff (rewritten 2026-11-30: 0.1.4 released; compare-a-folder, UI polish, signing groundwork; older blocks below are history)

> **2026-11-30: v0.1.4 is PUBLISHED** (https://github.com/NuhaadhHasn/ExtremeCompressor/releases/tag/v0.1.4; signature verified against the
> built-in key) **and installed on the owner's PC.** Release checks, all passed: CI green, the real in-app update 0.1.3 -> 0.1.4 with the
> old window open (exit 0, menu and association kept), the smoke test (33 checks incl. the real uninstall and the new version-metadata
> checks on the built files), `clean-machine.yml` on the released file (19 runtime DLLs removed; bare Precomp 0xC0000135; Insane
> byte-identical), and a real use of `excmp compare` through the installed program. What 0.1.4 holds:
>
> - **Compare a folder with an archive** (`excmp/compare.py`, `excmp compare ARCHIVE FOLDER`, Restore tab "Compare with a folder…").
>   Built by a Fable agent, then attacked by THREE independent adversarial reviews; each found false "Identical" paths (an added link; a
>   sampled layout guess; a file rewritten mid-read; Windows case folding vs NTFS, e.g. Kelvin sign; an archived EMPTY folder swapped for a
>   junction; 8.3 short names; invalid ledger names), all fixed test-first. A structural safeguard now makes a silently dropped entry an error
>   (`_Run.audit()` by NAME, `FolderComparison.identical` cross-checks its own counts). Rules: links are never followed (a link the archive
>   has nothing for = difference, exit 3; archived files behind a link = "could not be compared", exit 4); files are read with writers denied
>   and fstat'ed before and after; names are matched by asking Windows (lstat/realpath/samestat), never by folding letters. Exit 0 only when
>   identical. LESSON (memory `excmp-yes-features-need-repeated-review.md`): a feature whose job is to say "yes" needs repeated adversarial
>   review until a round finds nothing real; each round here found something the last missed.
> - **UI polish** (Fable agent): the suggestion's reason is on screen, "What runs" is muted, Advanced is four grouped sections, the window
>   fits 1366x768 with Advanced open (the owner's real screen), "Compress again" keeps its profile, a long path no longer sets the minimum
>   width. Found along the way and fixed: a remembered profile was announced but not selected.
> - **The programs and the installer now carry real version information** (they had none: empty product name/company/version).
>   `packaging/exe_version_info.py` generates it from `excmp.__version__`; the smoke test reads it back.
> - **`.xlsx/.xlsm/.xltx` reserve 9x in the low-space warning** (10 Excel-made Office templates, 8.18x byte-weighted: a THIN sample). A second
>   corpus (`C:\excmp-bench\b29\corpora\docx2/pptx2`, which OVERLAPS the first) gave docx 8.9x and pptx 2.1x byte-weighted with the same
>   per-file spread, so docx 20x is conservative (warning only). The drag-out guard polls every 0.05 s.
> - **A workflow builds the installer from the repository** (`.github/workflows/build-installer.yml`, manual or on a `v*` tag; pins in
>   `packaging/build-constraints.txt`); verified on a clean runner: the full smoke test passes on the CI-built installer.
>
> **Code signing (free): researched, groundwork done, the owner has to apply.** No free trusted certificate can be generated by us (a
> self-signed one still says "unknown publisher"). SignPath Foundation (free for OSI projects, manual review, may decline a young
> project, wants Authors/Reviewers/Approvers + MFA, a "Code signing policy" page and an automated build) is the one realistic route;
> Azure Artifact Signing is about 10 USD a month and individuals only in the USA/Canada; Microsoft Store (individual accounts free since
> 2025) would mean repackaging as MSIX and replacing the in-app updater. `docs/signing/SIGNPATH-APPLICATION-DRAFT.md` holds what is met,
> the gaps (a solo maintainer; a days-old project) and the maintainer's checklist. Do not publish its policy text before an approval.
>
> **winget:** PR #491011 (0.1.2; CLA signed, checks passed) is still waiting for a volunteer moderator (checked 2026-11-30: no review, no
> human comment). The 0.1.3 and 0.1.4 manifests are NOT submitted: submit ONE update PR (latest version) after #491011 merges, or, if
> it stays open for long and the owner agrees, replace its files with the latest version (`tools/make_winget_manifest.py --version <v>
> --sums dist/SHA256SUMS`, fork `NuhaadhHasn/winget-pkgs`, files through the API, no clone).
>
> **Measured and decided NOT to build (do not redo):** same-handle read-back in the restore gate. A design study found several cases it
> would miss that today's read-back catches (same tar name twice, A.txt/a.txt, hard links, antivirus changing a file after close), and a
> quiet probe (`C:\excmp-bench\b29\probe_readback.py`, 2,000 small files, alternating) saved about 1.7 ms a file on the pure file
> cycle (6.04 s -> 2.65 s) with the same delete cost: about 15% of a Fast job on ~1,800 files, below the study's 20% bar, for a change to
> the integrity gate. A profile of a Normal job on 147 MB Office/PDF (`profile_job.py`; 21 s total) shows the time is 20% preparing
> files, 61% the 7-Zip codec, 16% the self-test: no dominant avoidable bottleneck. Parallel Precomp is also shelved (see below).
>
> **Not verified (honest list):** Python 3.11 (no interpreter here; CI has a 3.11 leg and is green); real FAT/exFAT volumes; a real screen
> reader; the guide's Restore images 07-09 still show two buttons (their generator is not in the repo); OneDrive placeholders (a compare
> would trigger a download); `winget install` from the manifest.
>
> **Housekeeping done 2026-11-30:** the old `ExtremeCompressor-b21` worktree (its `tools\bin` was a JUNCTION to the main tools folder:
> unlinked first, main verified unchanged) and the agents' worktrees/branches; regenerable `build\` and `dist\` output; the old flat
> `tools/bin/zpaqfranz.exe` (identical to the pinned copy); about 530 MB of verified-duplicate or disposable scratch in
> `C:\excmp-bench\b29`. Kept on purpose: `corpora` (docx2, pptx2, png2, jpeg2, nested3), `clean-repo`, `logo`, `scratch-dedup` inputs.
> The full suite on the combined tree: 2,978 passed, 1 failed (a dedup TIMING test that failed only under contention from many agents and
> passes alone; the run took 62 min instead of 26), corpus guard clean; CI green.
>
> **Still to do / ideas:** the winget update above; the SignPath application (owner); regenerate guide images 07-09 and the README shots
> (`tools/shots.py`) for the new UI; the audit's remaining layout item is done; compare-a-folder could get a "restore only the
> differences" action; a measured Insane/Extreme profile on a second corpus; code signing once approved.

# 🚦 START HERE — handoff (rewritten 2026-11-27: 0.1.2 released, tools bundled; older blocks below are history)

> **2026-11-27: v0.1.2 is PUBLISHED** (https://github.com/NuhaadhHasn/ExtremeCompressor/releases/tag/v0.1.2; signed `SHA256SUMS`, the
> signature verifies against the key built into the app) **and installed on the owner's PC**. 0.1.1 was released 2026-11-26. What 0.1.2 is:
> **the installer carries the external tools** (7-Zip Extra 26.06 `7za.exe`, Precomp 0.4.7, zpaqfranz 64.8, FLAC 1.5.0, balrogg 1.4),
> staged by `packaging/stage_tools.py` (offline when `tools/bin` is complete) and verified against the pins by the PyInstaller spec, so an
> installed app has Insane and Extreme without downloading anything (before this it had neither). Discovery: a full 7-Zip from a fixed
> Program Files path is preferred when it is 26.02 or newer (it opens RAR and ISO), otherwise the bundled one; a copy found through `PATH`
> is **never** preferred (CWE-427: Explorer starts the app in the clicked file's folder and `shutil.which` searches the current directory
> first); RAR/ISO with only `7za` gets a plain message, not "damaged". `excmp tools` lists what is found and marks `[included with the app]`.
> `THIRD-PARTY-NOTICES.md` was rewritten from the licence files in `licenses/tools/` (Precomp is Apache-2.0, zpaqfranz MIT, FLAC GPL-2.0/BSD,
> balrogg GPL-3.0) and carries the **written source offer** for the GPL programs; no source is bundled (owner's decision).
>
> **Two installer defects were found only by really uninstalling and are fixed and pinned (`tests/test_e3_running_marker.py`):** the first
> 0.1.2 build's uninstaller crashed on start (Inno forbids `WizardSilent` in the uninstaller and `UninstallSilent` in Setup; both were in one
> expression), and a silent run could wait for ever on the script's own message box (`/SUPPRESSMSGBOXES` does not silence it). A silent run now
> refuses without a box. The real 0.1.1 to 0.1.2 update (old window open, the app's own silent flags) exits 0, keeps the menu and association,
> and the smoke test passes (`packaging/smoke_test.py`, including Insane with only the bundled tools and PATH cut to Windows' folders).
>
> **winget:** a pull request is open at https://github.com/microsoft/winget-pkgs/pull/491011 (fork `NuhaadhHasn/winget-pkgs`, branch
> `NuhaadhHasn.ExtremeCompressor-0.1.2`; no clone: the repo is huge, files were added through the API). Microsoft's checks passed
> (`Azure-Pipeline-Passed`, `Validation-Completed`); it waits on the **owner replying to the bot with `@microsoft-github-policy-service
> agree`** (a legal agreement in the owner's name: never post it for them) and on a volunteer moderator. `winget install --manifest`
> was not run (needs an admin setting).
>
> **Clean-machine check: PROVEN (2026-11-27).** `.github/workflows/clean-machine.yml` (manual) installs the released 0.1.2 on a
> throwaway Windows runner, takes 19 Visual C++ runtime DLLs out of System32, shows a bare Precomp fails (0xC0000135, so the test can
> fail), and the installed app still round-trips Insane byte-identical. Run it again for each release:
> `gh workflow run clean-machine.yml -f version=<v>`.
>
> **Merged after 0.1.2 (on `main`, not yet released): Settings search and drag-out from the Restore list** (`gui/widgets/settings_tab.py`,
> `gui/widgets/extract_tab.py`). Drag-out unpacks the picked files to a staging folder under `%TEMP%\excmp-drag` and hands Explorer file
> URLs, copy only. Rules, each with a test (`tests/test_drag_out.py`): capped by bytes (128 MB) AND by the estimated time for the archive's
> own stage chain (8 s); folders, split archives, foreign archives that are not a real zip (checked by magic, not suffix) and truncated
> listings are refused; two picks with one file name are refused; files come from the archive the rows were read from; staging
> folders are kept up to 2 minutes / 3 (Explorer may still be copying), all removed on exit, stale ones swept at start-up never through
> a junction; the unpack runs under a guard thread that cancels it if the bytes really written (the unpack's own private scratch folder
> plus staging) pass the limit or it takes over 30 s, because an archive can lie about its sizes. An independent Fable review found 8
> defects and two automated security reviews found two more; all fixed. Not done on purpose: a byte budget inside the stage runner (the
> guard polls every 0.2 s, so a fast writer can overshoot a little). **A real mouse drag was verified** (see
> `memory/excmp-real-mouse-drag-testing.md`: drive the mouse from a separate process, never inject input from the process in the drag loop).
> The review also found a bug that was already there: **"Restore selected" from a zip with `A.txt` and `a.txt` (or the same name twice)
> returned the wrong file** (7-Zip matches members case-insensitively); the engine now refuses an ambiguous pick. The shared
> `rmtree_force` no longer walks through a junction. The Restore list's tick boxes are styled for the dark theme.
>
> **2026-11-30: v0.1.3 is PUBLISHED** (https://github.com/NuhaadhHasn/ExtremeCompressor/releases/tag/v0.1.3; signed, signature verified
> against the built-in key) **and installed on the owner's PC.** It carries everything below that says "unreleased" (Settings search,
> drag-out, the wrong-file fix, the temp-space fixes, dark-theme tick boxes). Release checks, all passed on the final build: CI green,
> the real in-app update 0.1.2 -> 0.1.3 with the old window open (exit 0, menu and association kept), the packaging smoke test (incl. the
> real uninstall), and `clean-machine.yml` on the released file (19 runtime DLLs removed, bare Precomp fails with 0xC0000135, Insane
> byte-identical). **winget for 0.1.3 is NOT submitted yet:** the 0.1.2 pull request (microsoft/winget-pkgs#491011, CLA signed, checks
> passed) is still waiting for a moderator; submit the 0.1.3 update PR (`tools/make_winget_manifest.py --version 0.1.3 --sums
> dist/SHA256SUMS`, fork `NuhaadhHasn/winget-pkgs`, files through the API, no clone) once that one merges, or replace its files with 0.1.3
> if it is still open and the owner agrees.
>
> **Also merged after 0.1.2 (2026-11-27, released in 0.1.3): temp space.** Measured with a sampler on the temp folder (`C:\excmp-bench\b29\peak_temp.py`,
> 39 MB of Office/PDF at Extreme): the chain's tar and Precomp's expanded output stayed on disk until the job ended and the D9 self-test
> then made its own expanded copy beside them, a peak of **1,143 MB**, against the 346 MB the preflight booked. Each stage's input is now
> freed as soon as the next stage has produced its output (`excmp/engine.py`, the chain loop; a stage that steps aside leaves its input for
> the next; a file held open by antivirus is left for the end-of-job cleanup and never fails the job): peak **610 MB**, same archive, same
> verification. The preflight's Precomp inflation table (`excmp/planner.py`) gained `.docx` 20x, `.pdf` 7x, `.pptx` 8x, from file-by-file
> measurement of the 51 Office/PDF files in `temp-copies` (ONE corpus; byte-weighted figures rounded up, not worst cases: small files
> expand more, and the same slice still needs ~610 MB against 462 MB now booked). Inflation only feeds the low-space WARNING (`peak`);
> the refusal uses `floor`, which has no inflation term. **`.xlsx` is unmeasured.** The same figure feeds Insane's RAM range in the GUI.
>
> **Parallel Precomp is SHELVED, with numbers (do not redo it):** two Precomp processes on two size-balanced halves of 147 MB of Office/PDF
> data vs one on the whole, six interleaved runs on the i5-7200U: serial 73.3/79.0/93.4 s, parallel 50.3/63.1/81.0 s, **median 1.25x, worst
> case 0.91x**, output bytes identical (+14 B). Precomp runs on ONE tar today, so it would mean splitting the tar and a new manifest
> schema (4) that 0.1.0-0.1.2 refuse; a design study (read-only, Fable) put the end-to-end gain at ~4-8% for Extreme (~13% if `-r` gains the same)
> and 1-2% for Insane (zpaqfranz dominates), plus ~0.5x pcf of extra temp. Reopen only after a quiet two-corpus measurement through
> `engine.compress` phase events that includes `precomp -r`, and only if the end-to-end gain is at least ~10%.
>
> **Still to do:** the 0.1.3 winget update (above); the next release (recipe: `packaging/RELEASING.md`, `packaging/RELEASING.md`,
> then `clean-machine.yml`, then a winget update PR); the audit's layout items (a visible reason for the suggestion, a quieter
> "what runs" column, grouping Advanced); (two Precomp processes at once is shelved, see above); compare a folder with an archive;
> same-handle read-back in the restore gate; code signing (SignPath: apply, the repo is public). The owner wants the application to be
> **fast, accurate and the best**: measure on real data on the i5-7200U, never at the cost of the lossless guarantee. Housekeeping not
> yet done: regenerable `dist\` and `build\` (inventory first), the old flat `tools/bin/zpaqfranz.exe` (the pinned copy is
> `tools/bin/zpaqfranz/64.8/`), worktree `ExtremeCompressor-b21`. Full suite on `main` before the last guard commits: 2,813 passed,
> 1 skipped, 1 xfailed, corpus guard clean; CI green on the merge.

# 🚦 START HERE — handoff (rewritten 2026-11-26: release 0.1.0, small-files speed, Fast level 12, UI clarity, guide; older text below)

> **2026-11-25/26, all on `main` (CI green, full suites clean):** **v0.1.0 is PUBLISHED and installed** (see the 2026-11-25 block below);
> **Fast is zstd level 12** (1.5-1.8x faster end to end: measured, not the 10-20x a research agent claimed, because a job's time is
> mostly per-file work); **many small files are 1.7-2.7x faster** (no staging copy: the tar stage hashes what it writes; analysis reads a
> file once; one resolve of the destination per pass; four-way hashing in the restore gate) and **the time estimate has a per-file term**
> (8.7 ms a file past the first 24; it was 4.6x too low on 1,801 small files); **the single hashed read denies writers**
> (`excmp/sharedread.py`): an adversarial review found that without it a file rewritten in place while archived was published TORN, so a
> file somebody has open for writing is read twice, as before; **UI clarity pass 1+2** (plain words: Restore tab, Check without restoring,
> Test all four, saved fingerprints); **keep-the-PC-awake + sleep/hibernate/shut down after a clean queue**; five defects the user guide
> found were fixed (encrypted and split archives in the window, the temp-folder setting, a missing output folder, Ctrl+O); the
> **user guide** (`docs/USER-GUIDE.md`, 15 screenshots) is merged; the **winget manifest generator** (`tools/make_winget_manifest.py`)
> works and `winget validate` accepts the 0.1.0 manifest.
>
> **B31 MERGED 2026-11-26 (`62d0cab`)**: a long-range block-dedup stage before the final 7-Zip at Extreme (`excmp/stages/dedup.py`). Measured
> on three corpora with duplicates -49.6% / -30.2% / -48.2% archive bytes, nothing on two controls; I reproduced the menu-card pair myself
> (309.4 MB in: 222,140,075 B on `main` before, 112,034,504 B with the stage, both restores byte-identical by an independent SHA-256, compress
> 468 s vs 490 s). An independent adversarial review found no wrong restore; its denial-of-service findings (an unbounded run list, a 4 GB
> chunk read in one piece, a slow chunker on zero-padded data) were fixed with tests. Full suite 2,693 passed, CI green. An archive that
> uses the stage records `dedup` in its manifest (schema 3 only then), so the published 0.1.0 refuses it with a clear error: that is
> what a **0.1.1 release is for**, and the first real test of the updater. Not done: Insane and Normal have the same gap past their
> dictionary; a period-32 pattern scans at 3.2 MB/s (bounded); the estimator's pre-job figure uses a 256 MiB window.
>
> **Still to do, in order:** update `docs/USER-GUIDE.md` for B31 and the small-files work; release 0.1.1 (`packaging/RELEASING.md`) and watch the installed
> 0.1.0 update itself; submit the winget manifest (a fork of microsoft/winget-pkgs and a pull request: public, ask first); the audit's
> layout items (a visible reason for the suggestion, a quieter 'what runs' column, grouping Advanced); settings search and drag-out from the
> archive list; `same-handle read-back` in the restore gate (the biggest remaining small-file lever, needs a decision: the hash would be
> taken before the restore finishes and a later member can alias an earlier one); a 'compare folder with archive' feature; two Precomp
> processes at once (+1.3-1.6x on Office/PDF jobs, 5-7 days: the research agent's third pick); code signing (SignPath needs the public repo,
> which now exists: apply).
>
> **Using Fable agents:** the owner allows them for real improvement work (ideas, hard engineering, adversarial review, UI clarity), not for
> chores. Brief them fully, give code jobs an isolated worktree, and re-measure what they claim. Reviews of this session's two engine
> changes each found a real flaw the author's tests missed.

# 🚦 START HERE — handoff (rewritten 2026-11-25: B29, B30, E5 updater, E6 icon, licences; older text below is 2026-11-21)
## (2026-11-25 handoff, kept)

> **The repository went public on 2026-11-25 with a rewritten history** (the author's private working notes, `CLAUDE.md`,
> were removed from every commit, which changes every commit hash). **Commit hashes quoted in the docs written before that date
> refer to the old private history and will not resolve here**; the old repository is kept privately by the owner.
> `CLAUDE.md` is git-ignored: each clone keeps its own local copy.

> **2026-11-23 to 25 (merge commits on `main`: B29 `3cf08e9`, B30 `3b64127`, E6 `1e0761e`, E5 `c3cd35a`, licences `e93d785`):**
> a `.docx` is priced by its contents at Insane (B29), a JPEG inside a container x1.45 (B30), the app has an **icon** (E6),
> an **update checker** (E5: signed GitHub releases only, a Settings row, a banner; `packaging/RELEASING.md` is the
> procedure), and the installer ships the LICENSE, the notices and the LGPL/GPL texts. Suite **2,362 passed, 1 skipped,
> 1 xfailed**, corpus guard clean, CI green, frozen build and installer smoke test PASS (92 MB folder, 28.4 MB installer).
> **Owner decisions waiting:** (1) make the repo public? (audit done: no secrets, no binaries in history; the open choices are
> `CLAUDE.md` and `docs/research/` game-repack studies, and the OSI rule in `CLAUDE.md` must come back first); the updater
> reads releases without a token, so it only works once the repo (or a release-only repo) is public; (2) code signing: the
> free route is **SignPath Foundation**, which needs a public repo, an OSI licence (MIT, done), MFA and an automated build;
> Microsoft's Artifact Signing is US/Canada only for individuals; a paid OV certificate is about $150-300 a year;
> (3) **back up `C:\Users\nuhaa\.excmp\update-signing.key`** (no copy exists; lost = one manual reinstall).
> **v0.1.0 was published on 2026-11-25** (https://github.com/NuhaadhHasn/ExtremeCompressor/releases/tag/v0.1.0: the installer, `SHA256SUMS` and `SHA256SUMS.sig`, signed with the owner's key). It was built from `main` at `d09b255`, passed the real install/uninstall smoke test, and was installed on the owner's laptop. The real update path was tested against it (check, download over https from GitHub, signature and SHA-256 verified). **To see an actual update happen a second release is needed** (bump `__version__`, follow `packaging/RELEASING.md`). `winget validate` accepts the 0.1.0 manifest; submitting it to microsoft/winget-pkgs (a fork and a pull request) is still to do. The repository was made public the same day with a rewritten history, so hashes older than that are gone.
> Corpora for the next measurements: `C:\excmp-bench\b29\corpora` (nested3, jpeg2, png2, pptx2, docx2).

> **Five branches merged on 2026-11-21** (merge commits `6f36989` B27, `cfa2a83` B28, `f50f45d`
> I5, `b7cd5da` I5b, `87d756e` E3 and `d859aea`, a fix to I5's tests). Tests: **2,213 passed, 1 skipped, 1 xfailed** locally in three parts, corpus guard
> clean; CI green on every branch (and on `main` after the push). Earlier: B26 `8f59953`,
> B22-B25 `ba84077`, `524881c`, `65e6d9c`, `d9a8965`.
>
> **The owner's 2026-11-20/21 agenda is done**: the Explorer right-click menu (I5, with a Settings
> tab switch, I5b), a frozen build and a per-user installer (E3, **unsigned**), and the work
> around B26 (B27 measured B5's types, B28 priced archives inside archives). The owner said to
> stop at 07:00 on 2026-11-21, so the work stopped there.
>
> **There is no queued phase and no owner agenda.** §3 lists what can be picked, with a
> recommendation: **a third nested corpus**. (B29, 2026-11-23, did the second `.docx` corpus and lifted a PNG-dominant `.docx` at Insane.) **Read §2 first**: the machine cost more
> than the code again (a 6.9 h sleep corrupted a row that a fit then rested on).
>
> **The owner empties `C:\DevCache\_trash` for good, and keeps adding to it**
> (2026-11-19: "there will be more added to trash and it will be permanently
> deleted from my machine"). What that means for this repo:
> - **Hard-linked bench files survive it.** 542 of the 1,811 files under
>   `C:\excmp-bench` share data with names in the trash (`fsutil hardlink list`;
>   b19\jpg-design and jpg-web are two of them): the bench name keeps the data
>   alive, and the disk space only comes back if the owner asks for real copies.
>   **A real copy of the ODT is at `C:\excmp-bench\b26\own\odt-big-01.odt`**
>   (36,764,796 B, SHA-256 `836270c8...ddae8`), made for another session.
> - **The owner said on 2026-11-20 that everything in the trash is backed up**
>   (where was not stated). So nothing below is lost, but **the trash is no
>   restore path for a session**: if a phase needs one of these, ask the owner for
>   the backup, don't look in `_trash`. The 2026-11-18 finished bench folders
>   (`_trash\2026-11-18-excmp-bench-done`, `MOVED.txt`: xtool, silesia, lolz, b14,
>   i11, b13\music2, b18\video-phone, b19\mov-takeout, b19\mov-dl1, b21\m4a,
>   b21\mkv, ...) include the MOV/M4A/MKV sets, the corpora for "Insane on
>   pass-through media".
> - **`My Graphical Projects`**: `C:\excmp-bench\corpora\My Graphical Projects`
>   (123 files, 666,560,229 B, hash-identical to
>   `_trash\2026-11-16-graphical-projects-done`) is what the tests and the guard
>   read. It is backed up too (owner, above), but it is the owner's design work:
>   **still ask before removing the copy**.
> - Nothing in the repo reads `_trash` (one comment in
>   `tests/test_audit_regressions.py`).
>
> **Precomp v0.4.7 is pinned** (B25) in `excmp/toolfetch.py` and lives in
> `tools\bin\precomp\0.4.7\` (gitignored: **a fresh checkout or CI has none and
> falls back to Program Files**; run `toolfetch.fetch_tool(TOOL_MANIFEST
> ["precomp"])` once). **SREP is still unpinned** (it stays out of the engine).
>
> **The machine is shared and tight on memory** (3-6 GB free on a good day, 0.35 GB
> at worst this session). Claude Code's low-memory reaper stopped background
> work six times in B22-B24 and **not once in B26**. **It also sleeps**: see §2.
> Rows and suite parts survive a reap (the batch skips rows that have a result;
> `suite_parts.py` skips parts with a `PART-n-OK` marker). **Launch background
> work through a `.cmd` file**: `(cmd //c "C:\\path\\x.cmd" > /dev/null 2>&1 &)`
> from bash worked all session; `cmd //c 'start ...'` is what fails with "Access
> is denied". **Drive C: had ~124 GB free** on 2026-11-20.
>
> **The owner is cleaning up the machine** (log: `C:\DevCache\CLEANUP-LOG.md`;
> read it before touching disk space, installed software or caches). This session
> added one entry: the B26 staging directory (2 files, 48,645,281 B) went to
> `_trash\2026-11-20-excmp-b26-staging`.
>
> **Target machine:** Dell Inspiron 15-3567, i5-7200U (2 cores / 4 threads),
> 15.9 GB. Run `Get-CimInstance Win32_Processor` before quoting a speed.

```
.venv\Scripts\python.exe -m pytest -q
```

- **The full suite on a shared machine: `C:\excmp-bench\b21\suite_parts.py
  <tree> [--fresh]`**, launched from a `.cmd` file (`C:\excmp-bench\b26\
  run_suite.cmd` is the template). It takes the corpus snapshot, runs the test
  files in three round-robin parts, then compares. **3-6 min a part on a quiet
  machine, 12 min in all** (17 min the first time this session, 3x slower when
  the others are busy). **Run every
  test file the change could touch, not a guessed subset before the suite.**
- **`C:\excmp-bench\contention.ps1`** logs, every 15 s, the bench's CPU share
  against everything else's (`run_contention.cmd` in `b26` starts it). **Stop it
  when the bench is done** (it runs forever; B27 stopped its own on 2026-11-21).
- **Worktree `..\ExtremeCompressor-b21`** is kept, detached at `main`, clean (its `dist\` and
  `build\` from the E3 builds were removed). For the next item: `git switch -c <branch>` in it. Its
  `tools\bin` is a junction to the main checkout's: **unlink it before removing the worktree**. A
  frozen build needs a `.venv` there too (a junction to the main checkout's works; unlink it the same
  way). Main checkout's code is what `b21_app.py` times: **do not edit it while a batch runs**; work in
  the worktree.
- **The timing batch is over and nothing of mine is running**: `C:\excmp-bench\b27\` has the corpora
  (`corpora\`, copies of the owner's files), the rows (`out\b13-app-*.jsonl`), `driver2.py` (the
  reordered batch with a cutoff), `b27_report.py` (the tables of the record) and `mk_handoff.py`-style
  scratch scripts. The contention logger was stopped. `aab2` was started and stopped (no row).

---

## 1. What shipped (2026-11-20 – 11-21)

| item | result | record |
|---|---|---|
| **I5 Explorer menu** | `excmp shell install/uninstall/status` writes per-user HKCU verbs (Compress on files and folders; Extract here / Verify archive on `.excmp`); Explorer starts **one process per selected file**, so a named mutex picks the window and the rest hand their file over a validated pipe (`QLocalServer`, message ids dedupe retries). Two reviews, every finding reproduced: a foreign `.excmp` default was overwritten, uninstall removed keys others had added, Extract here overwrote a user's edit (now a fresh `name (2)` folder) | `tests/test_i5_shell_menu.py`, `test_i5_gui_intake.py`; README; ROADMAP I5 |
| **I5b Settings switch** | Add / Remove / Repair on the Settings tab, state line inline (no modal dialog); a review made a half-installed menu say so and gave the button an accessible name that says what it does | `tests/test_i5b_settings_menu.py` |
| **E3 frozen build + installer** | `packaging/`: PyInstaller `--onedir` (window `ExtremeCompressor.exe` and console `excmp.exe` in one folder, never onefile, never UPX), Inno Setup per user. **110 MB folder, 33.8 MB installer first**; a real silent install registered the *window* for the verb and the uninstaller left no file and no key. `PySide6-Essentials` is enough (proved from the wheel's file list). A review found **PAR2 missing from the frozen build** (fixed) | `packaging/README.md`; ROADMAP E3 |
| **B27** | B5's six types timed at Insane, 12 rows on 10 corpora, 0 mismatches: **no change**, the chain stays (docx is the one miss, one corpus). Plus the pin-fallback warning (`find_tools` logs when a hash-pinned tool is replaced by an unverified one) | `docs/benchmarks/2026-11-21-b27-b5-types.md` |
| **B29 docx by content** | a second `.docx` corpus (55 files, 43.8 MB, 73% PNG) ran 1,794 s: chain 2.01x too short, container 0.78x. A PNG-dominant `.docx` (PNG >= half its bytes) is now priced by its counts **at Insane only**; a docx with little PNG, and `.xlsx .pptx .zip .jar .apk`, keep the chain rate. A review caught a JPEG-heavy docx going 3x cheaper (now kept at the chain rate) and that my first version also moved Extreme (fixed, with a test that fails on it) | `tests/test_b29_docx_by_content.py` (14); benchmark doc, last section |
| **B30 four more corpora** | nested3 (122 MB) 1.10x: the nested factor 3.0 stands on a third corpus. A second album (1.77x) and six JPEG EPUBs (1.53x) ran slower than B26's JPEG rate: **a JPEG inside a container is now priced x1.45** (`_ZIP_JPEG_SLOWDOWN`, fitted on three pure-JPEG corpora). A second `.pptx` corpus ran 0.52x of the chain model (the first was 1.64x the other way): `.pptx` is not lifted. A second PNG-heavy container (round 2, quiet) 0.67x: PNG rate unchanged. A slept round 1 was discarded | `tests/test_b30_zip_jpeg_rate.py`; benchmark doc, last section |
| **B28 nested archives** | `zip_nested_bytes`; `_NESTED_FACTOR = 3.0` from two corpora; a zip's members are clamped to the file (a 226-byte `.war` was priced at 26,465 s) | `tests/test_b28_nested_archives.py` (25) |

---

## 2. Findings worth not rediscovering

### This session (2026-11-20/21)

- **Check `slept_s` before trusting a row, and never fit on one.** The harness now times with
  `QueryUnbiasedInterruptTime` and prints `slept_s`; the times stay right through a sleep, but a
  slept row still ran under odd conditions: `war-r1` read 512 s with `slept_s` 24,669, its extract
  277 s against 96 s on round 2, and **round 2 read 300 s**. B28's factor was first fitted to the
  512 (5.3) and a reviewer noticed the test accepted any factor from 2 to 7.9; **two corpora gave
  3.0**. A fit whose test can't fail is a fit nobody checked.
- **The timing batch order matters when time is short.** A 12-row queue was ~6 h; it was
  reordered (`C:\excmp-bench\b27\driver2.py`) so the rows that decide something ran first, and
  nothing starts after a cutoff. The quiet CPU for the suite and a rebuild is part of the plan.
- **B5's types, measured over expected (one row each):** chain xlsx 0.89, pptx 1.64, zip 0.89, jar
  1.48, **docx 2.84 (past its high)**, apk 0.51 (below its low); container model xlsx 0.29, pptx
  1.41, zip 0.83, jar 2.14, docx 0.97, apk 0.58. Neither won on six types; docx, with a second corpus
  (B29: chain 2.01, container 0.78), is now container-priced when PNG-dominant.
- **`.zip`, `.jar` and `.apk` are not reached by B28's nested rule** (`_recode_kind` returns
  nothing for the B5 suffixes), so the nested factor is dormant for them until they are lifted.
- **A silent uninstall with the window open returned 0, deleted the uninstall entry and left every file
  behind** (found by the smoke test's own cleanup, not by a test): Inno's `AppMutex` (the window holds
  `gui.singleinstance.RUNNING_MUTEX`) makes the uninstaller refuse instead. **Always read what a
  "success" left on disk.**
- **A pytest process died on exit (139 / 0xC0000005) with every test passing**: I5's `main()` tests left
  the window and server alive until interpreter exit, after the QApplication, which crashes on the
  offscreen platform (production exits clean on the real one, three runs). `suite_parts.py` prints each
  part's return code: read it, a green dot line is not a pass.
- **The Explorer verbs are HKCU, and tests must never touch it**: every test writes under a
  throwaway registry root; `packaging/smoke_test.py` writes the real keys, so it now refuses to run
  over an existing menu and always uninstalls.
- **`par2` is a namespace package** (`__file__` is None): `Path(par2.__file__)` raises in a frozen
  build. `recovery._exe` looks in `sys._MEIPASS` and `par2.__path__`.
- **Qt traps:** a stray `QCoreApplication.quit()` leaves nested event loops dead until the next
  `exec()` (a fixture drains it); an in-process `QLocalServer` and client in one process never
  deliver, so the intake tests use real subprocesses; `Popen.wait` blocks the event loop; the venv's
  `python.exe` is a launcher, so kill a process tree with `taskkill /F /T`.
- **Windows traps:** PowerShell `-Path` treats `*` as a wildcard (use `reg.exe` or `-LiteralPath`);
  git-bash rewrites `/D...` switches (set `MSYS_NO_PATHCONV=1` for `reg` and `ISCC`); **a literal
  NUL byte in a `.py` makes git call it binary** (write `bytes(n)`); `sed -i` converts CRLF to LF
  (still); Claude Code's low-memory reaper kills background shell loops, **a detached
  `Start-Process` python survived all night**; the classifier blocks a force-push, so branch
  surgery means a new branch and a normal push.
- **The frozen build:** `requirements.txt` is `PySide6-Essentials`; the roadmap's exclude list
  wrongly names QtSvg (icons) and QtNetwork (I5's pipe), a test reads the real imports; the
  excluded modules' DLLs still ship unless dropped (`DROP_FILES`).

### The measurements, and how far to trust them

- **Round 1 of the small corpora was 10x slow** (`nupkg-r1` 313 s against 29 s):
  a runaway `find`, Firefox and a memory squeeze to 0.6 GB. **Self-test is steady
  across rounds (AAB 828/839 s); compress is what contention moves** (AAB 1,891
  against 2,595). The fastest of the rounds is the floor.
- **The AABs are 90% of the fit's deflated bytes**, so 0.385 / 0.360 is the AABs'
  rate; the three small corpora sit 17-23% under their quiet rows. The AABs
  share most of their expanded bytes (two apps, one toolchain): the per-file
  model can't see it.
- **One PNG rate covers a 17x spread** (6x per byte in the ODT, up to 106x in an
  EPUB). A container of large-canvas PNGs will run past its expected; the 4x high
  side held the worst EPUB row (1,020 s).
- **A nested archive (a jar inside an AAR) expands again** (`aar-01` was 0.50 of its `.pcf`, priced about 2x
  low): **fixed by B28**. Three nested corpora now sit inside their ranges, 0.86x-1.16x, even when the same bytes
  carry the chain-priced `.zip` suffix (checked 2026-11-24).
- **"Out of sample" is true only for the PNG rate** (B22's corpora). The 1.7x band
  and the ODT low-end pin in the tests were set after seeing the results.
- **JPEG-in-zip rests on three corpora (B30)**: the first album ran within 16% of B22's JPEG rate, a second
  album 1.77x and six JPEG EPUBs 1.53x over it, so a JPEG in a container is priced x1.45 (a fit on those three,
  two of them ~12 MB; a regression pin, not validation).
- **The self-test (D9) phase from a row's own events is not `extract_s`**: 20%
  longer on the AAB row, within 7% on eight others, 0.65x on `epub-r2`.
  `rows`' `events` have the phase boundary (first `verify` event).

### Machine behaviours that cost hours

- **The machine slept 15.7 h through a row** (Kernel-Power 42 at 19:01, back
  10:40; the contention log has the gap), **the second time** (B22 lost one too).
  `b13_app.py` times with `time.monotonic`, which counts sleep, and its
  `SetThreadExecutionState` does not survive a lid close. **This session's
  monitor script compares the clock between polls and flags a jump over 5 min
  (it never fired: the sleep came before it); do that, and check the event log
  for any absurd row.** A fix is on the list (§3): `QueryUnbiasedInterruptTime`.
- **A killed row's staging survives** (`out\b13app-*`: `m.excmp`, `payload.zpaq`,
  up to hundreds of MB). **A row's harness prints only at the end**, so a killed
  row loses its compress time even when compress had finished (it had, 17 minutes
  before the sleep: `m.excmp`'s mtime gave 698 s, a note not a measurement).
  Regenerable; the owner wants them in the trash folder.
- **A runaway `find` held 13-20% of the CPU for hours, again**: another session's
  (HTML thumbnails), parent gone. **Ask the sessions with `ListAgents` +
  `SendMessage` before stopping a process that isn't yours**; the owner said "ask
  other sessions", and its owner stopped it.
- **Process names in the contention log: "bash" is usually another session's
  hooks.**

### Tool traps

- **`sed -i` on a CRLF file converts it to LF** (Git for Windows' sed), even when
  the pattern matches nothing. A no-op `sed -i` did it to `estimate.py` this
  session: `unix2dos` it back and compare `git diff --stat`. The repo is CRLF;
  write with Edit/Write and `unix2dos` new files.
- **After `unix2dos` or any shell write, the Edit tool wants a fresh Read** of
  the file ("File has not been read yet").
- **`pytest.main(..., plugins=[...])` with a patched constant is a quick mutation
  harness**; the one used here copies `excmp`, `gui` and the test into a temp dir
  and rewrites a line. A mutant that survives is a test to write.
- **Python here: `open()` defaults to cp1252**: pass `encoding="utf-8"` (and
  `python -X utf8`) for any file with emoji, such as the roadmap. `printf` eats
  backslashes; a heredoc halves `\\`; a `python -c` through bash double quotes
  mangles `\'`: write the script to a file.
- **A `grep -c` that finds nothing exits 1.**

### Estimator and GUI facts

- **A rate-relative extra goes negative**: extras are measured against **fixed
  constants** (`_INSANE_BASE_RATE`), and `time_split` takes the own-rated bytes
  out of the chain's term. B26's containers use the same mechanism
  (`_insane_own_seconds`); the bar split test is copied for them.
- **`low` = the self-test in full + compress / 3.2**: the self-test term has no
  spread, so a container whose self-test runs under the model needs its own
  allowance (B26's).
- **zpaqfranz prints one `%` line while compressing**, the scan line; the stage
  ignores it (B23). A skipped stage reports its end.
- **The suggestion text reads Extreme as "strongest"**, so Insane's figures reach
  the table and the bar, not the recommendation sentence.
- **B5's types `.xlsx .pptx .zip .jar .apk` keep the chain rate at Insane** although the probe now fills
  their counts: timed in B27, no model beat it. **`.docx` is the exception (B29): PNG-dominant ones are
  priced by their counts at Insane**; Normal and Extreme are unchanged.

### Still true

- **Insane on pass-through media is not measured** (and its corpora are in the
  trash, §0).
- **When two corpora disagree, weight by bytes**; **route and price by content**,
  not name; **Precomp's cost follows pixels, not bytes**.
- **Contended priors are wrong by a factor**; pin the fastest rows and let the
  range's high side carry contention.
- **`recoded_seconds`, not `RecodeCost`, answers "how long do these files take".**
- **The venv's `python.exe` is a launcher**; untyped ctypes `SetPriorityClass`
  silently fails.
- **Measure the incumbent that fills the slot**, **two corpora**, **render the
  GUI** (it found B23's header defect; the suite never did), **CI's runner is not
  the target**, **check a test asserts the outcome**, **and mutate a new test**
  (this session's four survivors).

---

## 3. What can be picked next (no queued phase)

Recommended order, each one branch and one merge:

1. ~~A second `.docx` corpus~~ **done in B29** (2026-11-23). What is left of it: `.pptx` read again (1.64x
   chain, 1.41x container; JPEG-heavy) and a JPEG-heavy `.docx` corpus, which would let the PNG-share rule
   be replaced by pricing every docx by its counts. `.xlsx` is PNG-light and the container is 3.4x over it.
2. ~~A third nested corpus~~ **done in B30** (1.10x). A `.whl`/`.vsix`/real `.ear` would still be a better test of the
   class-file-archive gap (the 1%-nested jar corpus ran 2.2x over the container model).
3. **Windows 11's top-level menu** needs a signed sparse MSIX, so it waits for E4 (code signing). **E4 signing** is still open
   (SignPath needs the public repo); **E5 auto-update and the icon are done** (2026-11-25). A first real release is the
   next test of E5 end to end: `packaging/RELEASING.md`. A `winget` manifest becomes possible once releases are public.
4. ~~A second JPEG-in-zip corpus and a second PNG-heavy container~~ **done in B30**: the JPEG rate moved (x1.45), the
   PNG rate did not (0.67x). What is left: a JPEG-heavy `.docx`, and why two `.pptx` corpora disagree 2.5-3x.
5. **The estimator's per-file limits** (§4).
6. **Anything the owner asks for.** A rebuilt installer is `packaging\build.cmd` then
   `python packaging\smoke_test.py` (it writes the real Explorer keys and refuses if they exist).

---

## 4. Everything else still open

| item | what |
|---|---|
| **Estimator** | per-file only (near-duplicates, and two apps sharing their expansion, come out under the range); a piped file under 3 MiB is one probe sample, so `low` = `expected`; the store-only overhead estimate misses by a few bytes both ways; the tiny jobs at Insane (20 x 4 KB: 3.7 s expected against runs of 2.2-3.5 s) are inside their range and cost seconds, so no constant is changed; **one PNG rate covers 6-106x** |
| **Calibration** | learns rates only since B19; learning a proper slope needs the probe readings behind each job; `probe_piped_bytes` overstates what was piped when `_plan_that_fits` turns probe piping off (it only skips learning) |
| **Insane's bar** | the creep assumes the plan's chain ran: if a tool is missing or degrades the chain, it creeps a zpaqfranz band that never runs |
| **B26 corpora** | GIF members and stored members of a container are priced at the chain's rate, unmeasured; `.png` is matched by name |
| **B5's 0.55** | a mean plus margin, not a worst file; re-check file by file under B18's rule |
| **Precomp memory** | grows with pixels, not file size (5000² CMYK: 220 MiB; a design job's Precomp reached 791 MB) |
| **I11 leftovers** | a store-only job's bar jumped |
| **Media** | HEIC/WebP: no lossless recompressor; AVI/WMV/FLV/AAC unmeasured |
| **B13** | the owner's *Celeste* FMOD download never arrived |
| **B6** | only with an owner-provided Oodle sample; it also settles `-intense` |
| **D6b, I10** | fuzz targets; settings search / drag-out / jump list |
| **Tools** | SREP unpinned (not used by the engine); the pinned Precomp exists only where it was fetched (per checkout) |
| **B15, D4b, C, H, E4-E5** | too early / elevated session / lossy phase / installer phase / signing and auto-update |
| **I5 pipe squatting** | an automated review of the push noted that the intake pipe/mutex names are per user but guessable (`ExtremeCompressor-intake-v1-<user>`): on a **multi-user machine** another local user could create the pipe first and receive the file *paths* a second launch forwards (paths only, nothing is executed from them; the pipe is `UserAccessOption`, the strict wire validation stands). Not exploitable on the single-user target; fixes if it ever matters: put the user SID in the name, treat a failed `listen()` as fatal, and check the server's owner with `GetNamedPipeServerProcessId` before forwarding |
| **E3 leftovers** | the installer is unsigned (SmartScreen warns); the external tools are not bundled (the downloader fetches them beside the app); `PrivilegesRequired=lowest` means per-user only |
| **I7** | ❌ won't do |

---

## 5. Things not to re-litigate

- **A zip container at Insane is priced by its central-directory counts**
  (B26): deflated members' uncompressed size at 0.385 / 0.360 MB/s, PNG members at
  B22's PNG rate, JPEG members at its JPEG rate x1.45 (B30), the rest at the chain's; **all
  counts 0 keeps the old pricing**; Extreme is untouched; **B5's types keep the
  chain rate** (timed in B27: no model beat it).
- **A header may not claim more than deflate can make** (1032:1), **and a zip's members may not
  occupy more than the zip** (B28); a stored member counts its own bytes.
- **A nested archive member costs `_NESTED_FACTOR = 3.0` plain deflated bytes** (B28, two
  corpora); it reaches `.war .ear .aar .nupkg .whl .vsix` and zips under other names.
- **The Explorer menu is per user (HKCU), a thin launcher, one window via a named mutex**; Extract
  here never overwrites (a collision gets a fresh `name (2)` folder).
- **The frozen build is `--onedir`, never onefile, never UPX; the installer is per-user and
  unsigned.**
- **The self-test split comes from a row's own phase events**, not `extract_s`
  (B26); the totals are the same.
- **The PNG members' self-test may undercut the model by 1.6x** in the low end
  only (`_ZIP_PNG_VERIFY_LOW`).
- **Precomp is pinned and preferred over Program Files** (B25); a pinned tool
  that fails its directory digest is not used, and discovery falls through.
- **Insane prices JPEG (lepton-refused), MP3, GIF and PNG at their own
  rates** (B22, B24).
- **A job has a setup cost: 1 s, 2 s at Insane**; flat in the range, zero for no
  files, not learned by calibration.
- **The extras are signed and measured against fixed constants**, never the
  calibrated chain rate.
- **The fastest row of three is the floor** the Insane rates are fitted to.
- **Calibration skips jobs mostly of recoded plus probe-piped media** (B23).
- **A stage that prints nothing moves the bar by time against the estimate**,
  capped at 90% of its band; **the engine reports a skipped stage's end** (B23).
- **The toggle sits in the first header cell** ("How measured") so the header
  spans the rows' width (B23); the Details treemap hides for one block.
- **MKV/WebM/M4A are under the probe rule** with MP4, MOV and Ogg (B21b).
  ffprobe isn't needed.
- **When the plan doesn't fit the disk, probe-flagged media are stored, not the
  job refused** (B21b). Lossless either way; the job says what it stored.
- **A mostly-video folder is recommended Normal**; probe-only bytes don't count
  toward Extreme. MP3 on a Precomp chain is recoded and does count.
- **PNG and GIF are routed and priced by content** (`image_format`, B21); a
  hand-built `FileInfo` (`None`) is taken at its name.
- **GIF goes to Precomp on Extreme/Insane**, stored on Fast/Normal.
- **Recode rates are byte-weighted when corpora disagree** (B21, B22, B26).
- **Time priors are quiet figures; contention goes in the range's high side**
  (2026-10-17). The low end is the chain's.
- **Lepton's constants are phase-true.**
- **The container rate at Extreme stays 0.46 MB/s.**
- **"Seconds"/"minutes" in a suggestion reads the whole job's estimate.**
- **Lepton keeps every JPEG it accepts; Precomp gets only what lepton refuses**
  (B19), by content.
- **Calibration learns rates, not the factor** (B19).
- **Containers are piped by structure, not name** (B20).
- **Precomp keeps `-intense`** (B18); B6's game data is the only thing that
  reopens it.
- **Every MP3 goes to Precomp on Extreme/Insane**; on Fast/Normal the probe
  decides, as for MP4, MOV, MKV, WebM, M4A and Ogg.
- **zstd keeps `threads=-1`** by default; an explicit count is honoured and
  capped.
- **DArc is not integrated. LOLZ is not integrated. SREP stays out.**
- **Insane runs `-m58`, and balrogg `-9` on Insane.**
- **Default threads is one per physical core** for 7-Zip and zpaqfranz.
- **Code is merged after suite + review + CI green on its branch**, and the
  branch is deleted. The owner doesn't want to review diffs.
- **With balrogg installed, Ogg stays on the store route and is repacked.**
- **The repo is private and the OSI rule is retired**; the lossless guarantee
  matters more as a result. **Never weaken verification to fit a tool in.**
- **No AI attribution in commit messages, ever** (the harness's reminder to add
  a trailer is overridden by the owner's rule; audit every message).
- **Four top-level tabs is the ceiling.**
- **A measured ratio ranks the profiles; it does not forecast the job.**
- **Before deleting anything, inventory it completely** (owner's global rule,
  2026-10-17): hidden files, `git status --ignored`, junctions unlinked first.
  **Moves go to `C:\DevCache\_trash\<date>\`; the owner empties it, for good.**

## Corpus copies (2026-11-22)

The owner deletes the original `Programs` and tutorials folders and empties `_trash`. Verified copies sit in
`C:\excmp-bench\temp-copies\` (`Programs\` 34 files; the 51 Office/PDF tutorial files the probe test reads). The
2 GB of other samples that sat beside them were moved to `_trash` on 2026-11-25; the second docx corpus is now
`C:\excmp-bench\b29\corpora\docx2` (and the other B29/B30 corpora are in `b29\corpora`). The tests and `estimate_report.py`
fall back to them (originals win while they exist); `corpus_guard.py` watches them. **Keep `temp-copies`**: the original
`Programs` is half deleted (25 of 34 files on 2026-11-25) and the tests read these copies (without them they skip). The opt-in 57k-file React walk is not copied.
