# Where the work stands

Hand-off between sessions and machines (D-13). Read this first; update it whenever work stops mid-task;
delete an entry when its branch is merged. `docs/PLAN.md` stays the source of truth for what is done.

Last updated: 2026-12-24, about 14:25 UTC (09:25 local). **LitePack 0.0.4 is public**, the latest release (<https://github.com/Charon89/litepack/releases/tag/v0.0.4>, published 2026-12-24 14:17 UTC at the owner's word; #196, `9c9523e`). 0.0.3 (D-188), 0.0.2 (D-187, the first) came before it.
- **0.0.4's release run** is 51592290647, on the tag `v0.0.4` at `9c9523e`: the owner approved the `release` deployment, and all fifteen jobs passed the first time, the quiet uninstall command checked on x64 and ARM64. The draft's eight files matched `SHA256SUMS` and their attestations, all twenty programs carried a valid, time-stamped signature, and the signed `lpk` packed and extracted 61 files bit for bit and opened a BZip2 and a Deflate64 7z. `updater-sign.py verify 0.0.4` passed on the draft and on the public release, whose files, downloaded without a login, equal the checked ones. An installed earlier version updating itself to 0.0.4 has not been watched on a real PC.
- **The site's top links and themes are fixed** (D-195, `356f532`, live at the owner's word): the owner found that the links of the new front page did nothing and that the themes barely changed it. Clicked on the live site in Chrome: all six links open; each of the five themes has its own look.
- **0.0.3's release run** is 51268760929. Its `verify x64` failed once on a settings file of Windows' account broker (R416, D-191); the failed job was rerun with the check unchanged, and all fifteen jobs passed. `updater-sign.py verify 0.0.3` passed on the draft and on the public release, and the public files, downloaded without a login, match `SHA256SUMS`. An installed 0.0.2 updating itself to 0.0.3 has not been watched on a real PC.
- **Also in 0.0.4:** #194 (`d324854`): 7z packed with BZip2, zstd or Deflate64 opens and a long coder chain no longer ends the worker (D-189), `check`/`repair` without the password report a damaged index (D-190), and the site's front page and download page (E9-2, live at <https://charon89.github.io/litepack/>). Main's Release checks run 51503859513 shows as cancelled: a duplicate of the pull request's on the same tree.
- **The site's redesign is live** (#195, `a172dde`, at the owner's word of 2026-12-24): the front page and the download page (<https://charon89.github.io/litepack/download.html>), whose links name the release's six files. After each final release, `scripts/after-release.py <version>` writes them, winget's manifests and `packaging/release.json` (D-192, RELEASING.md step 10). The same pull request corrected two stale sentences: the privacy page said no build checks for updates yet, and the security page said RAR is refused. Checked live: 49 links and files answer 200 and the downloads have the recorded sizes.
- **winget: 0.0.3 is submitted** at the owner's word of 2026-12-24: <https://github.com/microsoft/winget-pkgs/pull/515955>, from the fork `Charon89/winget-pkgs` (D-193). The owner accepted Microsoft's Contributor License Agreement at 05:17 UTC (`license/cla` is green). All of Microsoft's checks passed on 2026-12-24; it waits for a moderator's approval. `winget install` was tried on clean x64 and ARM64 runners and works. `winget uninstall` opens the uninstaller's window (0.0.3 registers no quiet command); fixed in 0.0.4 (D-193). `packaging/winget/` now holds 0.0.4's manifests (validated); a pull request for 0.0.4 is not sent: it waits for the owner's word.
- **Main's CI is green** on `a172dde` (run 51513648661, 13 jobs). The run before it, 51503859578, was red in `gui-e2e` only: on a cold first start the About test pressed the gear before the page had connected it. #195 makes the tests wait for the gear's tooltip. 0.0.4 fixes the same moment in the app (D-194).
- **Main's CI run of 0.0.4's merge** (51535277404 on `9c9523e`) passed, 13 jobs. The site fix and the download page went to main with `[skip ci]`, checked by docs.yml, which was dispatched. **Next, each at the owner's word:** winget's pull request for 0.0.4 (RELEASING.md step 10), best after a moderator has accepted 0.0.3.
- **Found, not fixed:** the accessibility test's guard for untranslated text (D-188) does not open the empty start window or the create progress view; an update from 0.0.2 with a folder the user chose is untested; an index copy, so that damage at an archive's end can be repaired, is a later format revision (D-190). Report the `EmptyFile` bug to `sevenz-rust2` (0.23 here, 0.30 is current); export tests over trees with many directories.
- **On main's `d8faf17`,** the runs Release 51268728531 and Release checks 51268728444 show as cancelled: duplicates of the tag's run and the pull request's, stopped to save minutes. A private draft of `v0.0.2-rc.1` remains on GitHub (harmless; the owner may delete it).
- **The README and the site's front page** share the pictures in `book/src/images/`; `scripts/front-page-numbers.py` writes the charts and the table from the committed report (`--check` compares, run by docs.yml).
- **For the owner:** hand checks on clean Windows 10 and 11 (E7-10, E5-10, E6-7), the export note's seven points, the final icon, winget and the Store (E7-9).
- The updater key's secret half and password are the owner's alone (D-187); every final release needs `scripts/updater-sign.py sign`.

Session of 2026-12-20, earlier:
Notes of 2026-12-20, about 18:45 UTC (13:45 local). **Session of 2026-12-20** (overnight with the owner's go; in the morning the owner said "Do whatever has to be done"). Briefs, reviews and the signing setup's identifiers are in `target/acceptance/handoff-2026-12-20/` on Megatron.
- **Merged:** #178, the December RustSec advisories and the fuzz symbolizer step (D-175, `ee4cae8`); #180, the panic cleanup (D-177, `ef47935`; #57 and #59 closed as superseded); #179, E9-5 part 1, the user guide and a help control in every dialog (D-178, `84c3d6d`; E9-5 stays open for E5-10's screenshots). #182, the updater's lost error string (D-179, `b4eb75c`). #181, E7-3 part 1, the signer and the verifier (D-180, `ce95209`). #183, the history dialog's Rollback button (D-181, `d5cbe85`). #184, E7-3 part 2a, rehearsal signing verified in `assemble` (D-182, `b6a4d53`). E8-1 is done (D-174).
- **Signing (D-176):** the owner's existing Artifact Signing validation is LitePack's identity; `litepack-test` profile, the two Entra apps and the `release`/`rehearsal` environments with secrets exist. `litepack-rehearsal` has its federated credential (environment `rehearsal`) and the signer role on `litepack-test` only. A rehearsal on `task/e7-3b` (run 50599168216) signed `lpk.exe` with the test certificate: subject CN `Dmytro Andriushchenko(TEST ONLY)`, issuer `Microsoft Developer ID Test CS EOC CA 01`, root `Microsoft Identity Verification TEST ONLY Root Certificate Authority 2020` (SHA-256 `41c1fd9b83c54731c84375c07ec2585b61d032961d9c578c1784fca0e3c59f6e`). `release`'s credential and role come only after E7-3's hardening is reviewed and merged.
- **In flight:** nothing. **Merged since the morning:** #185 (E7-1's export note and Accounts, D-183), #186 and #188 (residue allowances R413 to R415, D-184), #187 (E7-3 part 2b-1, D-186). The owner limited GitHub Actions minutes (CLAUDE.md): controller docs commits carry `[skip ci]`; the fuzz runs every sixth day at 600 s per target (D-185). **Next for E7-3:** part 2b-2 (the `v*` tag trigger in the `release` environment, the draft release, the attestations, with E7-2's part 2, E8-6 and E8-8, and D-186's N1 to N4), then `release`'s federated credential and signer role, then a test tag that the owner approves in the environment.
- **Rehearsal artifacts:** the seven `installers` artifacts of the rehearsals before #184's fix (runs 50593963025 to 50614098519), which held the signing account's identifiers unmasked, were deleted on 2026-12-20 at the owner's go; the remaining artifacts of two of those runs were downloaded and searched: neither the account name nor the endpoint URL is in them.
- **The weekly speed run** refused every scheduled week since W46, 2026-12-20 included (injected input; once CPU 27%); no build was measured.

Previous session (2026-11-05 into 2026-11-15): nothing was in flight at its end; its notes follow.
**The night of 2026-11-07/08 (owner-approved):**
- **Merged:** the README front page (D-156, #163), three hardening follow-ups (D-157, #164), the weekly script's worker step (D-158, #165) and E7-8 part 1 (D-159, #162).
  - E7-8 is done (D-171): part 2's notices finder landed with E7-2 part 1c; the check of `nsis_tauri_utils`' crates (R272, D-163) and the pin scripts' download limit (R287, D-162) landed earlier.
- **E8-3 is done (D-167):** week 2026-W46's `bench/results/2026-11-15-megatron` (build `77b4bf1`, commit `ff18a11`) compared with W45's `2026-11-08-megatron`: OVER on `lpk/store`'s extract alone, read as the machine (the commit's note). Both weeks were started by hand through WMI (`target/acceptance/e8-3-manual-launch.ps1`), since the launcher's idle check cannot pass on Megatron (open points); the next scheduled week is Sunday 2026-11-22 (W47).
- **Two findings about Megatron for the owner**, in the open points: injected input keeps the scheduled weekly runs from starting, and Alienware Command Center's WMI queries put idle CPU close to the run's limit.
- The rulings are R275 to R287, in `ledger-2026-11-08-e8-3-w45.md` and `ledger-2026-11-08-e7-8.md` in the hand-off folder.

E9-7 is done (D-155, #161, `4a6e9cc`): `SECURITY.md` (GitHub private vulnerability reporting, best effort) and the security and privacy pages are published, with the owner's approval of the text. E9-6 (D-154, #160), E9-8 (D-153, #159), E9-4 (D-152, #158) and E9-3 (D-151, #157) are done; of E9, only E9-2 (needs E7's signed release) and E9-5 (needs E5-10's screenshots, done by hand) remain. E8-3 part 1 is done (D-150, #156). The weekly speed run is registered on Megatron as `\LitePack\E8-3 weekly speed` (Sunday 03:00, fallback Monday 03:00). Its status log and ledger are `target/acceptance/e8-3-weekly-status.log` and `e8-3-weekly-ledger.log` there. Its first compare, week 2026-W46 against W45, is done (D-167, above). A session commits each week's directory with its compare log and reads each OVER row against the 7z control (`docs/notes/e8-3-design.md`). E4-4 is done (D-149, #155). E8-1 counts its thirty fuzz nights from 2026-10-28; the thirtieth would be 2026-11-26. **Next:** nothing without the owner: E7-2's part 2 (signing, the environments, the draft release, the tag trigger) needs E7-1 and E7-3, and E8-8's dry run needs a tag. The owner has yet to read the privacy page's E7-7 additions (D-164 (9): the update's installer download, the once-a-day check, the local crash note); D-170 approved only the R364 sentence. The rest needs the owner or a human step: E7-1 to E7-4 (the owner's answers below), E5-10 and E6-7 by hand, E8-4 (the owner's real files), E8-9's re-pin decision, and the E8-3 weekly reads; E8-6 and E8-8 follow E7-2, and E6-3 follows E7-1 and E7-3. Briefs, reports, review verdicts, the ledgers and the merge scripts are in `target/acceptance/handoff-2026-11-05/` (this session; the files of its part from 2026-11-11 in `session-2026-11-11/`) and `handoff-2026-10-30/` on Megatron.
The owner asked on 2026-10-16 for the work to continue; this file is kept current as each task lands.

**Where Phase 1 stands.** Epic E1 is complete (the format frozen at v1, revision 1.1 added for the JPEG peel; on
2026-10-16 E1-15 wrote the Reed-Solomon code out in section 13, proven by an independent repair in `lpk-check`, and
a forgotten second-reading commit of 2026-10-04 was landed — both text only, D-62). Of
E2's twenty-two tasks, done and on `main`: E2-1 ingest, E2-2 classifier and gate, E2-3 Fast tier, E2-4 pipeline
and the `lpk` tool with the pooled report, E2-5 JPEG peel (with the independent decoder passing all eighteen
vectors), E2-6 Balanced tier, E2-7 chunk dedup, E2-8 file ordering (negative result), E2-19 the extraction engine
(decisions D-44 to D-55), and from 2026-10-13: E2-13 recovery records and E2-14 the journal (a negative result on
its size clause, D-59) with the format's records-in-appends change they needed (D-56, PR #46), and E2-12
encryption (D-57; the sealed row measured on `small`, `bench/reports/phase1-2026-10-13-small-seal.md`: the same
size as the plain row on every class, a fixed key-derivation cost per archive, a higher working set noted for
E2-20). `cargo deny` is green again after the `ruzstd` advisory bump (PR #45). E2-4b (parallel block encoding,
D-60) is done: the Fast tier compresses `small`'s multi-block classes near the store path's rate
(`phase1-2026-10-14-small-threads.md`) and the Balanced tier about three times faster on `vm-image` of `full`
with four blocks in flight (`phase1-2026-10-14-full-vm-image-threads.md`), archive sizes equal, at a working set
of several GiB for Balanced — the first input of E2-20.
E0-1 is measured on `nodejs/node` and waits for the owner (below). Every `lpk` number
lives in `bench/reports/phase1-2026-10-04-*.md` with its results directory; the latest overall `small` picture is
`phase1-2026-10-04-small-extract.md`: the JPEG classes about 77% of their bytes against 94–97% for every incumbent;
Balanced at or within a few tenths of a percent of 7-Zip Ultra on the text classes, behind on installed software
and source trees; `lpk/fast` extracting faster than 7-Zip `-mx5` on every class but the JPEG ones; compression
was single-threaded then and is parallel since E2-4b. Since 2026-10-17: E2-20 (memory budgets on both sides,
D-67), E2-11 and E2-10 (the Deflate peel through format revision 1.2, D-68 to D-71) and E2-21 (the full corpus
round-trips with 0 mismatches, D-72) are done; E2-15's gate opened (D-73) and BWT ships through a revision 1.3.
Open in E2: E2-15's shipping, E2-16, E2-17, E2-22, and E2-9 (the owner's). E3 is adopted into PLAN from
`docs/notes/phase1-e3-e9-breakdown.md`, which also drafts E4 to E9 and lists the decisions each epic needs;
E3-8 is done (D-75, PR #77).

**How to resume (in this order).**
1. `git pull --ff-only`; read this file and `docs/PLAN.md`'s Phase 1 list.
2. Revision 1.3 is final (D-78 (8)), the Balanced tier writes it (D-81) and E2-15 is done (D-82). **Open:** the
   one failed round trip of 2026-10-20 (`lpk/balanced/office-pdf`, two files different; 52 later round trips
   clean, 40 of them a stress loop at 24 threads). The runner now keeps a failed verification's archive and
   tree and records each difference's kind (D-86, PR #90), so the next occurrence is diagnosable; no cause yet.
   `png-filter` would be revision 1.4 if the owner accepts E2-16's margin (below). E2-17 closed (D-76).
3. E2-22 is done (D-85). The `lpk` rows (`bench/results/2026-10-20-megatron-2`) and the single-run G3 row
   (`2026-10-21-megatron`) are committed with the report. The report's gate table comes from `lpk-bench report`'s
   Phase 1 form (PR #89: measured `lpk` rows; G3 names each row's run). The owner's rulings are D-89 (G2: E2-9 and the ordering; G3 and G4: engine
   rounds, then the class re-measured); a re-measurement after any engine change is one detached run of `lpk` on `full` plus the
   same-run G3 script (`target/acceptance/e2-22-lpk-full.sh`, `e2-22-g3.sh`), pooled with the committed
   incumbents' baseline. A measurement needs the machine idle: no agent builds or tests while it runs.
4. E3: every task but E3-9 done (D-75, D-77, D-79, D-80, D-84, D-87, D-90). **Next: the D-89 work in PLAN's
   order** — E2-23 done (D-92), E2-24 (in flight or next; brief in the session's scratchpad), E0-2
   done (D-91: G2 114.4% of 7-Zip Ultra, the delta route's estimate 99.8%; the tar-based rows wait for
   E2-23), E2-9 (design `docs/notes/e2-9-design.md` merged and amended by D-91; its probe is task A), E2-25,
   E2-16 (revision 1.4), E3-9, LIC-2; then E4–E9 as adopted in PLAN. E2-9's deltas pair versions by path and
   name (no similarity sketch).
   Housekeeping found on the way: the ignored corpus tests (`fast_corpus`, `store_path_corpus`,
   `deflate_pinned_corpus`) were stale on `main` for decided reasons and are re-pinned (D-88); run them by
   hand with an absolute `LPK_CORPUS` (a test's working directory is its crate's). E3-6's export tests
   compared mtimes with the live tree and flaked on NTFS (a directory's last-write time moves after the
   walk); they compare with the archive's entries now (PR #92, `a424845`). E3-3's progress line deadlocked
   when stderr was a terminal (`main` held the stderr lock across the run while the engine's threads wrote
   the line; found by the Linux pseudo-terminal test): `main` passes the unlocked handles now, and a pty test
   pins it.
5. The method: implementer in a worktree from a brief with exact values → read-only review → fix rounds with
   recorded rulings → a `D-NN` → PLAN tick with evidence → PR → CI green → `main` fast-forwarded (merge `main`
   into the branch first; squash only when a branch commit message carries figures). Learned on 2026-10-13: the
   harness gives every subagent its own worktree `.claude/worktrees/agent-<id>` on a branch `worktree-agent-<id>`
   cut from `main`, whatever worktree the dispatch names — an implementer continuing a task branch must first
   `git merge --ff-only <task branch>` (so keep the task branch a descendant of `main`), and the orchestrator
   merges the agent branch into the task branch afterwards; implementers and reviewers still stop at their turn
   limits on tasks of this size and are resumed with a short step list.
   While a measurement runs on the measuring machine, no agent builds, tests or runs anything there: the Agent
   tool's `isolation: remote` ran as a local worktree agent on 2026-10-17 without an error, so it is no
   protection. Read-only agents (designs, static reviews told not to run cargo) are fine; GitHub CI builds and
   tests pushed branches.

**Open for the owner (the 2026-10-22 answers are D-89; what remains):**
- **RAR in the sandbox (E4, new on 2026-10-25).** libarchive 3.8.11, which E4-4 ships (D-149), cannot read encrypted
  RAR (RAR4 and RAR5), solid RAR4, RAR5 with dictionaries above 64 MiB, RAR 1.5/2.x archives, or filters inside
  PPMd streams; E4-4 names each of these as an error (`docs/FORMATS.md`). The alternative is RARLAB's unRAR library inside the AppContainer
  worker: its licence allows extraction-only use without charge (also in a closed product) but is not on the
  allow-list, and D-89 said no unRAR. Say whether to allow unRAR for extraction in the sandbox, or to keep
  these as named gaps.
- **G2's threshold on this set (D-91).** On the re-pinned class the first version alone costs 85% of 7-Zip
  Ultra's total and a delta's per-version increment is 78% of the incumbent's (the probe's rows), so no delta
  stage halves the archive against an incumbent that sorts a file's versions together or compresses solid;
  E2-9's probe on `full` then found the patch no better than the ordering (D-102), and the measured row is
  110.40% of 7-Zip Ultra with the ordering on (D-104). Say whether G2 stays a FAIL with its
  margin (the default, D-89 (1)) or is restated (for example against the best non-solid incumbent, where
  `lpk/balanced` at 5.4% of the class against WinRAR `m3`'s 23.5% already passes 2×) — a gate change is yours.
- **Deltas for appended generations (E2-9, new on 2026-10-25; D-102 (3)).** In a new archive the ordering
  beats the patch, but an appended generation cannot be ordered next to the earlier one, and there the probe
  estimates `node-v2` appended at 12.2 MB with patches against 16.8 MB without, and `node-v3` at 0.41 MB
  against 2.65 MB (estimates, not measured archives). Say whether to build the delta writer for `lpk append`
  only (E2-9's tasks B–D: revision 1.5, the writer, the reader and `lpk-check`), an incremental-backup feature.
- **Re-pin a changed corpus source (E8-9, new on 2026-10-26).** Project Gutenberg changed `1497-0.txt`, so a clean machine's `corpus build --profile small` no longer matches `corpus.lock` (this PC builds from its download cache). Re-pinning changes the `text-prose` class; the alternative is keeping the old file from a stable mirror. A corpus change is yours.
- **The size gate's sensitivity (E8-2, new on 2026-10-26).** The 1% limit per row is PLAN's; on the red run, lowering the Balanced preset from 9e to 1 moved only 3 of 12 Balanced rows past 1%. Say whether to keep it or to add a per-class or tighter limit (a gate change is yours).
- **E7's questions (new on 2026-10-28; `docs/notes/e7-design.md` §10, each with sources, costs and a
  recommendation):** the publisher's legal name and product name (a company first if the Pro edition is to be
  sold, Store policy 10.14), the certificate route (Artifact Signing, available to individuals in the US or Canada,
  or OV), the update default, paid accounts, CPL-1.0 for the NSIS stub (proposed: no), where the updater key
  signs (proposed: offline on removable media), the GitHub and Entra settings to apply, and optionally the
  settings folder. Starting the identity validation early shortens E7-1.
- **The publisher's legal name and the product name** for the code-signing certificate (E7-1: a certificate
  in the publisher's name, Azure Artifact Signing or an OV certificate, since a later version may be closed,
  D-89 (6)). Identity validation takes weeks; the earlier the better.
- **US 9,798,731** (`docs/LICENSING.md`): E2-9's deltas pair a file's versions by path and name, with no
  similarity sketch, so as far as this session can read it the claimed method is not practised; counsel's
  reading is still the owner's to get if sketch-based clustering (E2-8, D-55) is ever wanted back.
- **zpaqfranz's rows: approved by the owner on 2026-11-03** (`measure-2026-10-30-night.sh zpaq`, through WMI, several
  hours on an idle machine); not started that night, since work had to stop at 23:59 local.
- **E9-1's site: approved by the owner on 2026-11-03** (GitHub Pages and the publication). The controller enabled
  Pages that night (build type GitHub Actions, `https://charon89.github.io/litepack/`, HTTPS enforced); the book
  is published once E9-1's workflow deploys from `main`.
- **Idle time for the measurements:** E0-1's rebuild and re-measurement (about three hours), E3-9, and every
  re-measurement after an engine change need the machine to itself; say when it can sit idle, or they run
  detached overnight as before, announced in this file.
- Optional, nothing waits: E2-17's extra corpus class (D-76); the `bsc`/`hdiffz` probe baselines; the antivirus
  setting during measurements; the corpus gaps in the P0-2 notes; WinZip and PowerArchiver (unmeasured, the D-07
  fallback wording stands); the method document's "xEnc3" (marked unusable in `docs/LICENSING.md`); the IJG
  licence option (D-18); the bundled xz fast paths. Revision 1.3's coder fold is closed by 1.3 being final.

## Summary
- **P0-1, P0-2, P0-3, P0-4, P0-6 done** and on `main` (PRs #2, #3, #4, #5 merged; every box ticked with evidence in PLAN; decisions D-19 to D-26).
  - P0-3's second acceptance pair (`bench/results/2026-10-03-megatron`, `-megatron-2`) met the round-trip and schema clauses twice over; the owner took the 3% clause as met in substance (D-24: 23 of 28 totals within 3%, the five others caused by the machine's clock and by single stalled sub-second repeats, not by the loop).
  - P0-4's official `small` probe run is `bench/results/2026-10-03-megatron-3`.
  - P0-6 cut `deny.toml` to what the tree needs (D-25) and fixed the LGPL boundary (D-26).
- **P0-5** (report, verdict): done. Official report `bench/reports/phase0-2026-10-03.md` (full profile; baseline `bench/results/2026-10-03-megatron-4`, probes `-megatron-5`, build `78bc960`): G1 PASS (83.6% of the best incumbent, 81.0% of 7-Zip Ultra on the photo/document classes combined), G4 PASS (zstd/3 extraction above 7-Zip `-mx5` on all three mixes), G2 and G3 FAIL as written — on their definitions, not the method (the versioned class fits inside one dictionary window; a read-plus-write proxy against a read-only rate). The owner recorded **D-08 GO** and **D-27** (G2 on a versioned set larger than the incumbents' windows, to be added to the corpus; G3 as the store path at ≥ 80% of the `store` control). The arithmetic of the report was recomputed in full by a read-only review (`docs/notes/phase0-verdict-review.md`, no mismatch).
- Two things the trial reports on `small` (both pairs) showed need the owner's reading before D-08: gate G2 (versioned backup, 2× smaller) fails because the incumbents already remove the cross-version redundancy inside solid archives (the estimate sits around 110% of zpaqfranz m5 on `small`), and gate G3 (video store speed) as proxied compares a cache-warm store pass with an uncached raw read (23% on `small`'s 66 MB video class). Neither is a measurement error; both are questions of what the gate should mean, to be answered in D-08 or by amending D-07 (a gate change is the owner's).

## Branches in flight
- Follow-ups noted in the D-entries, for the tasks named: E7-5 part 2 — the sparse package in `identity\`, with E6-3 and E7-3's certificate (D-163); the profile-removal button of design §5 is in the About box (R299, D-166). The check of `nsis_tauri_utils`' crates is done (R272, D-163), and the WebView2 loader's licence text is pinned and in the notices (D-159). The E6-5 follow-ups (`export --force`, the foreign archive reopened by path) and the 404 directive check are done (D-157).
- Not this session's: PRs #57 and #59 (`claude/*` branches of another session, 2026-10-17), left as they are; old merged `task/e2-10-*`, `task/e2-15-probe`, `task/e2-20-*` and `task/e2-22-lpk-rows` branches remain on `origin`.

## How to resume

### Phase 1 — how it runs
See "How to resume" above. Parked items, to pick up in the tasks named:
- From Phase 0: the G3 "gate cost … share of the raw read rate" lines of the report use the probe's whole-corpus gate rates (information lines only); two `preflate-rs` 0.7.6 panics on PDF streams, caught and counted by the probe — containment and fuzzing item for E2-10; WinZip and PowerArchiver unmeasured (the D-07 fallback wording stands); `bsc`/`hdiffz` not installed.
- From E2-1 (low; the excluded non-UTF-8 dot-name on Unix is fixed, D-165): the per-file identity open on Windows costs on many-small-files trees; the Unix-only ingest tests run on CI only.
- From E2-5: the `decode_memory` fixed term of `jpeg-reconstruct` is an allowance, not measured (E2-20); the Lepton stream bytes depend on the zlib backend (vector checked structurally under another backend, byte-identically in CI).
- From E2-6: `text-prose` and `office-pdf` a tenth or two of a percent above 7-Zip Ultra (the coder); `source-git` and `software-installed` behind (ordering gave nothing on `small`; BCJ waits for a format revision).
- From E2-19: opening relative to a verified directory handle is the stronger parent-chain rule (E3/E6), which the directory pass now follows on Windows (D-165); flags and created directories' times and attributes are restored (D-165), and the GUI shows the count of directories it could not set (D-169); the writer thread count is unmeasured on `full` and on HDDs.
- From E2-12: the passwords and keyfiles are wiped on every path (D-80, D-165); `lpk-decode` and `lpk-check` refuse an unneeded `--keyfile`, as `lpk` does (D-169).
- From the records change (D-56): the append constructors require `R: 'static` (the old archive is boxed into the writer); an append over an archive with an unparsable `Records` frame is refused at open; the tests' with/without pre-loading comparison is against the committed vector; `Pipeline::append` (opener-based) is the shared target `append_file` builds on.
- From E2-13: the product's default recovery percentage is ruled for E3: the CLI keeps 0, the GUI proposes 5 (PLAN, the E3 header).
- From E2-14: the size cost of a changed chunk in an appended generation (D-59) is E2-9's; an append reads the old entry table's paths into memory for the snapshot deletion.
- From E2-4b: the JPEG peel still runs on the calling thread (the photo classes gain nothing from the pool; a peel pool is its own task); the pool is one thread per block in flight, not a persistent worker set; the Balanced cap of four blocks in flight is provisional (E2-20); `StoreOptions::threads` (None = the cores) overwrites `encode_threads`; the core and CLI identity tests use flat trees because NTFS moved a directory's mtime between two walks of a fresh temp tree.
- From E7-7: for up to 30 s after an update nothing is visible while the window is retried, and a launch made then goes to that instance; the residue diff's Windows records change with the runner image (R365, R367, R372), and Windows registering its own packages for the runner's user is excused by a rule keyed on that registration's own records, never a LitePack name (R380, D-166); the allowed `AppModel\ShellRefresh` keys (the numbered keys and their default value only, R373) assume LitePack installs no package, so they are revisited with the sparse package (E7-5 part 2, E6-3) (D-164, D-169).
- The report takes one baseline directory per corpus per run; E2-22 pools directories (D-48) — a combination measured twice is refused, so each `lpk` run on a class supersedes by a new directory, never by overwriting.

### P0-5 — Linux CI smoke test (done)
The manual workflow `corpus-smoke.yml` has an input `run_smoke` (default on): after the corpus build it installs `zstd`, `xz-utils` and `7zip`, runs the baseline runner on four classes with one repeat, validates and uploads the results as an artifact (CI results are never committed). The green run and its summary lines are cited under the P0-5 box in PLAN. Nothing else is needed from CI for Phase 0.

## Open points for the owner
- **WebView2's own activity at the GUI's start (seen by E7-6's residue check, 2026-11-08).** While the GUI starts, Windows' account broker (WAM) writes a token cache, a Credential Manager entry and the Microsoft account device cookie, most likely for the WebView2 runtime. The runtime also keeps per-user records under `HKCU\Software\Microsoft\EdgeWebView`. Microsoft documents no switch, policy or flag that stops it; the OS single sign-on option is already off (Microsoft Learn's WebView2 pages; `docs/RELEASING.md`). The privacy page already makes no claim about what WebView2 does on its own. Two optional steps are the owner's call: set WebView2's `IsCustomCrashReportingEnabled`, so its crash dumps are not sent to Microsoft (if Tauri's webview layer exposes it); and capture a network log on a CI runner, to learn whether WebView2 contacts Microsoft account services at start.
- **Injected input on Megatron (E8-3).** On 2026-11-08, from at least 06:36 to 10:50 UTC, some program injected keyboard or mouse input twice a second: the last-input tick changed every 328 and 672 ms in turn (later 250 and 750), and the cursor did not move. So the weekly launcher's 15-idle-minute check never passes, and the 03:00 trigger refused ("user input 0 min ago"). While it lasts, every scheduled run refuses, and a session has to start the week by hand as on 2026-11-08. Running at the time, among others: PowerToys (Awake), Superwhisper, the Codex app with its computer-use helper, Overwolf, iCUE, NZXT CAM, Armoury Crate, Alienware Command Center and Lively Wallpaper. Quitting them one at a time would find it; changing the check instead is the owner's call.
- **CPU floor on Megatron (E8-3).** Alienware Command Center's `AWCC.SCSubAgent` queries WMI for each new process (`SELECT ProcessId, ExecutablePath, CommandLine FROM Win32_Process WHERE ProcessId = ...`), and the hardware monitors (NZXT CAM, iCUE, ASUS fan control, Corsair, MSI Center) add a floor. Total CPU on the idle machine sat between about 4% and 12% in two-minute windows. The weekly run's limit is 10% over two minutes, and it refused once at 10.7%. The W45 baseline was measured with all of these running, so closing them for good would change later weeks' conditions against it.
- **Local fuzzing through WSL**: optional; the CI job runs the fuzzers on Linux (manual and weekly). A long local run means installing rustup and `cargo-fuzz` for the WSL user (both would go into the removal inventory).
- **Antivirus.** Windows Security Center on the measuring machine reports Defender off and a third-party product "snoozed". Each run records the state at start and end. Whether to run with the scanner fully on (with exclusions for `bench/tmp` and `bench/corpus`) or fully off is the owner's setting to change.
- **Optional probe baselines.** `bsc` and `hdiffz` (free, from their authors' GitHub releases) are not installed; the text and dedup probes skip them unless the owner wants them installed. Without `bsc`, D-05's claim about BWT on text cannot be checked. Kanzi publishes no binaries. When `bsc` is first installed, its strongest flags must be checked against its usage text and recorded.
- **WinZip and PowerArchiver.** Without their paid command-line tools the D-07 photo/document gate uses its fallback wording (best measured incumbent).
- **Method document.** It names "xEnc3" as a component; no public source or licence exists. `docs/LICENSING.md` marks it as not usable; the method document itself is unchanged (it needs the owner's say-so).
- **Licence option.** The corpus builder carries its own small JPEG encoder because the `jpeg-encoder` crate includes the IJG licence, which is not on the allow-list (D-18). Adding IJG to the list would allow the crate instead.
- **Optional build decision** (affects the product too): build the bundled xz with its fast paths enabled (`CFLAGS` through `.cargo/config.toml`), so in-process xz matches upstream; until then the report's cross-tool speed comparisons use the process-wall rows.
- **Corpus gaps carried forward** (see the P0-2 notes in PLAN): `office-versions` is not built; the `small` model-weights file is fp32 and not safetensors; the private scan was never tried on a OneDrive folder; in `full`, 43 of the 50 photo conversions fit their budget and the Ubuntu image is just under the size range the spec names.

## Working notes
- A measured benchmark run needs the machine to itself; plan other work around it.
- A command run in the background from a Claude session is killed after two hours whatever timeout it was
  given, and its child processes die with it (that ended a first attempt at the acceptance pair after 155 of
  238 combinations). Launch anything longer as a detached process and follow it through a status file. On Windows that means
  WMI `Win32_Process.Create` (`Invoke-CimMethod -ClassName Win32_Process -MethodName Create` on Git's `bash.exe`
  with the script), whose child runs under `WmiPrvSE.exe`: a `Start-Process` from inside the Claude app stays in
  the app's process tree and dies when the app closes, which killed stage E at 06:48 local on 2026-10-26. Split a
  long run into class batches (`--classes`) that each write a complete results directory, so an interruption
  costs one batch.
- A probe or baseline run made in a worktree names its directory `<date>-<host>[-n]` from what that worktree's `bench/results` holds; if another branch already holds a directory of that name, rename before committing (one build per directory) or use `--into` a directory prepared for it.
- Subagent worktrees start from `main`: before dispatching, make sure `main` is an ancestor of the task branch (merge `main` in), and give the implementer the expected head hash; their sandbox refuses `git reset --hard`.
- Implementers and reviewers run out of turns on large tasks: ask for a commit after each step, then resume them. Agents from an earlier session cannot be resumed; start a fresh one with the context it needs.
- A subagent that reports a refused command is not to be worked around; the refusal goes to the owner.
- Result directories are per machine (`bench/results/<date>-<host>`); never read their JSON into a session — use `run --validate`, `run --compare` and the report command. The git-ignored helpers `target/acceptance/per-repeat.py` and `class-diff.py` on the measuring machine print per-repeat times and per-class differences without dumping JSON.
- The CLAUDE.md `report` command line: `cargo run --release -p lpk-bench -- report --results <baseline dir> --probes <probe dir>`; the probe `--results` option names the root under which a new directory is created, while `run --validate` and `report --results` name the directory itself.
