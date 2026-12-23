# E4-3 reader fixtures

Committed archives written by 7-Zip 26.03 (`C:\Program Files\7-Zip\7z.exe`, Windows 11) on 2026-10-25, the
Deflate64, BCJ, Swap2 and `bsdtar` 7z files (the last by Windows' own `tar.exe`, bsdtar 3.8.9) on 2026-12-23,
from four files: `hello.txt` (`hello world\n`), `dir/data.bin` (65,536 bytes of a linear congruential
generator, seed 12345, `x = (x * 1103515245 + 12345) & 0x7fffffff`, byte `x >> 16`), `dir/empty.txt` (empty)
and `dir/text.txt` (`line <i> of the LitePack fixture text\n` for i = 0..4999). The tests rebuild the same
content and compare every extracted member by BLAKE3 (`../readers.rs`, `content()`); `MANIFEST.blake3` pins
each fixture's own bytes (`LPK_BLESS_FIXTURES=1 cargo test -p lpk-foreign --test readers` rewrites it when
a fixture is deliberately added).

| File | 7-Zip command (from the source folder) |
|---|---|
| `7zip-deflate.zip` | `7z a -tzip -mm=Deflate` |
| `7zip-deflate64.zip` | `7z a -tzip -mm=Deflate64` |
| `7zip-bzip2.zip` | `7z a -tzip -mm=BZip2` (read raw, decoded by `bzip2-rs`) |
| `7zip-lzma.zip` | `7z a -tzip -mm=LZMA` |
| `7zip-ppmd.zip` | `7z a -tzip -mm=PPMd` |
| `7zip-zipcrypto.zip` | `7z a -tzip -pLitePack -mem=ZipCrypto` |
| `7zip-aes256.zip` | `7z a -tzip -pLitePack -mem=AES256` |
| `7zip-lzma2-solid.7z` | `7z a -t7z -ms=on` |
| `7zip-ppmd.7z` | `7z a -t7z -m0=PPMd` |
| `7zip-aes-content.7z` | `7z a -t7z -pLitePack` |
| `7zip-aes-header.7z` | `7z a -t7z -pLitePack -mhe=on` |
| `7zip-bzip2.7z` | `7z a -t7z -m0=BZip2` (decoded by `bzip2-rs`, D-189) |
| `7zip-bzip2-aes-header.7z` | `7z a -t7z -m0=BZip2 -pLitePack -mhe=on hello.txt` |
| `7zip-bcj-bzip2-aes.7z` | `7z a -t7z -m0=BCJ -m1=BZip2 -ms=on -pLitePack` |
| `7zip-deflate64.7z` | `7z a -t7z -m0=Deflate64` |
| `7zip-deflate64-aes.7z` | `7z a -t7z -m0=Deflate64 -pLitePack` |
| `bsdtar-zstd.7z` | `tar --format 7zip --options 7zip:compression=zstd -cf` (7-Zip itself neither writes nor reads zstd in 7z) |
| `7zip-swap2.7z` | `7z a -t7z -m0=Swap2 -m1=LZMA2 hello.txt` (an unsupported coder) |
| `7zip-swap2-aes-header.7z` | `7z a -t7z -m0=Swap2 -m1=LZMA2 -pLitePack -mhe=on hello.txt` (the same behind an encrypted header) |
| `7zip.tar` | `7z a -ttar` |
| `7zip.tar.bz2` | `7z a -tbzip2` of `7zip.tar` |
| `7zip-hello.txt.gz` | `7z a -tgzip hello.txt` |
| `7zip-hello.txt.xz` | `7z a -txz hello.txt` |

Not committed, written by the tests instead: ZIP (stored, Deflate, AES) by the `zip` crate; tar (with a
directory, a symlink and a hard link) by the `tar` crate (GNU tar is not installed here), and its gzip, xz,
lzip and zstd compressions by `flate2`, `lzma-rust2` and `ruzstd`; 7z by `sevenz-rust2`, also behind a
fake self-extractor stub. No Windows Explorer ZIP is committed (Explorer's "Send to compressed folder"
could not be driven from the session; a follow-up).

## Known limits of the readers (E4-3 review, round 1)

- Single compressed streams and compressed tars are decompressed twice: once at `Open` (to learn
  the single file's size, or to list the tar's members) and again to stream. The host credits the
  job's read bytes up to three times the archive's length as progress, so the second pass (and the
  skipping to a late member inside it) keeps the 60 s no-progress watchdog fed.
- bzip2: every concatenated stream is decoded (as bzip2 and 7-Zip do); anything else after a stream
  is refused, as is an end-of-stream magic not closed by its CRC, zero padding and the end of the file
  or a `BZh` header (the 48-bit magic occurring inside compressed data by chance, about once per 2^48
  bit positions, would make such an archive refused, never misread). The stream CRC is not verified (`bzip2-rs` 0.1.2 exposes no block CRC to combine), so
  `.bz2` and `.tar.bz2` members report `checked = false`; block CRCs are checked.
- Passwords are checked at `Open` when given: ZIP by decoding its smallest non-empty encrypted
  member whole (at most 1 MiB, else its first 64 KiB); a 7z with data-only encryption by decoding
  the first piece of its first encrypted block. A wrong 7z key whose garbage happens to decode
  without error is caught by the member's CRC during streaming, reported then as damaged data or a
  wrong password.
