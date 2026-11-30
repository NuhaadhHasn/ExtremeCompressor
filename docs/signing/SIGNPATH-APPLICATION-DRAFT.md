# Code signing: application draft for the SignPath Foundation (open-source)

> **Status: DRAFT. Nothing here has been submitted, approved or published.** It is the material the maintainer would use to apply
> for free code signing for open-source projects at https://signpath.org/ (manual review; they may decline). Until an approval
> exists the installer stays **unsigned** and Windows SmartScreen says "unknown publisher"; the app's own updater is unaffected, it
> only installs releases whose `SHA256SUMS` carry the maintainer's Ed25519 signature (`excmp/updater.py`, `docs/` handoff E5).
> **Do not copy the "Code signing policy" section below into the README or the website before an approval exists**: it would
> claim something untrue.

## Why this is worth doing

Windows shows "Windows protected your PC / unknown publisher" for every unsigned installer. Free signing from SignPath Foundation is the
only route found (2026-11-30) that costs nothing for an open-source project: Azure Artifact Signing is about 10 USD a month and for
individuals only in the USA and Canada, a commercial OV/EV certificate is 300-500 USD a year, and the Microsoft Store (free for
individual developers since 2025) would need the app repackaged as MSIX and would replace the in-app updater. A self-signed
certificate does not help: Windows still reports an unknown publisher.

## What SignPath asks for, and where this project stands (from signpath.org/terms, read 2026-11-30)

| Requirement | State |
|---|---|
| OSI-approved licence, no proprietary components, no commercial dual-licensing | **Met.** MIT. Everything the installer carries is open source: 7-Zip (LGPL/BSD), Precomp (Apache-2.0), zpaqfranz (MIT), FLAC (GPL-2.0 / BSD), balrogg (GPL-3.0), par2cmdline-turbo (GPL), PySide6 (LGPL-3.0). The OSI rule is in force: nothing non-OSI is ever bundled (`THIRD-PARTY-NOTICES.md`, `licenses/`). |
| Already released in the form to be signed, documented on a download page | **Met.** https://github.com/NuhaadhHasn/ExtremeCompressor/releases (v0.1.0 on 2026-11-25; v0.1.3 on 2026-11-30). |
| Actively maintained | **Met** (daily commits since 2026-11-25). The project is **days old**: SignPath checks "project reputation and control" without numbers; a young project may be declined and told to reapply. |
| Automated build from the source repository, build scripts and CI config are source | **Met since 2026-11-30:** `.github/workflows/build-installer.yml` builds the installer from the tagged commit on a GitHub-hosted runner with the exact tool versions in `packaging/build-constraints.txt`, runs the smoke test, records the SHA-256. (The SignPath GitHub integration, which submits that artifact for signing, is not set up: it needs the account.) |
| Product name metadata = project name; same product version in every build | **Met since 2026-11-30:** the programs and the installer carry `ProductName=ExtremeCompressor` and the release version, generated from `excmp.__version__` (`packaging/exe_version_info.py`), checked by the smoke test. |
| Manual approval of every release | Possible: the signing step would wait for the maintainer's approval. |
| No malware / unwanted behaviour; system changes announced; uninstaller present | **Met.** Per-user install, no administrator; the Explorer right-click menu is an opt-in task of the installer; a working uninstaller removes every file and registry key (checked by the smoke test). |
| Privacy: any data transfer disclosed | See the statement below. |
| Team with separate Authors, Reviewers, Approvers; MFA for every member | **Gap.** One maintainer. To ask SignPath what they accept for a single-maintainer project (for example: Author = Reviewer = Approver, GitHub account with MFA, every release approved by hand, branch protection on `main`). Turn on MFA and branch protection before applying. |

## Privacy statement (true as of 0.1.3; checked by reading every network call in `excmp/` and `gui/`)

ExtremeCompressor does not collect or send any personal data, usage data or telemetry. It makes network requests only to github.com:
(1) a once-a-day look at this project's releases (GitHub's public API, `User-Agent: ExtremeCompressor-updater/<version>`; it can be
switched off in Settings, and a newer version is installed only if its checksum file carries the maintainer's signature), and (2) when
a person asks for an optional helper program that is not bundled (qpdf), a download of a pinned release from its own GitHub project,
checked against a fixed SHA-256 before use. Everything else runs offline on the PC.

## Draft: the "Code signing policy" section for the README and the download page (use only after an approval)

> ### Code signing policy
> Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).
>
> - **Authors / Reviewers / Approvers:** (names and links to GitHub profiles, as agreed with SignPath)
> - **Privacy:** this program does not transfer any information to other networked systems unless specifically requested by the user or
>   the person installing or operating it. See the privacy statement above.

## Before applying (the maintainer's checklist; things only the maintainer can do)

1. Enable two-factor authentication on the GitHub account and set branch protection on `main`.
2. Decide how to present the team roles for a single maintainer, and ask SignPath if that is acceptable.
3. Wait until the project has more history and users if the first answer is "not yet" (it is allowed to reapply).
4. Apply at https://signpath.org/apply (creating the SignPath account and accepting their terms is the maintainer's act).
5. After approval: connect the GitHub repository (the SignPath GitHub integration), sign `ExtremeCompressor.exe`, `excmp.exe` and the
   installer, add the signing step to `build-installer.yml`, add the policy section above, then release as usual.
