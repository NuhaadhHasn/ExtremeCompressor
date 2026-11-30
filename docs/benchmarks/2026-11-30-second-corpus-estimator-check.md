# The estimator on a second Office corpus (2026-11-30)

**Question.** The profile table promises a size and a time range per profile. Do the real jobs land inside them on a corpus the
estimator was not calibrated on? Corpora: `C:\excmp-bench\b29\corpora\docx2` (55 Word files, 41.7 MB) and `pptx2` (14 PowerPoint
files, 71.6 MB). They overlap the earlier Office/PDF set (`docx2` contains its Word files), so they are a second look, not a fully
independent corpus. Machine: Dell Inspiron 15-3567, i5-7200U (2 cores / 4 threads), 15.9 GB, Windows 10, `main` at 0.1.4, one job at a
time with `engine.compress` (so it includes the self-test), script `C:\excmp-bench\b29\score_second_corpus.py`.

## Result

| corpus | profile | estimate (low-high) | real | in range | est. time (low-high) | real | in range |
|---|---|---|---|---|---|---|---|
| docx2 | Fast | 39.8 MB (35.3-40.8) | 39.3 MB | yes | 2 s (1-5) | 12 s | **no** |
| docx2 | Normal | 39.8 MB (39.8-40.8) | 39.2 MB | no (smaller) | 5 s (3-9) | 6 s | yes |
| docx2 | Extreme | 23.0 MB (12.5-40.8) | 26.1 MB | yes | 39 s (17-110) | **414 s** | **no, 3.8x over the high end** |
| pptx2 | Fast | 33.5 MB (12.8-41.8) | 22.6 MB | yes | 6 s (3-11) | 11 s | yes |
| pptx2 | Normal | 32.7 MB (28.5-41.8) | 22.3 MB | no (smaller) | 25 s (14-47) | 17 s | yes |
| pptx2 | Extreme | 24.5 MB (12.6-41.8) | 13.9 MB | yes | 66 s (29-185) | 175 s | yes |
| pptx2 | Insane | 23.5 MB (12.2-41.8) | 13.4 MB | yes | 1,530 s (961-3,350) | 1,284 s | yes |

The docx2 times were measured twice, once while other work was running and once on a quiet machine: Extreme took 374 s and then
414 s, so the miss is not noise. (The other times above are from the first run; pptx2 ran mostly quiet.)

## What it says

- **Sizes are sound.** Seven of seven are inside the range or smaller than its low end; the estimator is conservative for Normal on
  these corpora (the real archive was 17-32% below the estimate's low end on pptx2 and just under it on docx2).
- **Insane on a PowerPoint set lands inside both ranges** (13.4 MB in 21 minutes; the table said 12.2-41.8 MB and 16-56 minutes).
- **Extreme on a Word-heavy set is badly under-estimated in time: about 10x** (414 s against an expected 39 s). The time of an
  Extreme job follows the size of what Precomp WRITES, not of what it reads: docx2 expands 8.9x byte-weighted (about 370 MB for
  41.7 MB in), pptx2 only 2.1x (about 150 MB for 71.6 MB), and the two jobs cost about the same per expanded megabyte
  (414 s / 370 MB = 1.1 s/MB, 175 s / 150 MB = 1.2 s/MB). Where the data barely expands (the PowerPoint set) the existing model is
  right; where it expands a lot (small Word files full of PNGs) it is not.
- `excmp/estimate.py` (around `_CHAIN_RATE_TIME_TYPES`) records that B5 measured `.docx` at Extreme and that "that figure stands";
  this is the first evidence against it, on a corpus of small docx files. It also shows that `.docx` appears in
  `planner._INFLATION_BY_EXT` (20x, a preflight ceiling) while the time model does not use an expansion factor at all.
- Fast on 55 small files took 12 s against an estimate of 2 s (1-5): a per-file cost the Fast time model does not carry at this file
  count (the project measured 8.7 ms a file past the first 24 on the self-test side; the compress side of 55 files plus the analysis
  accounts for the rest). Small, but the range excludes it.

## What was NOT done, and why

The time model was not changed. It is a calibrated model with pinned backtests (B5, B20, B26, B29, B30), and two data points are not a
calibration. The next step, with the project's own protocol (`docs/` quiet measurement notes): measure Extreme time on Word sets of
different expansion (low, mid, high) with medians of three rounds on a quiet machine, then fit seconds per MB of Precomp output
(the planner already estimates the expansion per type), and only then touch the constants with the backtest tests updated in the
same change. Until then the table can promise "about 39 s" for a job that takes 7 minutes when the folder is small Word files.
