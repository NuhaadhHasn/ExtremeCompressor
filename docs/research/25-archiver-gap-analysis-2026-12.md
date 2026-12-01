# Archiver gap analysis: PeaZip, 7-Zip (ZS, NanaZip), WinRAR, Bandizip, UniExtract2, Keka, Zipware

Written 2026-12-01 from a read-only web study by a research agent, checked against `docs/USER-GUIDE.md` and `excmp/shellmenu.py`.
Nothing here was reproduced on this machine: treat every row as a lead (see "Not verified"), not a measurement.

Already present, so not listed: smart destination folder, queue and pause, drag-out, selective restore, split, PAR2 recovery, tray and
taskbar progress, shut down when done, Mark-of-the-Web propagation, keyfile, CLI hashing.

## 1. Features users of those tools rely on that we lack

| # | Feature | Who has it | Effort | Value (1-5) |
|---|---|---|---|---|
| 1 | Explorer entries on other archives (zip, 7z, rar, tar.*); today only `.excmp` gets Extract here / Verify | all | S-M | 5 |
| 2 | Opt-in file associations for common archive types | 7-Zip, PeaZip, WinRAR, Bandizip | S | 4 |
| 3 | Test a foreign archive (`7z t`); "Check without restoring" is grey for them | 7-Zip, PeaZip, WinRAR, Bandizip | S | 4 |
| 4 | Password on .7z/.zip output (AES-256) | 7-Zip, Bandizip, Keka, Zipware | S-M | 4 |
| 5 | Convert and Repair in the window (CLI-only today) | PeaZip, WinRAR, Zipware | M | 4 |
| 6 | Add recovery records to an existing archive (the guide says "cannot be added later") | WinRAR | S | 3 |
| 7 | Filter/search in "What's inside" | WinRAR Find files, PeaZip | S | 3 |
| 8 | Open one file from the list without restoring | PeaZip, Bandizip, 7-Zip | M | 3 |
| 9 | Speed (MB/s), bytes done, notification after a restore | all | S | 3 |
| 10 | Encoding choice for old non-Unicode zip names | Bandizip | S-M | 3 |
| 11 | Self-extracting .exe | 7-Zip, WinRAR, PeaZip, Bandizip, Zipware | M (.7z), L (.excmp) | 3 |
| 12 | Exclude patterns when adding a folder (the guide says "no filter") | 7-Zip, WinRAR | M | 3 |
| 13 | Windows 11 top-level menu | NanaZip (MSIX), WinRAR | L | 3 |
| 14 | SHA-256 from Explorer | 7-Zip "CRC SHA", Zipware, PeaZip | S | 2 |
| 15 | Unpack installers and game archives | UniExtract2 (50+ extractors, GPL-2, some non-commercial) | L | 2 |
| 16 | Edit files inside an archive; delete originals after archiving | 7-Zip, WinRAR, PeaZip, Bandizip | L / S | 1 |
| 17 | Comment, lock, benchmark, password manager | WinRAR; Bandizip (paid); PeaZip | S | 1 |

## 2. Explorer conventions worth copying

- **One cascaded parent.** 7-Zip has a "Cascaded context menu" option and a tick box per entry; WinRAR on Windows 11 shows one cascaded
  submenu. Build one "ExtremeCompressor" parent with children per archive extension, per user.
- **The trio** (Bandizip's wording is clearest): *Extract here* (straight into the archive's folder), *Extract to "name\"* (new folder
  named after the archive), *Extract...* (open the Restore tab with the archive filled in).
- **Smart variant** (Bandizip rule): one file, or everything under one top folder, goes into the current folder; anything else gets a
  new folder named after the archive, then "name (2)", "(3)".
- **Test**: 7-Zip's "Test archive". For `.excmp` run Verify; for others run `7z t` and report "error check passed", never "verified"
  (a foreign archive has no SHA-256 ledger).
- **Open as archive**: PeaZip forces any file (exe, docx, apk, iso) open as an archive; it lands on Restore with "What's inside" open.
- **Double-click**: every tool opens the listing, none extracts. Keep that.
- **Associations**: per extension, per user, opt-in, never taking another program's choice.
- **Multi-select**: each archive to its own folder, queued.
- **Windows 11**: NanaZip gets the top-level menu through MSIX; PeaZip ships `.reg` scripts for a mini-menu.

## 3. UI/UX ideas

Fit "plain words, no modal dialogs": MB/s and "1.2 of 4.0 GB" on the Activity row; a filter box above "What's inside"; double-click a
row to open a checked temporary copy (never written back); an encoding drop-down on the Restore tab shown only for zips with non-Unicode
names; Convert and Repair buttons on the Restore tab; a quick "Add to name.7z" that reuses the last settings.

Skip: WinRAR's wizard (modal; profiles plus Advanced already cover it), two-panel file manager, in-place editing, password manager,
benchmark, antivirus scan. A comment only makes sense inside the verified manifest.

## 4. Formats

- **Open**: the bundled 7-Zip covers 7z, zip, tar, gz, bz2, xz, zst, cab. rar, iso, msi, wim, lzh, arj, dmg, vhd need the user's full
  7-Zip. 7-Zip's RAR code carries the unRAR restriction, so it stays un-bundled under the OSI rule. lz4, br, lz5 need 7-Zip ZS; ace needs a
  separate plugin. Skip both.
- **Create**: have .excmp, .7z, .zip (no password), split. Expected: zip and 7z with AES-256 (7z with encrypted names), tar.gz / tar.xz /
  tar.zst, SFX .exe. Not expected: rar (PeaZip needs WinRAR installed), iso.

## 5. Recommended order

1. Cascaded Explorer submenu with the trio and Test for every archive type the found 7-Zip opens (in progress, branch `explorer-menu`).
2. Opt-in associations for zip/7z/rar/tar.*/gz/xz/zst/iso/cab that open the listing.
3. Enable Test for foreign archives, worded as an error check.
4. Passwords on .7z/.zip output through 7-Zip's AES-256.
5. Convert, Repair and "add recovery records later" in the window (PAR2 files sit beside the archive, so it stays untouched).
6. Filter box, open-one-file, speed/bytes display.
7. Encoding drop-down for legacy zips (it changes names on a restore that is unverified anyway; say so).
8. SFX for .7z output, then the Windows 11 top-level menu once the app is signed (an unsigned SFX triggers SmartScreen and carries no
   fingerprint list).

**Conflicts with the product rule** ("lossless is a hard guarantee; inputs are never modified"): "delete originals after archiving" and
editing files inside an archive. Do not build editing. Preview must be read-only. (The owner has approved an opt-in Recycle-Bin of
originals after a verified archive: that one needs its own design note that says it relaxes "inputs never modified".)

## Not verified

- 7-Zip's exact labels "Extract Here", "Extract to <Folder>\", "Add to <name>.7z", "Compress and email": the official help mirror
  confirmed only Open, "Extract files...", "Test archive" and "Add to archive...". "CRC SHA" is third-party sourced.
- PeaZip's exact Explorer labels and its smart-folder rule; its context-menu pages returned 404.
- Bandizip's "Preview archive" entry (third-party only). WinRAR's wizard, SFX, comment and repair details come from changelogs and help
  mirrors, not the current help file. Ark: docs returned 404, not studied.
- The cascaded-menu and default-app registry mechanics, the Windows 11 signing requirement and the unRAR licence text are from memory.
- Whether Explorer "Extract here" handles several selected `.excmp` files. Effort ratings are estimates.

## Sources

peazip.github.io (screenshots-peazip-3, peazip-64bit, peazip-help); 7-zip.org; 7-zip.opensource.jp/chm/fm/options.htm and
/plugins/7-zip/index.htm; github.com/mcmilk/7-Zip-zstd; github.com/M2Team/NanaZip; rarlab.com/rarnew.htm; win-rar.com/recovery-record.html;
techshelps.github.io/WinRAR/html/HELPInfoOptions.htm; en.bandisoft.com/bandizip (+ help/how-to-unzip, help/auto_dest);
github.com/Bioruebe/UniExtract2; keka.io; zipware.org.
