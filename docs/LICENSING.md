# Licensing policy and freedom-to-operate (FTO) list

Facts in the two tables below were checked on 2026-10-02 against the sources linked in each row
(crates.io, the projects' own licence files, Google Patents, IETF IPR disclosures). Where something
could not be checked, the row says so. Re-check a row before the component it names is introduced:
licences and versions change.

<!-- ANCHOR: published -->
## Our licence
Engine, CLI, format spec, benchmark harness: **Apache-2.0 OR MIT** (dual, like most of the Rust ecosystem). GUI Pro/enterprise features may be proprietary (open-core, D-01).

Documentation (the book under `book/` and the text it includes from `docs/`): **Apache-2.0 OR MIT**, like the code (D-147). The third-party notices and licence texts the book reproduces from `THIRD-PARTY-NOTICES` stay under their own terms.

## Dependency policy (enforced by `cargo deny check`)
- Allowed — `deny.toml` is the authoritative list: Apache-2.0, MIT, MIT-0 (MIT without the attribution clause; needed by `borrow-or-share`, pulled in by `jsonschema`), BSD-2-Clause, BSD-3-Clause, 0BSD, ISC, Zlib, CC0-1.0, Unicode-3.0, MPL-2.0 (as an unmodified dependency). A crate that offers one of these among alternatives is used under it; the list was cut to what the tree needs on 2026-10-03 (D-25) — `Apache-2.0 WITH LLVM-exception`, `Unicode-DFS-2016` and `BSL-1.0` were allowed but no crate required them. Adding a licence to the list is a decision, not a convenience.
- Allowed with a named exception in `deny.toml`, one entry per crate name, naming the exact licence the crate declares: LGPL-2.1 or LGPL-3.0 crates (-only or -or-later). The boundary is D-26: LGPL's relink requirement is met by publishing the complete source of the binaries that contain them, so this holds only for binaries whose complete source we publish; closed-source (GUI Pro) code reaches LGPL components only through the open-source engine as a separate process or DLL. In place: none. `cabac` 0.15.0 (LGPL-3.0-or-later), which the vendored `preflate-rs` used from D-22 to LIC-2, was replaced on 2026-10-25 by `lpk-codecs-vp8` (Apache-2.0, below), its exceptions deleted from `deny.toml` and `fuzz/deny.toml`, and it is absent from both lockfiles: no shipped binary contains copyleft code, so D-26's duties (prominent notice, GPL and LGPL texts, complete source) apply to no current dependency and return only with a new named exception. Possible later: `packMP3` bindings, `bzip3`. LGPL code is depended on, never vendored or copied.
- Denied: GPL-2.0, GPL-3.0, AGPL, SSPL, proprietary. GPL projects may be *benchmarked* as external tools and *read for understanding only* — never copied, translated or "clean-room ported" by someone who read them.
- Registry copies of `zstd-sys` and `liblzma-sys` carry their upstream licence files, including GPL texts for parts we do not use (libzstd's dual licence, XZ Utils' GPL-licensed tools); nothing in them is compiled or redistributed under the GPL. This matters only if the dependency tree is ever vendored into the repository, which the GPL-text check of PLAN P0-6 (over `crates/` and `vendor/`) would then catch.
- Never: `jpegxl-rs` / `jpegxl-sys` (GPL-3.0-or-later). libjxl itself is BSD-3-Clause; if ever needed, use `jxl-sys` (MIT OR Apache-2.0) or build bindings in-house.
- A crate that offers a choice (`A OR B`) is used under the allowed alternative; a crate that combines licences (`A AND B`) needs every one of them on the list, and the notices of each are reproduced.
- **axe-core 4.14.0** (Deque Systems; MPL-2.0; E5-9). The accessibility checker the GUI's WebDriver test (`crates/lpk-gui-e2e/tests/accessibility.rs`) injects into every view and dialog. A test-only tool, not a Cargo dependency: CI's `gui-e2e` job fetches `https://registry.npmjs.org/axe-core/-/axe-core-4.14.0.tgz`, refuses it unless the npm integrity (SHA-512, `sha512-9WTZxEjs…zzpcQ==`, pinned in `.github/workflows/ci.yml`) and the SHA-1 (`a9819d3932a8198fbe935d8cbd8afcdfecbcf31d`) both match, and extracts `package/axe.min.js` to a temporary path the test reads (`LPK_AXE_JS`). It is used unmodified (MPL-2.0's file-level copyleft is not engaged: we change no axe-core file), never distributed (no installer, archive, release asset or the GUI itself contains it) and no axe-core file is in the repository. Nothing is downloaded on a developer machine.
- **mdBook 0.5.4 and the files its build puts in the docs site** (E9-1). mdBook is a build tool installed by `cargo install mdbook --version 0.5.4 --locked` in the `docs` workflow, not a Cargo dependency of the workspace. `mdbook build book` writes into the published site (and nowhere in git) its theme JS/CSS (MPL-2.0, unmodified: no file-level copyleft is engaged, and the files are published only on the docs site), highlight.js (BSD-3-Clause), elasticlunr, mark.js and clipboard.js (MIT), all on the allow-list. **No font files are published**: mdBook's bundled fonts would include Source Code Pro under OFL-1.1, which is not on the allow-list, and 0.5.4 has no `copy-fonts` option; the book's own `book/theme/fonts/fonts.css` (system fonts, our file) makes mdBook copy none of its fonts, and the `docs` workflow fails if a font or licence file appears in the built site. Our own pages carry the Apache-2.0 OR MIT footer from `book/src/footer.md`.

<!-- ANCHOR_END: published -->
## Components planned for Phase 1
How a component is used:
**depend** — a Cargo dependency compiled into our binaries; **link** — a C/C++ library reached through FFI;
**sandbox** — runs only inside the restricted worker process (E4); **reference-only** — read or benchmarked, never linked, copied or ported.

| Component (version checked) | Licence as declared | Use | Link |
|---|---|---|---|
| preflate-rs 0.7.6 (Microsoft) | Apache-2.0 | depend (Deflate peel) | https://crates.io/crates/preflate-rs |
| lpk-codecs-vp8 (ours, `crates/lpk-codecs-vp8`; replaces cabac 0.15.0, LGPL-3.0-or-later, removed by LIC-2) | Apache-2.0 only: a modified copy of lepton_jpeg 0.5.8's `branch.rs`, `vpx_bool_writer.rs`, `vpx_bool_reader.rs` (Copyright (c) Microsoft Corporation, Apache-2.0); the writer and reader also carry the WebM project's BSD-3-Clause banner (Copyright (c) 2010, Google Inc.); lepton_jpeg's repository `NOTICE.txt` (fetched from GitHub, the package lacks it) is copied in | ours (the VP8 bool coder of the deflate-reconstruct corrections; written clean-room, without reading `cabac`, against oracle fixtures); both banners and the NOTICE are reproduced in `THIRD-PARTY-NOTICES` | `crates/lpk-codecs-vp8` |
| lepton_jpeg 0.5.8 (Microsoft) | Apache-2.0 (the package ships no licence file: `THIRD-PARTY-NOTICES` takes its Apache-2.0 header and copyright line from `src/lib.rs` through an `about.toml` clarification) | depend (JPEG peel) | https://crates.io/crates/lepton_jpeg |
| zstd 0.14.0, zstd-safe 8.0.0, zstd-sys 2.1.0 (bundles libzstd 1.5.7) | crates: BSD-3-Clause; libzstd: BSD-3-Clause OR GPL-2.0-only, used under BSD-3-Clause | depend | https://crates.io/crates/zstd |
| liblzma 0.4.8, liblzma-sys 0.4.9 (bundles XZ Utils 5.8.4 liblzma) | crates: MIT OR Apache-2.0; liblzma: 0BSD (`about.toml` clarifies it, so `THIRD-PARTY-NOTICES` carries the 0BSD text) | depend, statically linked | https://crates.io/crates/liblzma |
| ruzstd 0.9.0 | MIT | depend, sandbox (decode of untrusted input) | https://crates.io/crates/ruzstd |
| lzma-rs 0.3.0 | MIT | depend, sandbox (decode of untrusted input; pure Rust, E1-9) | https://crates.io/crates/lzma-rs |
| brotli 9.0.0 (Dropbox) | BSD-3-Clause AND MIT | depend (ZIP/HTTP interop) | https://crates.io/crates/brotli |
| fastcdc 5.0.0 | MIT | depend (chunking) | https://crates.io/crates/fastcdc |
| gearhash 0.1.4 | MIT OR Apache-2.0 | depend (chunking) | https://crates.io/crates/gearhash |
| SeqCDC and VectorCDC chunking (Udayashankar, Baba, Al-Kiswany, University of Waterloo; Middleware 2024 and FAST 2025) | our own implementation from the papers; the authors' reference code (UWASL dedup-bench) is Apache-2.0 | reference-only for the reference code | https://github.com/UWASL/dedup-bench |
| blake3 1.8.7 | CC0-1.0 OR Apache-2.0 OR Apache-2.0 WITH LLVM-exception | depend | https://crates.io/crates/blake3 |
| RustCrypto aes-gcm 0.11.1, chacha20poly1305 0.11.0, argon2 0.6.0 | aes-gcm and chacha20poly1305: Apache-2.0 OR MIT; argon2: MIT OR Apache-2.0 | depend | https://crates.io/crates/aes-gcm · https://crates.io/crates/chacha20poly1305 · https://crates.io/crates/argon2 |
| RustCrypto hkdf 0.13.0, sha2 0.11.0 | Apache-2.0 OR MIT | depend (nonce derivation and keyfile mixing, E1-12) | https://crates.io/crates/hkdf · https://crates.io/crates/sha2 |
| zeroize 1, rand 0.9 | zeroize: Apache-2.0 OR MIT; rand: MIT OR Apache-2.0 | depend (wiping secrets; the writer's RNG for the archive key and salt, E1-12) | https://crates.io/crates/zeroize · https://crates.io/crates/rand |
| reed-solomon-simd 3.1.0 | MIT AND BSD-3-Clause | depend (recovery records, D-11) | https://crates.io/crates/reed-solomon-simd |
| libsais 0.2.0 with libsais-sys 0.2.0 (binding to the C library libsais 2.10.3, compiled with `cc`; `openmp` feature off) | crates: MIT OR Apache-2.0; the libsais C sources bundled in libsais-sys 0.2.0: Apache-2.0 (Copyright (c) 2021-2025 Ilya Grebnov; the package's `libsais/LICENSE` is the plain Apache-2.0 text, checked 2026-10-25 for LIC-2, so not the LLVM-exception variant noted earlier; the crate metadata, which `cargo deny` checks, says MIT OR Apache-2.0; `about.toml` clarifies it) | link (text BWT) — chosen for the E2-15 measured gate in `crates/lpk-codecs-bwt` (forward transform only; the inverse is our own safe Rust); `cargo deny check` passes | https://crates.io/crates/libsais |
| libsais-rs 0.2.2 (pure-Rust translation of libsais; its README calls it "LLM-mediated" and not endorsed by the original authors) | Apache-2.0 | depend (text BWT) — candidate; must be tested against the C library before it is trusted | https://crates.io/crates/libsais-rs |
| libbsc 3.3.12 (C++) | Apache-2.0 | link, sandbox | https://github.com/IlyaGrebnov/libbsc |
| bzip3 1.5.4 | LGPL-3.0-only (the libsais and LZP code inside it is Apache-2.0) | link, optional, not planned for Phase 1; only through a separately published crate with its own named `deny.toml` exception | https://github.com/kspalaiologos/bzip3 |
| bsdiff 4.3 (Colin Percival), the diff loop of `bsdiff.c` | BSD-2-Clause | ported into `lpk-core::delta` (`covers_with`, the delta stage's format-1 encoder, E2-9), notice kept in the module documentation and in `crates/lpk-core/NOTICE`; bsdiff's patch framing is not used | https://www.daemonology.net/bsdiff/ |
| HDiffPatch 5.1.3 | MIT (its licence file also carries libdivsufsort's MIT notice; both must be reproduced) | link — candidate for delta coding; E2 chooses between it, zstd's patch-from mode and a delta coder of our own | https://github.com/sisong/HDiffPatch |
| zip 8.6.0 | MIT (optional codec features pull in further crates; each is checked by `cargo deny` when enabled) | depend (ZIP reading and writing; whether foreign-archive parsing runs in-process or inside the sandboxed worker is decided in E4) | https://crates.io/crates/zip |
| sevenz-rust2 0.23.0 | Apache-2.0 | depend (7z writing in the main workspace; 7z reading in the sandboxed worker through the modified copy in `vendor/sevenz-rust2-0.23.0`, D-189) | https://crates.io/crates/sevenz-rust2 |
| ppmd-rust 1.5.0 (Rust port of the PPMd code in 7-Zip; its README says the original PPMd authors put their code in the public domain) | CC0-1.0 OR MIT-0 | depend (PPMd inside ZIP and 7z; in-process or sandboxed is decided in E4) | https://crates.io/crates/ppmd-rust |
| libjxl 0.12.0 through jxl-sys 0.1.12 | libjxl: BSD-3-Clause; jxl-sys: MIT OR Apache-2.0 | link, only if a PNG/JPEG XL chain is adopted; never `jpegxl-rs` or `jpegxl-sys` | https://github.com/libjxl/libjxl · https://crates.io/crates/jxl-sys |
| OpenZL 0.3.0 (Meta; C11 and C++17) | BSD-3-Clause (its LICENSE file is the BSD-3-Clause text) | link, Phase 2 | https://github.com/facebook/openzl |
| kanzi-cpp 2.6.0 | Apache-2.0 | link, Phase 2 | https://github.com/flanglet/kanzi-cpp |
| libcubwt 1.6.3 (GPU BWT) | Apache-2.0; building and running it needs NVIDIA's proprietary CUDA toolkit | link, optional, not Phase 1 | https://github.com/IlyaGrebnov/libcubwt |
| windows 0.62 (windows-rs) | MIT OR Apache-2.0 | depend | https://crates.io/crates/windows |
| rappct 0.13.3 (AppContainer helper; small single-maintainer crate, last release 2025-10) | MIT | depend, for the sandboxed worker (E4) — review its code, or replace it with direct `windows` calls, before relying on it | https://crates.io/crates/rappct |
| wgpu 30 | MIT OR Apache-2.0 | depend, research track only, not Phase 1 | https://crates.io/crates/wgpu |
| ort 2.0.0-rc.13 with ONNX Runtime 1.30.0 | crate: MIT OR Apache-2.0 (release candidates only, no stable release); ONNX Runtime: MIT | depend, research track only, not Phase 1 (D-04) | https://crates.io/crates/ort · https://github.com/microsoft/onnxruntime |
| wasmtime 49 | Apache-2.0 WITH LLVM-exception | depend (app-side plugins only, never inside archives, D-03) | https://crates.io/crates/wasmtime |
| tauri 2.12 | Apache-2.0 OR MIT | depend (GUI) | https://crates.io/crates/tauri |
| libarchive 3.8.11 | BSD-2-Clause for most files; some files BSD-3-Clause, public domain, or CC0-1.0/OpenSSL/Apache-2.0 (BLAKE2 sources). No LGPL code | link, sandbox | https://github.com/libarchive/libarchive |
| LZMA SDK 26.03 | public domain | link, sandbox | https://www.7-zip.org/sdk.html |
| 7-Zip 26.03 source (beyond the LZMA SDK) | LGPL-2.1-or-later for most files; BSD-3-Clause and BSD-2-Clause parts; plus the unRAR restriction | link, sandbox, via a separately published `-sys` crate with its own named `deny.toml` exception (never vendored here), only if the LZMA SDK is not enough; RAR *reading* only. The unRAR code may not be used to re-create the RAR compression algorithm; if modified unRAR sources are distributed, the documentation and source comments must state that the code may not be used to develop a RAR (WinRAR) compatible archiver | https://www.7-zip.org/license.txt |
| libFLAC 1.5.0 and WavPack 5.9.0 (designs studied for our own audio predictors) | libFLAC: BSD-3-Clause (the `flac` tools are GPL and the documentation GFDL); WavPack: BSD-3-Clause | reference-only | https://github.com/xiph/flac · https://github.com/dbry/WavPack |
| paq8px | GPL-2.0-or-later | reference-only | https://github.com/hxim/paq8px |
| cmix, Hutter Prize entries | cmix: GPL-3.0-only per its licence file and README (source file headers not checked); other entries vary | reference-only | https://github.com/byronknoll/cmix |
| packMP3: the original (unmaintained since 2016) and the YadeWira fork (updated 2026-08) | original: LGPL-3.0-or-later; fork: LGPL-3.0 (whether "or later" was not checked) | reference-only; a binding would need its own named exception | https://github.com/packjpg/packMP3 · https://github.com/YadeWira/packMP3 |
| xEnc3 (named in the method document as a context-mixing candidate) | no public source or licence found | reference-only (no source or licence found) | — |

Benchmark tools (7-Zip, WinRAR `rar`, zstd, xz, zpaqfranz, t-saur, tar, ffmpeg and the optional WinZip and
PowerArchiver command-line tools) are run as separate programs found on the machine. They are not linked,
bundled or redistributed, so their licences place no condition on our code; `docs/BASELINES.md` notes which
of them need a paid or trial licence to run.

| libfuzzer-sys 0.4 (fuzzing harness `fuzz/`, not a workspace member) | (MIT OR Apache-2.0) AND NCSA — NCSA allowed by a named exception in `fuzz/deny.toml` (D-42) | development tool only, never shipped | https://crates.io/crates/libfuzzer-sys |

### Dictionaries and third-party notices

No training data and no dictionary is bundled with the product. The Fast tier can use zstd dictionaries the
caller supplies (`DictionaryPolicy::Provided`); an archive written with one needs the same file to be read,
and nothing is shipped or trained by us.

libzstd is a runtime dependency of `lpk-core` through `zstd-sys`, used under its BSD-3-Clause licence. That
licence's copyright notice, conditions and disclaimer must be reproduced in the third-party notices that ship
with binaries. FTO item: the packaging task owes a `THIRD-PARTY-NOTICES` file covering libzstd (and the other
linked crates whose licences ask for it). Done by LIC-2: `THIRD-PARTY-NOTICES` at the repository root, generated
by `scripts/third-party-notices.sh` (cargo-about 0.9, `about.toml`, `about.hbs`, `about-check.hbs`) over the shipped
packages only (`lpk-cli` with the crates it reaches, and `lpk-check`; never `lpk-bench`'s graph), and regenerated
in CI, which fails on a difference and on a GPL-family licence text in the notices, `crates/` or `vendor/`. The
bundled C libraries are clarified there: liblzma (0BSD) in `liblzma-sys`, zlib (Zlib) in `libz-sys`, libsais
(Apache-2.0) in `libsais-sys`; a static section reproduces the third-party notices inside our own crates
(`lpk-codecs-vp8`'s Microsoft header, the WebM banner and lepton_jpeg's `NOTICE.txt`). The E7 packaging task ships
the file in every artefact.

**libarchive 3.8.11 (E4-4).** Linked statically into `lpk-worker-libarchive` only (never into `lpk`, `lpk-worker`
or `workers/`), through `crates/lpk-libarchive-sys`, from sources vendored unmodified in `vendor/libarchive-3.8.11/`
with the release's `COPYING`. Its terms as `COPYING` states them: every C source under the two-clause BSD licence
(copyright notices kept in each file), except the files taken from the University of California Regents (BSD
licence), `archive_parse_date.c` (public domain; not compiled here) and the BLAKE2 reference sources
(`archive_blake2*`, used by the RAR5 reader, under CC0-1.0). The RAR readers carry two-clause BSD headers (Tim
Kientzle and Andres Mejia for RAR 4, Grzegorz Antoniak for RAR 5); `archive_ppmd7.c` is Igor Pavlov's public-domain
PPMd. No unRAR code and no 7-Zip handler code is used anywhere. The worker links zlib (`libz-sys`, Zlib), liblzma
(`liblzma-sys`, 0BSD) and libzstd (`zstd-sys`, BSD-3-Clause), all already in the notices. Notices beyond `COPYING`, found by `scripts/libarchive-licence-scan.sh` over every vendored `.c` and `.h` (`vendor/libarchive-3.8.11/licence-scan.txt`; `third-party-notices.sh --check` fails on an unclassified file or any change), each reproduced verbatim in the libarchive section of `THIRD-PARTY-NOTICES` (`about.hbs`): the University of California three-clause text with the advertising clause dropped (`archive_entry.c`, and `archive_read_support_filter_compress.c`, the latter crediting Spinellis and Woods), the University of California three-clause BSD text of `archive_umask_private.h` (Dave Borman), OpenBSD's ISC arc4random notice (`archive_random.c`, compiled on non-Windows targets), the PostgreSQL / Regents 1994 notice (`archive_windows.c`, compiled on Windows), Igor Pavlov's public-domain PPMd (`archive_ppmd7.c` and the PPMd headers; no notice required), and the BLAKE2 files, offered under CC0 1.0, OpenSSL or Apache-2.0 (used under CC0 1.0). The per-target `config.h` files are generated by libarchive's CMake (`scripts/libarchive-config.sh`, checked by `.github/workflows/libarchive-config.yml`, R203). Done in E4-4: `COPYING` is reproduced verbatim in the static section of `THIRD-PARTY-NOTICES` (`about.hbs`),
`lpk-worker-libarchive` is walked by `scripts/third-party-notices.sh` (`about-libarchive.hbs`: zlib, liblzma and
libzstd with their licences), and the script's GPL-family scan covers `vendor/` (so `vendor/libarchive-3.8.11/`).
The vendored files are byte-identical to the release tarball (SHA-256 `900fe9fc7237c2b04f090f3c3648de8fe597525771f5035016537ce2d667d12b`,
`vendor/libarchive-3.8.11/FILES.txt`); the per-target `config.h` files are LitePack's own (made from libarchive's CMake and
template; their headers say how).

**Every shipped binary (E7-8).** `scripts/third-party-notices.sh` walks each program that ships: `lpk`
(`lpk-cli`), `lpk-check`, `lpk-worker-libarchive`, `lpk-worker` (the `workers/` workspace and its own
`workers/Cargo.lock`; `lpk-foreign` is a library linked into it, `about-worker.hbs`), `lpk-gui` and `lpk_shell.dll`
(`crates/lpk-shell`, for the Windows triples of `about-gui.toml`, `about-shell.hbs`), then appends the installer's
static section. `--check` regenerates the file from both lockfiles, so a change to `Cargo.lock` or to
`workers/Cargo.lock` without a regenerated file fails CI; its GPL-family scan also covers `notices/`.

**The installer's own code (E7-8).** `cargo tauri build` (tauri-cli 2.12.4, which locks tauri-bundler 2.10.4)
fetches NSIS 3.13 and Tauri's plugin `nsis_tauri_utils` 0.5.3 (the URLs and SHA-1 values are the bundler's pins in
its `src/bundle/windows/nsis/mod.rs`). The setup program carries NSIS's stub with the zlib compressor (LZMA is not
used) and the NSIS plugins the bundler's template calls: System, nsDialogs, StartMenu and NSISdl, all under NSIS's
`COPYING` (zlib/libpng). `nsis_tauri_utils` is MIT OR Apache-2.0 (taken under MIT); its crates `windows-sys` and
`semver` are already in the notices. `notices/nsis/` holds `COPYING`, the plugin's `LICENSE_MIT` at its release
tag, and `pin.toml` (URL, version, SHA-1 and SHA-256 of each download); the notices reproduce both texts verbatim.
CI's `notices pins` job (`scripts/nsis-notice.sh --check`) downloads both, checks both hashes, and compares the
archive's `COPYING` (line ends normalised to LF) and the tag's `LICENSE_MIT` with the committed copies. When the
bundler moves to another NSIS or plugin release, the pin and the texts move with it.

**The WebView2 loader's licence text (E5-2's open item, closed in E7-8).** `lpk-gui.exe` links Microsoft's
`WebView2LoaderStatic.lib`, vendored by `webview2-com-sys` 0.39.1 (which declares itself MIT and names no SDK
version). Its `x64` and `arm64` libraries are byte-identical to those of the Microsoft.Web.WebView2 NuGet package
1.0.3800.47, the only match among the releases after 1.0.3650.58; `notices/webview2.toml` pins that version, the
package's SHA-256 and both library hashes. `notices/webview2/LICENSE.txt` is that package's `LICENSE.txt`, byte for
byte (a BSD-style licence whose binary redistributions reproduce its notice, conditions and disclaimer), and the
GUI section of `THIRD-PARTY-NOTICES` renders it verbatim (`about-gui.hbs`). CI's `notices pins` job
(`scripts/webview2-notice.sh --check`, after `cargo fetch --locked`) downloads that package from nuget.org, checks
its hash, compares its `LICENSE.txt` with the committed copy, and checks both library hashes against the pin and
against the `webview2-com-sys` that `Cargo.lock` resolves, so a bump with other libraries fails until the pin moves
(`--find <version>...` lists candidates' hashes for that move).

**Release tools (not shipped; E7-2).** The release build installs three tools at the pins of
`scripts/release-tools.env`, with `cargo install --locked`: tauri-cli 2.12.4 (Apache-2.0 OR MIT), which builds the
GUI and bundles the installers; cargo-auditable 0.7.7 (MIT OR Apache-2.0), which embeds each binary's dependency
list; and cargo-cyclonedx 0.5.10 (Apache-2.0), which writes the SBOMs (licences as `cargo info` reports them). None of
them, and none of their own dependencies, ships in an artefact: tauri-cli's bundler fetches NSIS, whose parts are
covered above, and the SBOMs cargo-cyclonedx writes describe LitePack's own dependencies, not the tool's.

## Patents to review (counsel, not engineers, decide)
This is a watch-list, not a legal opinion: engineers record what each patent is about and when counsel
must look at it. Titles, holders and dates are from Google Patents; the expiry dates are that site's
estimates and the status was not checked against USPTO fee records. "Subject" restates the first
independent claim — or, where marked, the abstract — in neutral words and says nothing about its scope.
"Planned feature it touches" lists where counsel should look, not where a claim applies.

| Patent | Holder | Priority · granted · estimated expiry | Subject | Planned feature it touches | Assignment |
|---|---|---|---|---|---|
| [US 12,154,304](https://patents.google.com/patent/US12154304B2/en) "Data compression using integer neural networks" | Google LLC | 2018-09-27 · 2024-11-26 · 2039-09-18 | Entropy-coding sequential data with a neural network that uses only integer parameters and integer operations to produce symbol probabilities | Neural tier (research track only, D-04) | **Not relevant to Phase 1** (the product has no neural tier, D-04). Needs counsel before any neural tier ships (Phase 3 at the earliest) |
| [US 8,688,654](https://patents.google.com/patent/US8688654B2/en) "Data compression algorithm selection and tiering" | IBM | 2009-10-06 · 2014-04-01 · 2031-08-27 | Selecting sample data at random, compressing the sample with several engines, picking the best ratio, then applying that engine to the whole data set | Model-stage router, store-or-compress gate, and the Peel net-gain gate (D-09) — each compares compression results | **Needs counsel before Phase 1 (E2).** The E2 classifier as outlined in PLAN.md uses magic bytes and byte statistics; counsel reviews every place where compression results are compared |
| [US 9,798,731](https://patents.google.com/patent/US9798731) "Delta compression of probabilistically clustered chunks of data" | Dell Products LP (EMC family) | 2013-03-06 · 2017-10-24 · 2035-02-17 | Computing randomised sketches per chunk, finding similar sketches probabilistically, storing one chunk and deltas for the others | Fold: similarity-based file ordering (D-12) and delta coding between similar files or chunks | **Needs counsel before Phase 1 (E2).** |
| [US 12,111,791](https://patents.google.com/patent/US12111791B2/en) "Using machine learning to select compression algorithms for compressing binary datasets" | EMC / Dell Products LP | 2020-12-07 · 2024-10-08 · 2043-07-11 | A storage compute node with a trained model that predicts compression efficiency per algorithm, and a recommendation engine that picks one | A learned router | **Not relevant to Phase 1** (the router uses no trained model). Needs counsel before a learned router (Phase 2 or later) |
| [US 11,234,023](https://patents.google.com/patent/US11234023B2/en) "Features of range asymmetric number system encoding and decoding" | Microsoft Technology Licensing LLC | 2019-06-28 · 2022-01-25 · 2039-06-28 | From the abstract and the claims as shown: a hardware rANS decoder that organises its operations in phases, and adapting rANS coding per fragment of symbols (symbol width, choice among static probability models, flushing or keeping the decoder state) | ANS-family entropy coding: zstd's FSE coder (bundled from Phase 1) and any in-house rANS coder | **Needs counsel before public binaries ship (E7, Phase 1)** for the bundled zstd; needs counsel before an in-house rANS coder (Phase 2 or later). The inventor of ANS has criticised the patent publicly ([The Register, 2022-02-17](https://www.theregister.com/2022/02/17/microsoft_ans_patent/)) |
| RaptorQ: [IETF IPR disclosure 2554](https://datatracker.ietf.org/ipr/2554/) for RFC 6330 (lists US 7,139,960, US 7,451,377 and others) | Qualcomm | — | Summary of the declaration; read the original. It is conditional: a non-assert for non-wireless implementations of RFC 6330 with carve-outs (including a reservation against parties that assert their own patents against Qualcomm), and licensing under Qualcomm's terms for wireless wide-area devices | Recovery records | **Not relevant: RaptorQ is excluded (D-11);** recovery uses Reed-Solomon. Needs counsel before any use of RFC 6330 codes |
| PMATIC, mismatch-tolerant coding for model-driven compression | Academic authors (A. Adler, J. Tang) | — | Published papers ([arXiv 2601.10678](https://arxiv.org/abs/2601.10678), 2601.17684; ICML 2026); no patent search was done, so whether a filing exists is unknown | Research tier | **Not relevant to Phase 1.** Search for filings before Phase 3 |

No patent is known to us for the following; this is engineering knowledge, not the result of a patent search,
and counsel should confirm it before public binaries ship (E7): Reed-Solomon coding and PAR2, classic
arithmetic coding (the well-known patents are reported expired; not checked), FLAC, the Burrows-Wheeler
transform, and content-defined chunking as published (FastCDC, Gear hash, SeqCDC, VectorCDC).
For two libraries the licence position on patents is stated exactly: **zstd** is licensed BSD-3-Clause OR GPL-2.0-only;
its repository has carried no separate patent grant since the licence change of v1.3.1 in 2017
([changelog](https://github.com/facebook/zstd/blob/dev/CHANGELOG), [licence](https://github.com/facebook/zstd/blob/dev/LICENSE)); **Brotli** is MIT-licensed without patent
text, and Google filed IETF IPR declarations for it ([2396](https://datatracker.ietf.org/ipr/2396/), offering
royalty-free, reasonable and non-discriminatory terms, and [3147](https://datatracker.ietf.org/ipr/3147/) for a
shared-dictionary application).

## Other compliance
- Crypto export: US EAR §740.17 mass-market self-classification / open-source notification; Canadian ECL Group 1 — complete before public binaries ship (E7).
- Model weights (research track): training-data licences and EU AI Act transparency obligations to be reviewed before any weights are distributed.
