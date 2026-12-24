# LitePack changes to sevenz-rust2 0.23.0

This directory is a modified copy of `sevenz-rust2` 0.23.0 as published on crates.io (upstream
<https://github.com/hasenbanck/sevenz-rust2>, commit `8fa733090e422c1c583d87a4cd87193b59115317`; Apache License 2.0,
see `LICENSE`). LitePack carries it under its decision D-189 and points `workers/` and `fuzz/` at it with
`[patch.crates-io]`; the main workspace, which only writes 7z, uses the published crate. This file states every change,
as section 4(b) of the Apache License 2.0 requires. Each changed place in the code carries a comment `LitePack change N`,
except the call sites of change 1 in `src/reader.rs` and the export in `src/lib.rs`.

## Why
The sandboxed worker links no C codec, so the crate is built without its `bzip2` and `zstd` features, and it has no
Deflate64 decoder. The worker already holds Rust decoders for all three (for ZIP, tar and the single streams). The
changes let it lend them.

## Changes to the code
1. **Decoders lent by the caller.** New public function `set_extra_decoders(find)` and types `ExtraDecoders` and
   `ExtraDecoder` in `src/decoder.rs`, exported from `src/lib.rs`. `find` maps a method ID to a function that wraps the
   coder's packed data in a decoder. It is asked only for BZip2, zstd, Deflate64, LZS and Lizard, and only where this
   build has no decoder of its own; without an answer the coder is `UnsupportedCompressionMethod`, as before. The three
   places in `src/reader.rs` that stacked `add_decoder` results call the new `stack_decoder` instead, which asks
   `find` first. The setting is per process and set once.
2. **AES data ends at its declared size.** AES pads its data with zeros to 16 bytes. `stack_decoder` ends an AES
   coder's output at the unpacked size its header states, so the next coder does not read the padding as data. The
   crate's own decoders ignore what follows their end mark; the worker's bzip2 decoder refuses it.
3. **At most 32 coders in a block.** `read_block` in `src/reader.rs` refuses a block that states more, as
   `Unsupported`. Each coder's decoder is nested in the next one's reads, so a crafted header with thousands of coders
   exhausted the stack and ended the process. The crate had this limit only for blocks with multi-stream coders (BCJ2);
   now it holds for every block, the packed header's included.

## Changes to the package
- `Cargo.toml`: the `[[example]]` and `[[test]]` sections are removed, and `examples/`, `tests/`, `.github/`,
  `CHANGELOG.md`, `Cargo.lock`, `rustfmt.toml`, `.gitattributes`, `.gitignore` and `.cargo_vcs_info.json` are not
  carried. `Cargo.toml.orig` is upstream's.
