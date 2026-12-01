# Privacy

ExtremeCompressor does not collect or send any personal data, usage data or telemetry. There is no account, no analytics and no
advertising.

## What the program contacts, and when

It makes network requests only to GitHub (`github.com` and `api.github.com`), and only for these two things:

1. **A once-a-day look at this project's releases** (GitHub's public API, `https://api.github.com/repos/NuhaadhHasn/ExtremeCompressor/releases/latest`).
   The request carries a `User-Agent` of `ExtremeCompressor-updater/<version>` and nothing else about you or your files. You can switch
   it off in Settings > Updates. A newer version is installed only if its checksum file carries the maintainer's signature.
2. **When you ask for an optional helper program that is not bundled** (today: qpdf), a download of a pinned release from that program's own
   GitHub project, checked against a fixed SHA-256 before it is used. The programs the installer carries (7-Zip, Precomp, zpaqfranz, FLAC,
   balrogg) are not downloaded at all.

GitHub, like any web server, sees the IP address that makes a request. Their privacy statement applies to that.

## What stays on your PC

Your files, their names and their contents are read and written only on your PC. Settings and a small record of past jobs (used to improve
time estimates) are kept in your user profile (`~\.excmp`) and never leave it. `excmp doctor` and Settings > Copy diagnostics print the
version, Windows build, machine size and helper programs found, with no file names, for you to paste into a bug report if you choose to.

## Third parties

The helper programs listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) are run as separate programs on your PC. None of them is
used to send anything anywhere.

If this ever changes, this page changes first, and the change is in the release notes.
