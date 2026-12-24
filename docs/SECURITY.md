# LitePack security notes: the worker model

Status: the worker-model section of PLAN E4-8, written 2026-10-27 against `main` and the decisions it cites; the
libarchive worker and the fuzzing schedule brought up to date on 2026-12-24. Every statement names the decision
(`D-NN`) or the code that carries it; nothing here describes planned work as done. The full design and its sources are
in `docs/notes/e4-design.md`. The root `SECURITY.md` (policy and contact) is E9-7's task.

## 1. What runs where

- **The host** (`lpk`, the GUI through `lpk-api`) opens `.lpk` archives in process. Their decoding runs
  LitePack's own code (the container, the BWT codec, the PNG filter undo) and third-party decoders: `ruzstd` and
  `lzma-rs` for the block codecs (`lpk-format`), `lepton_jpeg` for the JPEG peel, the vendored `preflate-rs` for
  the Deflate peel, and `flate2` over C zlib (its `zlib` feature) to inflate a Lepton stream's compressed header
  before `lepton_jpeg` sees it (`lpk-core/src/peel/jpeg.rs`, `read_stream_header`, D-116 (2)). All of it is
  bounded by the format's memory rules (D-66, D-67, D-68, D-116) and fuzzed (section 6). The host also detects the
  format of every other archive by magic bytes only (`lpk_core::foreign::detect`, D-106) and owns every file
  write (D-99 (4)).
- **The worker** (`lpk-worker`, built in the separate `workers/` cargo workspace) runs the pure-Rust
  foreign-format parsers: ZIP, 7z, tar and the single compressed streams, with no C codec (D-106). The workers'
  `deny.toml` bans the C codec crates and `scripts/check-worker-symbols.sh` fails a release worker whose map holds
  C codec symbols or the test-only `faults` feature (D-99 (1)). One worker per opened archive, never reused, so a
  password and parser state die with it (`docs/notes/e4-design.md` section 1).
- **The broker protocol** (`lpk-proto`, `forbid(unsafe)`) connects them: length-prefixed frames (a 6-byte header,
  control frames at most 64 KiB, `Entries` and `Data` at most 1 MiB), every length and count checked against the
  bytes left before allocating, the worker's `Hello` (protocol and build) required within 10 s (D-99 (2)).
  Requests are `Open` (with the password, held in `Zeroizing` buffers), `List`, `ReadMember`, `Cancel`, `Close`.
- **The libarchive worker** (`lpk-worker-libarchive`, a binary of its own) reads RAR, ISO, CAB and the other formats
  of `docs/FORMATS.md` that the first worker does not. Its parsers and its codecs (zlib, liblzma, zstd) are C code,
  so on Windows the LPAC AppContainer of section 2 is its only sandbox, and a request for the restricted token is
  refused with a named error. libarchive reports no packed ranges, so the host's overlap check has nothing to check
  there; every other host limit applies (D-149 (4)).

## 2. What the worker can and cannot reach (Windows)

`lpk-sandbox-sys` launches the worker (D-97); it is one of the crates allowed `unsafe` (`docs/UNSAFE.md`).

- **Default: an LPAC AppContainer** (`LitePack.Worker`, no capability, `ALL_APPLICATION_PACKAGES` opt-out). It
  reaches only objects granted to the package SID or to ALL RESTRICTED APPLICATION PACKAGES (D-97); no HKCU
  (pinned by tests, D-97 (4)); no network, as far as D-105's test shows: loopback is blocked and Winsock cannot
  start (residual 4).
- **Job object, both modes**: one process, a commit limit per process and job, a per-process user-time limit
  raised only on host-observed progress, all eight UI restrictions, kill-on-close, die-on-unhandled-exception
  (D-97 (1)).
- **No inherited handle**: the pipe ends (each with a one-way access mask) and the read-only archive handle are
  duplicated into the suspended child and named in a checksummed page; the child refuses to start without a
  valid page (D-97 (1)). The worker never receives the destination.
- **Isolation between workers**: the process and thread carry a broker-only security descriptor and the child's
  default DACL is replaced; a test has one worker try sixteen `OpenProcess`/`OpenThread` rights on another and get
  access denied in both modes (D-97 (2)).
- **The worker writes no file by design**: `lpk-worker` never uses `TEMP` or writes a file, and the broker empties
  the AppContainer's `AC\Temp` before each launch without following reparse points (D-99 (6)). This is a rule of
  the worker's code, not a sandbox boundary: a compromised LPAC worker can still write to the shared `AC` folder
  (residual 2).
- **Limits come from what the host observes, never from worker reports**: progress is the job's read bytes plus
  `Data` bytes; 60 s without progress ends the worker; entries are capped by the archive length over the format's
  smallest header and by `--max-entries` (default 10 million); output by `--max-expansion` (default 10,000) times
  the archive length, with free space checked before writing and every 64 MiB (D-99 (3)).
- **Policy before any write**: each record becomes an `Entry` through `validate_path` and E3-2's pass; files are
  created create-new as data arrives and removed if unfinished; received bytes must equal the declared size;
  overlapping packed ranges are refused, and packed ranges are required for every format that has them (D-99 (4),
  D-106 (3)).
- **The restricted-token mode** (Low integrity, restricting SIDs Everyone, Users and a per-launch unique SID) is an
  opt-in of the engine (`lpk_core::foreign::Sandbox::Restricted`) for machines where the AppContainer launch fails;
  the CLI does not expose it today (D-97 (1)).
- **Linux** runs the worker as a plain child under `setrlimit`, unsandboxed by decision (d) (D-97). Decision (d)
  meant it for CI, but nothing enforces that: a Linux `lpk` extracts foreign archives through an unsandboxed worker,
  where only the host's limits and policy pass (above) apply.

## 3. Residual risks

Stated by the decisions that built the sandbox; none is closed by this note.

1. Under the restricted-token opt-in the worker can read whatever Everyone or Users may read (a BUILTIN\Users
   readable file and HKLM\SOFTWARE are read, both pinned by tests), open the session's named objects where those
   SIDs are granted (`docs/notes/e4-design.md` section 1), and reach the network (D-97 (4), D-105 (1)).
2. Every LPAC worker shares the persistent, writable `Packages\LitePack.Worker\AC` folder, so a compromised worker
   could leave files there for later workers or fill the disk (D-97 (4)). The broker empties `AC\Temp` before each
   launch, but one host's cleanup can run while another host's worker is alive and can race a junction swap:
   narrowed, not closed (D-99 (6)).
3. The job's CPU limit counts user time only and is enforced with a lag of a few seconds, so the no-progress
   watchdog stays required (D-97 (4), D-105 (3)).
4. The `Denied` causes of crash containment are reported by the worker itself: the tests prove the refusals, but a
   hostile parser would stay silent; the LPAC network test proves that loopback is blocked and Winsock cannot
   start, not that internet traffic is blocked as such (D-105 (3)).
5. A worker may exit with STATUS_QUOTA_EXCEEDED to be reported as `CpuLimit`; harmless, since a hostile worker
   chooses its exit code anyway (D-105 (2)).
6. Overlapping-range checks are advisory against a lying worker; the expansion cap and the free-space checks are
   what bound the output (D-99 (4)). A slow-drip worker can live up to the read credit (three times the archive
   length) (D-106).
7. A foreign archive is reopened by path for the worker after its zone was read (D-119 (1)). The session pins it:
   the archive and the volumes of its set that exist when it is opened are opened with `FILE_SHARE_READ` only and
   held until the session is closed, and the zone is read through the first volume's pinned handle. Windows then
   refuses to write, delete, rename or replace a pinned file, so the opens by path get the same file; an open
   foreign archive cannot be moved or deleted until it is closed. The worker's open lists the set again by path,
   so a volume added after the open is read unpinned, its files marked with the first volume's zone. Renaming its
   parent directory was refused as well on NTFS (Windows 11); other file systems and an ancestor further up were not
   tested. A file another program is writing is refused at open.
   Other platforms have no pin (and no zone).
8. The tests run on Windows 11 and `windows-2025` CI; the run on Windows 10 22H2 is by hand on E5-10's machine and
   has not happened yet (D-97, D-105).
9. The GUI's About box removes the `LitePack.Worker` profile only while no operation of its own window runs; removing
   it while another LitePack process (a terminal `lpk x`, a second window) uses it can make that process's next worker
   launch fail once, after which the profile is made again.

## 4. Crash containment (E4-5)

A test-only crash parser runs under LPAC and under the restricted token: abort and null dereference end as
`Crashed`, allocation past the commit limit as `MemoryLimit`, spinning past the CPU limit as `CpuLimit`, and
spawning a process or opening a file outside the allowance as `Denied` with the resource named in both modes.
Opening the network ends as `Denied` under LPAC only; under the restricted token the network is reachable, the
opt-in's residual (D-105 (1), residual 1). Each of the 14 tests asserts its expected outcome, the host alive and the
next extraction in the same session succeeding (D-105). A panic in the worker is reported as `Panicked`
(D-99 (5)). That hostile worker output does not panic the host rests on the frame limits (every length and count
checked before allocating, D-99 (2)) and on the `worker_proto` fuzz target, which feeds arbitrary worker output
through the decoder, the limits, the policy pass and the writer (D-99 (10)); it is not proven beyond that.

## 5. The hostile-archive set (E4-7)

Generated fixtures, run through the real `lpk x` and the sandboxed worker, each refused or bounded with its named
reason and a stated time and memory bound (D-111): overlapping ZIP entries (`OverlappingEntries`); a nested
42.zip-shaped archive (one level, inner archives written as files); a 4 GiB declared size over a 1 KiB body (the
expansion limit, or `SizeMismatch` with the file removed under `--max-expansion off`); a high-ratio bomb
(`LimitExceeded`); sixteen unsafe names in ZIP, tar and 7z (`UnsafePath`); tar symlinks pointing outside
(skipped); tar hard links outside (`Unsupported`); case-only pairs (`CaseCollision` on Windows); a million-member
ZIP64 central directory (host memory within the listing charge). Every test asserts that nothing is written outside
the destination and that no partial file remains.

## 6. Fuzzing (E4-6)

30 targets cover every parser: the `.lpk` decoders and peels, the foreign readers (`foreign_zip`, `foreign_7z`,
`foreign_tar`, `foreign_libarchive`) and the worker protocol (`worker_proto`). `fuzz.yml` runs one job per file of
`fuzz/fuzz_targets/`, 600 s every sixth day of the month (D-185), with a persistent corpus; every build uses
`--no-cfg-fuzzing` so the fuzzer sees the shipped checks (D-114). The findings of E4-6's own runs were fixed with their inputs kept as seeds (D-115, D-116). The first nightly run on `main` (run
40444702572) found two more, both fixed with their inputs kept as seeds: `deflate_recreate`, a panic in the
vendored `preflate-rs`, now an error instead (vendor changes 15 and 16, D-122), and `jpeg_reconstruct`, an
underflow in `lepton_jpeg`, now refused by five more structural checks before the library reads the stream
(D-121).

## 7. Extraction policy on Windows (E6-6, E6-0)

Every write is relative to a held directory handle (`NtCreateFile` with `OBJ_DONT_REPARSE`); each reopen, cleanup
or hard-link copy compares the 128-bit file ID; a parent that is a link is always refused; only name-surrogate
reparse points are treated as links when a name is replaced; names over 255 UTF-16 units and paths over 32,767 are
refused (D-113). Symlinks are skipped by default; with `--symlinks` a link is created only when its target cannot
leave the destination (D-108) and the token holds `SeCreateSymbolicLinkPrivilege`, else it is skipped with a
warning (D-113 (3)). The same policy covers `.lpk` and foreign archives.

## 8. Mark of the Web (E6-5)

When an archive's `Zone.Identifier` gives zone 3 or 4 (or exists and cannot be read, counted as 3), every file
`lpk x` writes, the `export` output and the `repair` copy get a `Zone.Identifier` stream with only `ZoneId`, written
after the create-new and before the first byte through the file's verified handle; `--motw off` opts out; a volume
without named streams gives one warning (D-119).

## 9. Reporting a vulnerability

The policy and the way to report are in the root `SECURITY.md`. Report privately, through GitHub's "Report a
vulnerability" button on the repository's Security tab (private vulnerability reporting), never in a public issue,
pull request or discussion.

Extraction on Unix (E2-19's parked items): the directory pass that sets an extracted directory's time opens it
with `O_NOFOLLOW | O_DIRECTORY | O_NONBLOCK` and checks the inode, and touches only directories the extraction
created; the parent chain above it is not checked on Unix (the plan's linked-parent check, made once before
writing, is the guard; opening relative to verified directory handles there is a parked item). On Windows every
directory is opened relative to its held, verified parent.
