//! The logic of the `lpk-decode` reference tool, as a function the binary and
//! the tests both call.

use crate::archive::Archive;
use crate::crypto::Credentials;
use crate::entry::{Entry, EntryKind};
use crate::envelope::Resources;
use crate::error::FormatError;
use crate::priors::MemoryPriors;
use crate::recovery::{repair_with_credentials, RepairReport};
use crate::trailer::TRAILER_FRAME_LEN;
use clap::{Parser, Subcommand};
use std::borrow::Cow;
use std::ffi::OsString;
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use zeroize::Zeroizing;

/// Reference decoder for `.lpk` archives.
#[derive(Debug, Parser)]
#[command(name = "lpk-decode", version, about)]
struct Cli {
    /// A prior file (for example a zstd dictionary) the archive needs; may be
    /// repeated. It is matched to the archive by the BLAKE3 of its content.
    #[arg(long = "prior", global = true, value_name = "FILE")]
    priors: Vec<PathBuf>,
    /// The password of an encrypted archive (visible in the process list; prefer
    /// `--password-file`).
    #[arg(
        long,
        global = true,
        value_name = "STR",
        conflicts_with = "password_file"
    )]
    password: Option<String>,
    /// A file holding the password; one trailing newline is not part of it.
    #[arg(long, global = true, value_name = "PATH")]
    password_file: Option<PathBuf>,
    /// The keyfile of an archive that uses one as a second factor; refused (exit 1) on an
    /// archive encrypted with a password alone.
    #[arg(long, global = true, value_name = "PATH")]
    keyfile: Option<PathBuf>,
    /// The decode memory limit in bytes (the reader's `Resources::memory`;
    /// default 2 GiB): an archive whose envelope declares more is refused when
    /// it is opened, naming the field, the needed and the allowed amounts.
    #[arg(long, global = true, value_name = "BYTES")]
    memory: Option<u64>,
    #[command(subcommand)]
    command: Command,
}

/// The tool's commands: what the command line names, and the typed form another
/// program hands to [`run_with_credentials`].
#[derive(Debug, Clone, PartialEq, Eq, Subcommand)]
pub enum Command {
    /// One line per entry: kind, size, path.
    List {
        /// The archive.
        archive: PathBuf,
    },
    /// Check every block and every entry; exit 1 on the first error.
    Verify {
        /// The archive.
        archive: PathBuf,
    },
    /// Write the archive's files and directories under a directory.
    Extract {
        /// The archive.
        archive: PathBuf,
        /// Where to extract; created if missing.
        dir: PathBuf,
    },
    /// Header, envelope, counts and generation.
    Info {
        /// The archive.
        archive: PathBuf,
    },
    /// Hash the data shards the recovery frames cover and report the damage; exit 1 if any.
    Check {
        /// The archive.
        archive: PathBuf,
    },
    /// Truncate the archive to the end of an earlier generation (an append is undone;
    /// the file is changed in place, no password is needed).
    Rollback {
        /// The archive.
        archive: PathBuf,
        /// The generation to keep (0 is the first write; `info` shows the latest).
        generation: u64,
    },
    /// Write a copy of the archive with the damaged shards rebuilt from its recovery frames.
    Repair {
        /// The archive.
        archive: PathBuf,
        /// The repaired copy; must not exist.
        out: PathBuf,
    },
}

impl Command {
    /// The archive the command works on.
    pub fn archive(&self) -> &Path {
        match self {
            Command::List { archive }
            | Command::Verify { archive }
            | Command::Extract { archive, .. }
            | Command::Info { archive }
            | Command::Check { archive }
            | Command::Rollback { archive, .. }
            | Command::Repair { archive, .. } => archive,
        }
    }
}

/// What [`run_with_credentials`] runs a [`Command`] with: the tool's global
/// options as typed values. The credentials are borrowed from the caller (a
/// value the format wipes on drop), never an argument string and never copied.
#[derive(Debug, Default)]
pub struct ToolOptions<'a> {
    /// The prior files the archive may need (each matched by the BLAKE3 of its content).
    pub priors: Vec<PathBuf>,
    /// The decode memory limit (`Resources::memory`); `None` for the default.
    pub memory: Option<u64>,
    /// The credentials of an encrypted archive; `None` opens it keyless.
    pub credentials: Option<&'a Credentials>,
    /// Applied to every archive the tool opens, after the priors (a full reader's decoders).
    pub hook: Option<OpenHook>,
}

const RESERVED: [&str; 6] = ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"];

fn is_reserved_device(component: &str) -> bool {
    // Windows ignores everything from the first dot on, and the spaces before it.
    let stem = component.split('.').next().unwrap_or(component);
    let upper = stem.trim_end_matches([' ', '.']).to_uppercase();
    if RESERVED.contains(&upper.as_str()) {
        return true;
    }
    for prefix in ["COM", "LPT"] {
        if let Some(d) = upper.strip_prefix(prefix) {
            let mut it = d.chars();
            if let (Some('1'..='9' | '\u{B9}' | '\u{B2}' | '\u{B3}'), None) = (it.next(), it.next())
            {
                return true;
            }
        }
    }
    false
}

/// The extraction tool's path policy on top of the format's path rules: a
/// component may not be a Windows device name (`CON`, `PRN`, `AUX`, `NUL`,
/// `COM1`-`COM9`, `COM` with a superscript 1, 2 or 3, `LPT1`-`LPT9`, `LPT`
/// with a superscript 1, 2 or 3, `CONIN$`, `CONOUT$`; in any case, with or
/// without an extension, and with spaces before the extension), contain `:`,
/// or end in a dot or a space.
pub fn check_extraction_path(path: &str) -> Result<(), FormatError> {
    let unsafe_path = |reason| FormatError::UnsafePath {
        path: path.to_string(),
        reason,
    };
    for component in path.split('/') {
        if component.contains(':') {
            return Err(unsafe_path("colon"));
        }
        if component.ends_with('.') || component.ends_with(' ') {
            return Err(unsafe_path("trailing dot or space"));
        }
        if is_reserved_device(component) {
            return Err(unsafe_path("reserved device name"));
        }
    }
    Ok(())
}

/// The device rule of [`check_extraction_path`] alone: a component may not be
/// a Windows device name (the same list, matched the same way). Refused with
/// `UnsafePath` and the reason "reserved device name".
pub fn check_reserved_device(path: &str) -> Result<(), FormatError> {
    if path.split('/').any(is_reserved_device) {
        return Err(FormatError::UnsafePath {
            path: path.to_string(),
            reason: "reserved device name",
        });
    }
    Ok(())
}

/// The tool extracts no symlink: a symlink entry is `SymlinkRefused`, any
/// other entry passes.
pub fn refuse_symlink(entry: &Entry) -> Result<(), FormatError> {
    if entry.kind == EntryKind::Symlink {
        return Err(FormatError::SymlinkRefused {
            path: entry.path.clone(),
        });
    }
    Ok(())
}

/// The tool never replaces anything: a file target that already exists (a
/// file, a directory, a symlink, even a dangling one) is an I/O error of kind
/// `AlreadyExists`, the error the tool's create-new open reports. Checking
/// first lets an extraction refuse before it writes anything; the open stays
/// create-new.
pub fn check_no_overwrite(target: &Path) -> Result<(), FormatError> {
    if std::fs::symlink_metadata(target).is_ok() {
        return Err(FormatError::from(std::io::Error::new(
            std::io::ErrorKind::AlreadyExists,
            format!("{}: already exists", target.display()),
        )));
    }
    Ok(())
}

/// Refuse a path one of whose parents is an entry that is not a directory
/// (such as a file `a` beside `a/b`): `UnsafePath` with the reason
/// "conflicting name", before anything is written. Missing parent
/// directories are created by the extraction.
pub fn check_conflicting_names(entries: &[Entry]) -> Result<(), FormatError> {
    let not_dirs: std::collections::HashSet<&str> = entries
        .iter()
        .filter(|e| e.kind != EntryKind::Directory)
        .map(|e| e.path.as_str())
        .collect();
    for e in entries {
        let conflict = e
            .path
            .match_indices('/')
            .any(|(i, _)| not_dirs.contains(&e.path[..i]));
        if conflict {
            return Err(FormatError::UnsafePath {
                path: e.path.clone(),
                reason: "conflicting name",
            });
        }
    }
    Ok(())
}

/// Called on every archive the tool opens, after the priors are set: how a
/// full reader registers the decoders this crate does not have (see
/// [`run_with`]).
pub type OpenHook = fn(&mut Archive<File>);

/// The key material the command line gave for an encrypted archive, and the
/// hook every opened archive goes through.
#[derive(Debug, Default)]
struct Keys<'a> {
    /// Owned when the command line read them, borrowed from the caller of
    /// [`run_with_credentials`] (no copy of a password is made here).
    credentials: Option<Cow<'a, Credentials>>,
    hook: Option<OpenHook>,
    /// The reader's limits (`--memory` sets the decode memory).
    resources: Resources,
}

impl<'a> From<ToolOptions<'a>> for Keys<'a> {
    fn from(o: ToolOptions<'a>) -> Self {
        let mut resources = Resources::default();
        if let Some(m) = o.memory {
            resources.memory = m;
        }
        Keys {
            credentials: o.credentials.map(Cow::Borrowed),
            hook: o.hook,
            resources,
        }
    }
}

fn credentials(cli: &mut Cli) -> Result<Keys<'static>, FormatError> {
    // The password string is moved out of the parsed arguments into a wiping
    // wrapper; the bytes handed on live in `Credentials`, which wipes them too.
    let given: Option<Zeroizing<String>> = cli.password.take().map(Zeroizing::new);
    let password = match (&given, &cli.password_file) {
        (Some(p), _) => Some(Zeroizing::new(p.as_bytes().to_vec())),
        (None, Some(f)) => {
            let mut b = Zeroizing::new(std::fs::read(f)?);
            if b.ends_with(b"\n") {
                b.pop();
                if b.ends_with(b"\r") {
                    b.pop();
                }
            }
            Some(b)
        }
        (None, None) => None,
    };
    let keyfile = match &cli.keyfile {
        Some(f) => Some(std::fs::read(f)?),
        None => None,
    };
    let credentials = match (password, keyfile) {
        (None, None) => None,
        (p, keyfile) => Some(Cow::Owned(Credentials {
            password: p.map(|mut p| std::mem::take(&mut *p)).unwrap_or_default(),
            keyfile,
        })),
    };
    let mut resources = Resources::default();
    if let Some(m) = cli.memory {
        resources.memory = m;
    }
    Ok(Keys {
        credentials,
        hook: None,
        resources,
    })
}

fn open(path: &Path, priors: &[PathBuf], keys: &Keys) -> Result<Archive<File>, FormatError> {
    let mut a = Archive::open_with(
        File::open(path)?,
        &keys.resources,
        keys.credentials.as_deref(),
    )?;
    if !priors.is_empty() {
        // The prior files are the caller's: named on the command line, each
        // filed under the BLAKE3 of its content.
        let mut store = MemoryPriors::new();
        for p in priors {
            store.insert(std::fs::read(p)?);
        }
        a.set_priors(Box::new(store));
    }
    if let Some(hook) = keys.hook {
        hook(&mut a);
    }
    Ok(a)
}

fn entries(a: &mut Archive<File>) -> Result<Vec<Entry>, FormatError> {
    let t = a.entry_table()?;
    t.table()?.iter().collect()
}

fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

/// Control characters (newlines included) as Rust-style escapes, so one entry is one line:
/// what `list` prints, shared with the `lpk` tool's listing so both escape the same way.
pub fn escape_path(p: &str) -> String {
    p.chars()
        .map(|c| {
            if c.is_control() {
                c.escape_default().to_string()
            } else {
                c.to_string()
            }
        })
        .collect()
}

/// `dir` with the archive path's components pushed one at a time (a `/` inside
/// one `join` argument is not converted under a `\\?\` prefix on Windows).
fn join_components(dir: &Path, path: &str) -> PathBuf {
    let mut p = dir.to_path_buf();
    for c in path.split('/') {
        p.push(c);
    }
    p
}

fn list(
    path: &Path,
    priors: &[PathBuf],
    keys: &Keys,
    out: &mut dyn Write,
) -> Result<(), FormatError> {
    let mut a = open(path, priors, keys)?;
    for e in entries(&mut a)? {
        let path = escape_path(&e.path);
        writeln!(out, "{}\t{}\t{}", e.kind.name(), e.size, path)?;
    }
    Ok(())
}

fn verify(
    path: &Path,
    priors: &[PathBuf],
    keys: &Keys,
    out: &mut dyn Write,
) -> Result<(), FormatError> {
    let mut a = open(path, priors, keys)?;
    let s = a.verify()?;
    if s.chunks_checked {
        writeln!(
            out,
            "ok: {} entries, {} chunks, {} blocks",
            s.entries, s.chunks, s.blocks
        )?;
    } else {
        writeln!(
            out,
            "ok (frame hashes only, chunks not checked without the password): {} entries",
            s.entries
        )?;
    }
    Ok(())
}

fn print_report(out: &mut dyn Write, r: &RepairReport) -> Result<(), FormatError> {
    writeln!(
        out,
        "recovery frames: {}, unusable: {}, damaged shards: {}, repaired shards: {}",
        r.frames, r.frames_unusable, r.shards_damaged, r.shards_repaired
    )?;
    Ok(())
}

fn check(path: &Path, keys: &Keys, out: &mut dyn Write) -> Result<(), FormatError> {
    let mut a = open(path, &[], keys)?;
    let r = a.check_recovery()?;
    print_report(out, &r)?;
    if r.shards_damaged > 0 || r.frames_unusable > 0 {
        return Err(FormatError::DamageFound {
            damaged: r.shards_damaged,
            unusable: r.frames_unusable,
        });
    }
    Ok(())
}

/// Removes a file the tool created, on the error path and on the panic path
/// alike (its `Drop`), unless disarmed once the file is complete: a file the
/// tool created and could not finish is removed (spec section 9).
struct Remove<'a> {
    path: &'a Path,
    armed: bool,
}

impl Remove<'_> {
    /// The file is complete: keep it.
    fn disarm(&mut self) {
        self.armed = false;
    }
}

impl Drop for Remove<'_> {
    fn drop(&mut self) {
        // The panic path: clean up, then the panic goes on. A file that cannot
        // be removed is not reported on either path: the call's own error or
        // panic is the one that matters.
        if self.armed {
            let _ = std::fs::remove_file(self.path);
        }
    }
}

/// The repair [`repair_cmd`] runs over the input and the new copy:
/// [`repair_with_credentials`] (a test runs it through a writer that panics
/// part-way).
type RepairFn = fn(
    File,
    File,
    &Resources,
    Option<&Credentials>,
) -> Result<(RepairReport, Option<FormatError>), FormatError>;

fn repair_cmd(
    path: &Path,
    target: &Path,
    keys: &Keys,
    out: &mut dyn Write,
) -> Result<(), FormatError> {
    repair_into(path, target, keys, out, repair_with_credentials)
}

fn repair_into(
    path: &Path,
    target: &Path,
    keys: &Keys,
    out: &mut dyn Write,
    repair: RepairFn,
) -> Result<(), FormatError> {
    let input = File::open(path)?;
    let file = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create_new(true)
        .open(target)?;
    // Armed only once the file is ours, as in `extract_file`; the handle moves
    // into the repair, so it is closed when the guard removes the file.
    let mut remove = Remove {
        path: target,
        armed: true,
    };
    let (report, unrepairable) = repair(input, file, &keys.resources, keys.credentials.as_deref())?;
    // The copy carries the repairs that were possible, unrepairable groups or
    // not; keep it.
    remove.disarm();
    print_report(out, &report)?;
    unrepairable.map_or(Ok(()), Err)
}

fn rollback_cmd(path: &Path, generation: u64, out: &mut dyn Write) -> Result<(), FormatError> {
    let mut file = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(path)?;
    let g = crate::archive::rollback(&mut file, generation)?;
    writeln!(
        out,
        "rolled back to generation {}: {} bytes",
        g.generation,
        g.end()
    )?;
    Ok(())
}

fn info(
    path: &Path,
    priors: &[PathBuf],
    keys: &Keys,
    out: &mut dyn Write,
) -> Result<(), FormatError> {
    let mut a = open(path, priors, keys)?;
    let h = *a.header();
    let t = *a.trailer();
    let e = a.index().envelope;
    let entries = if a.is_keyless() && !a.is_listable() {
        None
    } else {
        Some(a.entry_table()?.len())
    };
    let archive_len = t.index_offset + t.index_len + TRAILER_FRAME_LEN;
    writeln!(out, "format: {}.{}", h.version.major, h.version.minor)?;
    writeln!(out, "header flags: {:#x}", h.flags.bits())?;
    writeln!(out, "archive id: {}", hex(&h.archive_id))?;
    if let (Some(suite), Some(slot)) = (a.suite(), a.key_slot()) {
        writeln!(out, "encrypted: yes")?;
        writeln!(out, "listable: {}", a.is_listable())?;
        writeln!(out, "suite: {}", suite.name())?;
        writeln!(
            out,
            "argon2id: t={} m_kib={} p={}",
            slot.argon2.t, slot.argon2.m_kib, slot.argon2.p
        )?;
        writeln!(out, "keyfile required: {}", slot.keyfile_required)?;
    }
    writeln!(out, "generation: {}", t.generation)?;
    match a.history() {
        Ok(h) => writeln!(out, "chain length: {}", h.len())?,
        Err(e) => writeln!(out, "chain: error: {e}")?,
    }
    writeln!(out, "length: {archive_len} bytes")?;
    if let Some(n) = entries {
        writeln!(out, "entries: {n}")?;
    }
    if a.is_keyless() {
        writeln!(out, "index: sealed (a password is required)")?;
        writeln!(out, "recovery frames: {}", a.recovery_frames().len())?;
        return Ok(());
    }
    writeln!(out, "chunks: {}", a.chunks().len())?;
    writeln!(out, "blocks: {}", a.index().blocks.len())?;
    writeln!(out, "records: {}", a.index().records.is_some())?;
    writeln!(out, "recovery frames: {}", a.recovery_frames().len())?;
    writeln!(out, "priors: {}", a.priors().len())?;
    for id in a.priors() {
        writeln!(out, "prior: {}", hex(id))?;
    }
    writeln!(out, "merkle root: {}", hex(&a.index().merkle_root))?;
    writeln!(out, "envelope max_window: {}", e.max_window)?;
    writeln!(out, "envelope max_bwt_block: {}", e.max_bwt_block)?;
    writeln!(out, "envelope max_block_plain: {}", e.max_block_plain)?;
    writeln!(out, "envelope max_frame_payload: {}", e.max_frame_payload)?;
    writeln!(out, "envelope decode_memory: {}", e.decode_memory)?;
    writeln!(out, "envelope threads_hint: {}", e.threads_hint)?;
    Ok(())
}

/// Create the file at `target` (never replacing anything: `create_new`) and
/// write the entry into it. If this call created the file and cannot finish it
/// (an error, or a panic, which goes on after the removal), the file is
/// removed; a file that was already there is never touched.
fn extract_file(a: &mut Archive<File>, e: &Entry, target: &Path) -> Result<(), FormatError> {
    let file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(target)?;
    // Armed only once the file is ours: a create-new refused on an existing
    // file removes nothing. The writer owns the handle and is dropped before
    // the guard, so the file is closed when the guard removes it.
    let mut remove = Remove {
        path: target,
        armed: true,
    };
    let mut w = BufWriter::new(file);
    let result = a
        .extract(e, &mut w)
        .and_then(|()| w.flush().map_err(FormatError::from));
    drop(w);
    if result.is_ok() {
        remove.disarm();
    }
    result
}

fn extract(
    path: &Path,
    dir: &Path,
    priors: &[PathBuf],
    keys: &Keys,
    out: &mut dyn Write,
) -> Result<(), FormatError> {
    let mut a = open(path, priors, keys)?;
    let all = entries(&mut a)?;
    // Refuse before writing anything.
    for e in &all {
        refuse_symlink(e)?;
        check_extraction_path(&e.path)?;
    }
    check_conflicting_names(&all)?;
    std::fs::create_dir_all(dir)?;
    let (mut files, mut dirs) = (0u64, 0u64);
    for e in &all {
        let target = join_components(dir, &e.path);
        match e.kind {
            EntryKind::Directory => {
                std::fs::create_dir_all(&target)?;
                dirs += 1;
            }
            EntryKind::File => {
                if let Some(parent) = target.parent() {
                    std::fs::create_dir_all(parent)?;
                }
                extract_file(&mut a, e, &target)?;
                files += 1;
            }
            EntryKind::Symlink => {}
        }
    }
    writeln!(out, "extracted {files} files, {dirs} directories")?;
    Ok(())
}

/// Run the tool with `args` (the first is the program name); returns the exit
/// status: 0 on success, 1 on an archive or I/O error, 2 on a usage error.
pub fn run<I, T>(args: I, out: &mut dyn Write, err: &mut dyn Write) -> i32
where
    I: IntoIterator<Item = T>,
    T: Into<OsString> + Clone,
{
    run_inner(args, out, err, None)
}

/// [`run`] with `hook` applied to every archive the tool opens (after the
/// priors): a full reader registers its decoders there (for example revision
/// 1.1's `jpeg-reconstruct`), and the tool's own policy (extraction refusals,
/// listing, verification, exit status) stays as it is.
pub fn run_with<I, T>(args: I, out: &mut dyn Write, err: &mut dyn Write, hook: OpenHook) -> i32
where
    I: IntoIterator<Item = T>,
    T: Into<OsString> + Clone,
{
    run_inner(args, out, err, Some(hook))
}

fn run_inner<I, T>(args: I, out: &mut dyn Write, err: &mut dyn Write, hook: Option<OpenHook>) -> i32
where
    I: IntoIterator<Item = T>,
    T: Into<OsString> + Clone,
{
    let mut cli = match Cli::try_parse_from(args) {
        Ok(c) => c,
        Err(e) => {
            let code = if e.use_stderr() { 2 } else { 0 };
            let text = e.to_string();
            let sink: &mut dyn Write = if code == 0 { out } else { err };
            let _ = sink.write_all(text.as_bytes());
            return code;
        }
    };
    let keys = match credentials(&mut cli) {
        Ok(k) => Keys { hook, ..k },
        Err(e) => {
            let _ = writeln!(err, "error: {e}");
            return 1;
        }
    };
    if cli.keyfile.is_some() {
        if let Some(refusal) = unneeded_keyfile(cli.command.archive()) {
            let _ = writeln!(err, "error: {refusal}");
            return 1;
        }
    }
    match run_command(&cli.command, &cli.priors, &keys, out) {
        Ok(()) => 0,
        Err(e) => {
            let _ = writeln!(err, "error: {e}");
            1
        }
    }
}

/// The refusal of a `--keyfile` on an archive encrypted with a password alone, as `lpk` refuses
/// it (`UnneededKeyfile`): only the header and the key slot are read. A plain archive, or one
/// whose header or key slot cannot be read, passes, and the command reports it.
fn unneeded_keyfile(archive: &Path) -> Option<String> {
    let mut file = File::open(archive).ok()?;
    let header = crate::Header::read(&mut file).ok()?;
    if !header.flags.contains(crate::HeaderFlags::ENCRYPTED) {
        return None;
    }
    match crate::read_key_slot(&mut file) {
        Ok((slot, _)) if !slot.keyfile_required => Some(format!(
            "{}: the archive's key slot takes no keyfile; --keyfile is not needed",
            archive.display()
        )),
        _ => None,
    }
}

/// Run one typed [`Command`] with typed [`ToolOptions`] and return the tool's
/// own error: the entry for a program that already holds the credentials as a
/// value (the `lpk` tool), so no password passes through an argument string
/// and the caller classifies the [`FormatError`] itself. The tool's policy
/// (extraction refusals, listing, verification, what is printed to `out`) is
/// exactly that of [`run`]; the command line's credential reading and the exit
/// codes are the caller's.
pub fn run_with_credentials(
    command: &Command,
    options: ToolOptions<'_>,
    out: &mut dyn Write,
) -> Result<(), FormatError> {
    let mut options = options;
    let priors = std::mem::take(&mut options.priors);
    let keys = Keys::from(options);
    run_command(command, &priors, &keys, out)
}

fn run_command(
    command: &Command,
    priors: &[PathBuf],
    keys: &Keys,
    out: &mut dyn Write,
) -> Result<(), FormatError> {
    match command {
        Command::List { archive } => list(archive, priors, keys, out),
        Command::Verify { archive } => verify(archive, priors, keys, out),
        Command::Extract { archive, dir } => extract(archive, dir, priors, keys, out),
        Command::Info { archive } => info(archive, priors, keys, out),
        Command::Check { archive } => check(archive, keys, out),
        Command::Rollback {
            archive,
            generation,
        } => rollback_cmd(archive, *generation, out),
        Command::Repair {
            archive,
            out: target,
        } => repair_cmd(archive, target, keys, out),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{EntryFlags, Writer, WriterOptions};
    use std::io::{Seek, SeekFrom};

    /// Passes the first `left` bytes on to `inner`, then panics on the next write.
    struct PanicAfter<W> {
        inner: W,
        left: usize,
    }

    impl<W: Write> Write for PanicAfter<W> {
        fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
            assert!(self.left > 0, "test hook: the copy panics mid-write");
            let n = self.inner.write(&buf[..buf.len().min(self.left)])?;
            self.left -= n;
            Ok(n)
        }

        fn flush(&mut self) -> std::io::Result<()> {
            self.inner.flush()
        }
    }

    impl<W: Seek> Seek for PanicAfter<W> {
        fn seek(&mut self, pos: SeekFrom) -> std::io::Result<u64> {
            self.inner.seek(pos)
        }
    }

    /// The tool's repair, its copy written through a [`PanicAfter`] of 4 KiB.
    fn repair_panicking_mid_copy(
        input: File,
        out: File,
        resources: &Resources,
        credentials: Option<&Credentials>,
    ) -> Result<(RepairReport, Option<FormatError>), FormatError> {
        let out = PanicAfter {
            inner: out,
            left: 4096,
        };
        repair_with_credentials(input, out, resources, credentials)
    }

    #[test]
    fn a_panic_mid_repair_removes_the_copy_then_goes_on() {
        let t = tempfile::tempdir().unwrap();
        let p = t.path().join("a.lpk");
        let mut w = Writer::new(File::create(&p).unwrap(), WriterOptions::default()).unwrap();
        let data: Vec<u8> = (0..20_000u32).map(|i| (i % 251) as u8).collect();
        w.add_file("a", EntryFlags::EMPTY, 0, &mut data.as_slice())
            .unwrap();
        w.finish().unwrap();
        let copy = t.path().join("copy.lpk");
        let r = std::panic::catch_unwind(|| {
            let keys = Keys::default();
            repair_into(&p, &copy, &keys, &mut Vec::new(), repair_panicking_mid_copy)
        });
        let payload = r.expect_err("the panic did not go on");
        assert_eq!(
            payload.downcast_ref::<&str>(),
            Some(&"test hook: the copy panics mid-write")
        );
        assert!(
            !copy.exists(),
            "a partial copy of {} bytes was left",
            std::fs::metadata(&copy).map_or(0, |m| m.len())
        );
    }
}
