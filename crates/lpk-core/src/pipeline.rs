//! The pipeline: the fixed stage order `classify -> peel -> fold -> model -> seal` as a struct,
//! and the one code path that turns a directory tree into an archive.
//!
//! Peel (turn one input stream into a peeled stream plus a reconstruction record; the JPEG peel
//! is the first, [`crate::peel`]) runs in the Fast model on the inputs of the classes a stage
//! applies to; Fold (deduplicate and delta across streams; it runs on the peeled streams, never
//! on the raw inputs) installs its chunker and dedup in the writer ([`crate::fold`]; the Fast and
//! Balanced pipelines run [`Dedup`] by default).
//! [`archive_store`](crate::archive_store) and [`archive_fast`](crate::archive_fast) are thin
//! fronts over [`Pipeline::run`].
//!
//! Blocks are encoded one after the other; parallel encoding needs the writer to hold blocks in
//! flight and comes with a later task.

use std::collections::HashSet;
use std::io::{BufWriter, Read, Seek, Write};
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use lpk_format::prefetch::{NextFileError, OpenFn, Prefetch, PrefetchOptions};
use lpk_format::{
    Archive, Chunker, Credentials, Encoded, EntryKind, FormatError, Graph, GraphResources, Step,
    Writer, WriterOptions, WriterSummary,
};

use crate::balanced::{BalancedEncoder, BalancedHandle, BalancedOptions, BalancedSummary};
use crate::classify::Class;
use crate::cluster::{cluster, DictionaryKind};
use crate::error::CoreError;
use crate::fast::{resolve_threads, stored_by_class};
use crate::fast::{FastHandle, FastOptions, FastSummary, ZstdEncoder};
use crate::fold::ordering::{order_cluster, FileOrder};
use crate::fold::versions::{RootSpec, Versions};
use crate::fold::{Dedup, FoldStage};
use crate::ingest::{
    file_identity, validate_input, walk_sources_with, walk_with, IngestOptions, Input, Sources,
};
use crate::memory::{
    window_for, Budget, DeflateMemory, EncoderMemory, MemoryPlan, ModelInputs, BALANCED_CEILING,
    FAST_CEILING, STORE_CEILING,
};
use crate::peel::deflate::pool::{Job, Outcome, Pool, PoolSummary};
use crate::peel::deflate::stage::{
    commit, peel_file, Context, Failure, Published, Settings, Source as PeelSource, Waste,
};
use crate::peel::deflate::{DeflatePeel, PartEncoder};
use crate::peel::{JpegPeel, PeelPlan, PeelStage, PeelSummary};
use crate::progress::{Monitor, Reporter, Stage};
use crate::source::Source;
use crate::store::{create_new_and_run, StoreOptions, SyncFn, OUT_BUF};

/// The classify stage: how the tree is walked; the classifier and the clustering run on what the
/// walk found (when the model stage wants them).
#[derive(Debug, Clone, Default)]
pub struct ClassifyStage {
    /// How the tree is walked.
    pub ingest: IngestOptions,
}

/// The model stage: how blocks are coded.
#[derive(Debug, Clone)]
pub enum ModelStage {
    /// Every block stored, entries in walk order (no classification).
    Store,
    /// The Fast tier: classes, clusters, zstd with a long window. (Balanced comes later.) The
    /// `ingest` field of the options is not used here; the classify stage's is.
    Fast(FastOptions),
    /// The Balanced tier: the Fast tier's classes and clusters, LZMA or zstd per block by a trial
    /// on a sample. The `ingest` field of the options is not used here either.
    Balanced(BalancedOptions),
}

/// The seal stage: the writer's settings (chunking, block size, recovery, encryption). The
/// writer's encoder is the model stage's business: for `Fast` it is replaced, and the block size
/// of the `Fast` options wins.
#[derive(Debug, Default)]
pub struct SealOptions {
    /// The writer's settings. `chunk_size` and `dedup` are set by the fold stage when there is
    /// one (see [`Pipeline::fold`]) and are used as given only without it. `encode_threads` and
    /// `threads_hint` are set by the run from the memory budget ([`crate::memory`]).
    pub writer: WriterOptions,
    /// The memory budget in bytes (`--memory`); `None` is the tier's default,
    /// `min(ceiling, half of the physical memory)` ([`crate::memory::Budget`]). A budget below
    /// what one block in flight needs is refused (`InvalidOption`, naming the figure).
    pub memory: Option<u64>,
    /// An append's old archive for the memory model: its chunks, entries and path bytes.
    pub(crate) base: (u64, u64, u64),
    /// Peel stages an append dropped for the archive's revision (design 3.8).
    pub(crate) dropped: Vec<&'static str>,
}

/// Wall time per stage.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct StageTimings {
    /// Walking the tree.
    pub walk: Duration,
    /// Classifying and clustering.
    pub classify: Duration,
    /// Peel stages (reading the inputs they apply to, peeling, verifying).
    pub peel: Duration,
    /// The fold stage (zero: its work is done inside the writer's calls, counted in `model`;
    /// the file ordering is a sort and is not timed).
    pub fold: Duration,
    /// Reading the files and encoding blocks (the writer's `add_*` calls).
    pub model: Duration,
    /// Closing: index, records, recovery, trailer, sync.
    pub seal: Duration,
}

/// What a pipeline run did.
#[derive(Debug, Clone)]
pub struct RunSummary {
    /// The writer's counts.
    pub writer: WriterSummary,
    /// The Fast encoder's counts (`None` for the store model).
    pub fast: Option<FastSummary>,
    /// The Balanced encoder's counts (`None` unless the Balanced model ran).
    pub balanced: Option<BalancedSummary>,
    /// What the peel stages did (empty for the store model, which does not peel).
    pub peel: PeelSummary,
    /// Wall time per stage.
    pub timings: StageTimings,
    /// The thread budget the run resolved (`threads` of the tier's options, the machine's
    /// logical cores when unset).
    pub threads: usize,
    /// Blocks the writer encoded at once: `threads`, capped by the memory budget
    /// ([`RunSummary::memory`]).
    pub blocks_in_flight: usize,
    /// The memory budget, its source, the model's `per_block` and `fixed` figures and the blocks
    /// in flight they allow (1: the sequential path, no I/O threads).
    pub memory: MemoryPlan,
    /// I/O threads beside the encode threads: a reader thread reading files ahead and a write
    /// thread writing the archive file, each started only when more than one block is in
    /// flight (one block in flight is the sequential path: one thread does everything), the
    /// write thread only for an archive file (`run_file`, `append_file`). They mostly wait on
    /// I/O; 0, 1 or 2.
    pub io_threads: usize,
    /// The most threads that may cut a read-ahead segment, then hash its chunks and copy
    /// them into the block (E2-24), the feeding thread included: 1 with one block in flight
    /// or without a reader thread, else the blocks in flight capped at
    /// [`lpk_format::writer::MAX_HASH_THREADS`]. An upper bound: a segment with few chunk
    /// bytes, or a run whose files are all read whole for a peel, uses fewer; the threads are
    /// scoped to one segment at a time.
    pub hash_threads: usize,
    /// The Deflate peel pool's figures and counters (`workers` 0: no pool; design
    /// `docs/notes/e2-10-peel-pool-design.md`).
    pub peel_pool: PoolSummary,
}

/// [`RunSummary::hash_threads`] for `blocks_in_flight`, with or without a reader thread.
fn hash_threads(blocks_in_flight: usize, reader: bool) -> usize {
    if !reader {
        return 1;
    }
    blocks_in_flight.clamp(1, lpk_format::writer::MAX_HASH_THREADS)
}

/// The stages in order.
pub struct Pipeline {
    /// Walk and classify.
    pub classify: ClassifyStage,
    /// Peel stages: the first that applies to an input's class peels it (Fast and Balanced
    /// models only).
    pub peel: Vec<Box<dyn PeelStage>>,
    /// The Deflate peel (design `docs/notes/e2-10-11-design.md`, section 3), with its own write
    /// path beside `peel`: on by default in Balanced, off in Fast; refused with the store model.
    /// When set the header's `version_minor` is 2 (revision 1.2).
    pub deflate: Option<DeflatePeel>,
    /// The fold stage (chunker and dedup); `None` keeps the writer's fixed chunker, no dedup. A
    /// fold stage sets the writer's `chunk_size` (the longest chunk its chunker makes), so the
    /// `chunk_size` of [`SealOptions`] is overridden whenever this is `Some`.
    pub fold: Option<Box<dyn FoldStage>>,
    /// How blocks are coded.
    pub model: ModelStage,
    /// The writer's settings.
    pub seal: SealOptions,
    /// The run's progress observer and cancel token ([`crate::progress`]): events per
    /// stage, rate-limited, and a token polled between files and blocks; a cancelled run
    /// fails with [`CoreError::Cancelled`] and cleans up as a failure does.
    pub monitor: Monitor,
}

impl std::fmt::Debug for Pipeline {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Pipeline")
            .field("classify", &self.classify)
            .field("peel", &self.peel)
            .field("deflate", &self.deflate)
            .field("fold", &self.fold)
            .field("model", &self.model)
            .field("seal", &self.seal)
            .field("monitor", &self.monitor)
            .finish()
    }
}

/// An encoder built (and validated) before any output exists.
pub(crate) enum Prepared {
    Store,
    Fast(ZstdEncoder, FastHandle),
    Balanced(BalancedEncoder, BalancedHandle),
}

impl Pipeline {
    /// The store pipeline with the writer settings of `options`.
    pub fn store(options: StoreOptions) -> Self {
        let mut writer = options.writer;
        writer.encode_threads = resolve_threads(options.threads);
        Pipeline {
            classify: ClassifyStage {
                ingest: options.ingest,
            },
            peel: Vec::new(),
            deflate: None,
            fold: None,
            model: ModelStage::Store,
            seal: SealOptions {
                writer,
                memory: None,
                base: (0, 0, 0),
                dropped: Vec::new(),
            },
            monitor: Monitor::default(),
        }
    }

    /// The Fast pipeline, with the JPEG peel (reading whole inputs up to
    /// [`FastOptions::jpeg_max_file`]); the Deflate peel is off (set [`Pipeline::deflate`]).
    pub fn fast(options: FastOptions) -> Self {
        Pipeline {
            classify: ClassifyStage {
                ingest: options.ingest,
            },
            peel: vec![Box::new(JpegPeel {
                max_file: options.jpeg_max_file,
                ..JpegPeel::default()
            })],
            deflate: None,
            fold: Some(Box::new(Dedup::default())),
            model: ModelStage::Fast(options),
            seal: SealOptions::default(),
            monitor: Monitor::default(),
        }
    }

    /// The Balanced pipeline, with the JPEG peel and the Deflate peel.
    pub fn balanced(options: BalancedOptions) -> Self {
        Pipeline {
            classify: ClassifyStage {
                ingest: options.ingest,
            },
            peel: vec![Box::new(JpegPeel {
                max_file: options.jpeg_max_file,
                ..JpegPeel::default()
            })],
            deflate: Some(DeflatePeel {
                png_filter: true,
                ..DeflatePeel::default()
            }),
            fold: Some(Box::new(Dedup::default())),
            model: ModelStage::Balanced(options),
            seal: SealOptions::default(),
            monitor: Monitor::default(),
        }
    }

    /// Drop the stages the archive's revision `minor` does not allow (the PNG row-filter
    /// re-encoding needs 4, the BWT stage 3,
    /// the Deflate stage 2, the JPEG stage 1; design 3.8, amending D-56 (3)); the summary names
    /// them. The BWT stage is turned off on the encoder `prepared` built from the options too.
    fn restrict_to_revision(&mut self, prepared: &mut Prepared, minor: u16) {
        let mut dropped = Vec::new();
        if minor < 4 {
            if let Some(d) = self.deflate.as_mut().filter(|d| d.png_filter) {
                d.png_filter = false;
                dropped.push("png-filter");
            }
        }
        if minor < 3 {
            if let (ModelStage::Balanced(o), Prepared::Balanced(e, _)) = (&mut self.model, prepared)
            {
                if o.bwt {
                    o.bwt = false;
                    e.disable_bwt();
                    dropped.push("bwt");
                }
            }
        }
        if minor < 2 && self.deflate.take().is_some() {
            dropped.push("deflate");
        }
        if minor < 1 && !self.peel.is_empty() {
            self.peel.clear();
            dropped.push("jpeg");
        }
        self.seal.dropped = dropped;
    }

    /// Validate the options and build the encoder, before any output exists. The store model
    /// runs no peel stage: a set [`Pipeline::deflate`] is refused there (`InvalidOption`).
    fn prepare(&self) -> Result<Prepared, CoreError> {
        if matches!(self.model, ModelStage::Store) && self.deflate.is_some() {
            return Err(CoreError::InvalidOption(
                "the store model runs no peel stage: the Deflate peel needs --fast or --balanced"
                    .into(),
            ));
        }
        match &self.model {
            ModelStage::Store => Ok(Prepared::Store),
            ModelStage::Fast(o) => {
                let (e, h) = ZstdEncoder::new(o.level, o.window_log, &o.dictionaries, o.gate)?;
                Ok(Prepared::Fast(e, h))
            }
            ModelStage::Balanced(o) => {
                let (e, h) = BalancedEncoder::new(o)?;
                Ok(Prepared::Balanced(e, h))
            }
        }
    }

    /// Walk `root` and write the archive to `out`.
    pub fn run(self, root: &Path, out: impl Write) -> Result<RunSummary, CoreError> {
        self.run_sources(&Sources::contents_of(root), out)
    }

    /// Walk `sources` ([`walk_sources`](crate::walk_sources): every root under its name,
    /// the excluded entries left out) and write the archive to `out`.
    pub fn run_sources(self, sources: &Sources, out: impl Write) -> Result<RunSummary, CoreError> {
        let prepared = self.prepare()?;
        let monitor = self.monitor.clone();
        let rep = monitor.reporter();
        let t = Instant::now();
        let inputs = walk_sources_with(sources, &self.classify.ingest, &rep)?;
        self.run_inputs(
            inputs,
            RootSpec::of_sources(sources),
            out,
            None,
            prepared,
            t.elapsed(),
            new_archive(),
            &rep,
        )
        .map_err(|e| rep.map_cancelled(e))
    }

    /// [`run_sources`](Self::run_sources) over a sample: the files in walk order until `budget`
    /// bytes, the one that crosses it cut to what remains and every later file left out. Every
    /// file's read is capped at its walk-time length (or the remainder), so at most `budget`
    /// bytes are read whatever the files do meanwhile, and nothing is written but `out`. Also
    /// returns the bytes sampled.
    pub fn run_sources_capped(
        self,
        sources: &Sources,
        budget: u64,
        out: impl Write,
    ) -> Result<(RunSummary, u64), CoreError> {
        let prepared = self.prepare()?;
        let monitor = self.monitor.clone();
        let rep = monitor.reporter();
        let t = Instant::now();
        let mut inputs = walk_sources_with(sources, &self.classify.ingest, &rep)?;
        let mut left = budget;
        inputs.retain_mut(|i| {
            if i.kind != EntryKind::File {
                return true;
            }
            if left == 0 {
                return false;
            }
            i.len = i.len.min(left);
            i.capped = true;
            left -= i.len;
            true
        });
        let sampled = budget - left;
        let summary = self
            .run_inputs(
                inputs,
                RootSpec::of_sources(sources),
                out,
                None,
                prepared,
                t.elapsed(),
                new_archive(),
                &rep,
            )
            .map_err(|e| rep.map_cancelled(e))?;
        Ok((summary, sampled))
    }

    /// Walk `root` and append its entries as the next generation of `existing` (spec section
    /// 15): `out` is the same archive opened for writing and positioned at its end
    /// ([`Writer::append`]'s contract; the caller syncs). A path that exists is replaced. The
    /// stages run as in [`run`](Self::run) (a peeled file's record joins the archive's records);
    /// `existing` must be open with `credentials` when it is encrypted, and its reader is read
    /// lazily between writes (old block graphs, [`Writer::append`]), so it must not share a file
    /// position with `out`: a separately opened handle on the same file is fine. The archive's
    /// own revision applies: the append runs only the peel stages its header `version_minor`
    /// allows (the Deflate peel needs 2, the JPEG peel 1) and names the others in
    /// [`PeelSummary::dropped_stages`].
    pub fn append<R: Read + Seek + 'static, W: Write>(
        mut self,
        root: &Path,
        mut existing: Archive<R>,
        out: W,
        credentials: Option<&Credentials>,
    ) -> Result<RunSummary, CoreError> {
        let mut prepared = self.prepare()?;
        self.restrict_to_revision(&mut prepared, existing.header().version.minor);
        let paths = old_paths(&mut existing)?;
        self.seal.base = base_inventory(&existing, &paths);
        let monitor = self.monitor.clone();
        let rep = monitor.reporter();
        let t = Instant::now();
        let inputs = walk_with(root, &self.classify.ingest, &rep)?;
        let opener: Opener<'_, W> = Box::new(move |out, wopts, minor, chunker| {
            if existing.header().version.minor < minor {
                return Err(FormatError::BadOptions {
                    reason: "version_minor",
                }
                .into());
            }
            Ok(match chunker {
                Some(c) => Writer::append_with_chunker(existing, out, wopts, credentials, c)?,
                None => Writer::append(existing, out, wopts, credentials)?,
            })
        });
        self.run_inputs(
            inputs,
            RootSpec::Children(String::new()),
            out,
            None,
            prepared,
            t.elapsed(),
            opener,
            &rep,
        )
        .map_err(|e| rep.map_cancelled(e))
    }

    /// Like [`append`](Self::append), on the archive at `archive_path` in place, with the
    /// guarantees of [`run_file`](Self::run_file): the archive is left out of its own walk
    /// (by file identity, when `root` holds it), the data is synced before the new trailer,
    /// and a failed append (an error, or a panic in a stage, which is re-raised) cuts the file
    /// back to its original length, so the archive stays at the generation it had; when that
    /// cut itself fails the error is [`CoreError::AppendLeftCut`], naming both causes and the
    /// length a rollback restores. The new generation is a snapshot of `root` (spec section
    /// 15): every path of the old entry table that `root` no longer has is deleted from the
    /// entry table (its chunks stay), the rest is replaced or kept. An encrypted archive needs
    /// its `credentials` (a keyless open is refused with `AppendNeedsCredentials`, a wrong
    /// password with `WrongKey`, both before the file is opened for writing). Invalid options
    /// are refused before anything is touched.
    pub fn append_file(
        mut self,
        root: &Path,
        archive_path: &Path,
        credentials: Option<&Credentials>,
    ) -> Result<RunSummary, CoreError> {
        let mut prepared = self.prepare()?;
        let start = Instant::now();
        let io = |e| CoreError::io(archive_path, e);
        let mut existing = Archive::open_with(
            std::fs::File::open(archive_path).map_err(io)?,
            &lpk_format::Resources::default(),
            credentials,
        )?;
        if existing.is_keyless() {
            return Err(FormatError::AppendNeedsCredentials.into());
        }
        self.restrict_to_revision(&mut prepared, existing.header().version.minor);
        let old_paths: Vec<String> = old_paths(&mut existing)?;
        self.seal.base = base_inventory(&existing, &old_paths);
        // The handle that cuts the file back: a plain write handle (an append-mode handle
        // cannot truncate on Windows), opened before anything is written, and the length it
        // restores read from it.
        let mut restore = Restore::open(archive_path)?;
        let file = std::fs::OpenOptions::new()
            .append(true)
            .open(archive_path)
            .map_err(io)?;
        let own_id = file_identity(&file).map_err(io)?;
        let sync_file = file.try_clone().map_err(io)?;
        let monitor = self.monitor.clone();
        let rep = monitor.reporter();
        let r = (|| {
            let mut inputs = walk_with(root, &self.classify.ingest, &rep)?;
            inputs.retain(|i| i.identity != Some(own_id));
            let kept: HashSet<&str> = inputs.iter().map(|i| i.path.as_str()).collect();
            let deleted: Vec<String> = old_paths
                .iter()
                .filter(|p| !kept.contains(p.as_str()))
                .cloned()
                .collect();
            let opener: Opener<'_, std::fs::File> = Box::new(move |out, wopts, minor, chunker| {
                let pipelined = wopts.encode_threads > 1;
                if existing.header().version.minor < minor {
                    return Err(FormatError::BadOptions {
                        reason: "version_minor",
                    }
                    .into());
                }
                let mut w = match chunker {
                    Some(c) => Writer::append_with_chunker(existing, out, wopts, credentials, c)?,
                    None => Writer::append(existing, out, wopts, credentials)?,
                };
                for p in &deleted {
                    w.delete_path(p)?;
                }
                // Above one block in flight writing overlaps the cut: a write thread.
                Ok(if pipelined { w.with_write_thread() } else { w })
            });
            let sync: SyncFn = Box::new(move || sync_file.sync_data());
            self.run_inputs(
                inputs,
                RootSpec::Children(String::new()),
                file,
                Some(sync),
                prepared,
                start.elapsed(),
                opener,
                &rep,
            )
        })()
        .map_err(|e| rep.map_cancelled(e));
        // The writer (and its buffer) is gone by now: whatever reached the file past the old
        // trailer is cut off. A panic inside the closure unwinds through `restore`'s Drop.
        match r {
            Ok(s) => {
                restore.disarm();
                Ok(s)
            }
            Err(cause) => match restore.truncate() {
                Ok(()) => Err(cause),
                Err(truncation) => Err(CoreError::AppendLeftCut {
                    path: archive_path.to_path_buf(),
                    cause: Box::new(cause),
                    kept: restore.len,
                    truncation,
                }),
            },
        }
    }

    /// Like [`run`](Self::run), writing to a new file at `archive_path` with the guarantees of
    /// `archive_store_file`: create-new, the output left out of its own archive, data synced
    /// before the trailer, a failed write (an error, or a panic, which is re-raised) removes the
    /// file. Invalid options are refused before the file exists. The walk time then includes
    /// creating the file.
    pub fn run_file(self, root: &Path, archive_path: &Path) -> Result<RunSummary, CoreError> {
        self.run_file_sources(&Sources::contents_of(root), archive_path)
    }

    /// [`run_file`](Self::run_file) over [`Sources`]: every root under its name, the
    /// excluded entries left out ([`walk_sources`](crate::walk_sources)).
    pub fn run_file_sources(
        self,
        sources: &Sources,
        archive_path: &Path,
    ) -> Result<RunSummary, CoreError> {
        let prepared = self.prepare()?;
        let ingest = self.classify.ingest;
        let monitor = self.monitor.clone();
        let rep = monitor.reporter();
        let start = Instant::now();
        create_new_and_run(
            sources,
            archive_path,
            &ingest,
            &rep,
            |inputs, file, sync| {
                self.run_inputs(
                    inputs,
                    RootSpec::of_sources(sources),
                    file,
                    Some(sync),
                    prepared,
                    start.elapsed(),
                    new_archive_file(),
                    &rep,
                )
            },
        )
        .map_err(|e| rep.map_cancelled(e))
    }

    /// Run the stages over already-walked inputs; `opener` opens the writer (a new archive, or
    /// an append). `rep` receives a `Peel` or `Encode` event per file and the `Seal` events,
    /// and is polled for cancellation before each file and before the seal.
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn run_inputs<W: Write>(
        self,
        inputs: Vec<Input>,
        roots: RootSpec,
        out: W,
        sync: Option<SyncFn>,
        prepared: Prepared,
        walk_time: Duration,
        opener: Opener<'_, W>,
        rep: &Arc<Reporter>,
    ) -> Result<RunSummary, CoreError> {
        let mut timings = StageTimings {
            walk: walk_time,
            ..StageTimings::default()
        };
        let Pipeline {
            model,
            seal,
            peel,
            deflate,
            fold,
            ..
        } = self;
        let dropped = seal.dropped;
        let bwt_on = matches!(&model, ModelStage::Balanced(o) if o.bwt);
        let mut wopts = seal.writer;
        let source = Source::new();
        let (files, path_bytes, input_bytes) = inventory(&inputs);
        rep.totals(
            Some(inputs.iter().filter(|i| i.kind == EntryKind::File).count() as u64),
            None,
        );
        let (base_chunks, base_entries, base_paths) = seal.base;
        let (files, path_bytes) = (files + base_entries, path_bytes + base_paths);
        let recovery = crate::memory::recovery_memory(&wopts.recovery);
        match (model, prepared) {
            (ModelStage::Store, Prepared::Store) => {
                let threads = wopts.encode_threads.max(1);
                let model = ModelInputs {
                    block_size: wopts.block_size,
                    chunk_size: wopts.chunk_size,
                    avg_chunk: wopts.chunk_size,
                    encoder: EncoderMemory::Store,
                    peel_max_file: None,
                    deflate: None,
                    entries: files,
                    path_bytes,
                    input_bytes,
                    prefetch: PrefetchOptions::default(),
                    recovery,
                    base_chunks,
                };
                let plan = model.plan(Budget::resolve(seal.memory, STORE_CEILING), threads)?;
                let in_flight = plan.blocks_in_flight;
                wopts.encode_threads = in_flight;
                wopts.threads_hint = model.threads_hint(STORE_CEILING);
                let mut writer = open_writer(out, wopts, sync, 0, fold.as_deref(), opener)?;
                let t = Instant::now();
                let mut reads = ReadAhead::spawn(
                    inputs.iter().filter(|i| i.kind == EntryKind::File),
                    in_flight > 1,
                    rep,
                )?;
                let io_threads = reads.threads() + usize::from(writer.has_write_thread());
                let mut fed = Fed::default();
                for input in &inputs {
                    rep.check()?;
                    validate_input(input)?;
                    match input.kind {
                        EntryKind::Directory => {
                            writer.add_directory(&input.path, input.flags, input.mtime_ns)?;
                        }
                        EntryKind::Symlink => add_symlink(&mut writer, input)?,
                        EntryKind::File => {
                            reads.add_file(&mut writer, input)?;
                            fed.note(rep, Stage::Encode, input.len, &writer);
                        }
                    }
                }
                timings.model = t.elapsed();
                let t = Instant::now();
                let writer = seal_stage(rep, &fed, writer)?;
                timings.seal = t.elapsed();
                Ok(RunSummary {
                    writer,
                    fast: None,
                    balanced: None,
                    peel: PeelSummary::default(),
                    timings,
                    threads,
                    blocks_in_flight: in_flight,
                    memory: plan,
                    io_threads,
                    hash_threads: hash_threads(in_flight, reads.threads() > 0),
                    peel_pool: PoolSummary::default(),
                })
            }
            (model, prepared) => {
                let (encoder, block_size, soft, steer, finish, threads, memory, part): Tier =
                    match (model, prepared) {
                        (ModelStage::Fast(o), Prepared::Fast(e, h)) => {
                            let h2 = h.clone();
                            let part = deflate
                                .as_ref()
                                .map(|d| PartEncoder::fast(&o, d.plain_limit()))
                                .transpose()?;
                            let threads = resolve_threads(o.threads);
                            let (dictionaries, dictionary_bytes) = match &o.dictionaries {
                                crate::DictionaryPolicy::None => (0, 0),
                                crate::DictionaryPolicy::Provided(set) => {
                                    set.iter().fold((0u64, 0u64), |(n, b), (_, _, d)| {
                                        (n + 1, b + d.len() as u64)
                                    })
                                }
                            };
                            let enc = EncoderMemory::Zstd {
                                level: o.level,
                                window_log: window_for(o.window_log, o.block_size),
                                dictionaries,
                                dictionary_bytes,
                            };
                            (
                                Box::new(e),
                                o.block_size,
                                None,
                                Box::new(move |c, d| h.set_hint(c, d)),
                                Box::new(move |peel| {
                                    let mut f = h2.summary();
                                    f.peel = peel;
                                    (Some(f), None)
                                }),
                                threads,
                                (enc, Some(o.jpeg_max_file), FAST_CEILING),
                                part,
                            )
                        }
                        (ModelStage::Balanced(o), Prepared::Balanced(e, h)) => {
                            let h2 = h.clone();
                            let part = deflate
                                .as_ref()
                                .map(|d| PartEncoder::balanced(&o, d.plain_limit()))
                                .transpose()?;
                            let enc = EncoderMemory::Balanced {
                                lzma: e.lzma_memory(),
                                lzma_sample: e.lzma_sample_memory(),
                                bwt: e.bwt_memory(),
                                zstd_sample_window_log: window_for(
                                    o.zstd_window_log.unwrap_or(o.dict_size.ilog2()),
                                    e.stripe_len() as u64,
                                ),
                                zstd_level: o.zstd_level,
                                zstd_window_log: window_for(
                                    o.zstd_window_log.unwrap_or(o.dict_size.ilog2()),
                                    o.block_size,
                                ),
                            };
                            (
                                Box::new(e),
                                o.block_size,
                                Some(
                                    o.min_block_before_boundary
                                        .unwrap_or(u64::from(o.dict_size) / 2),
                                ),
                                Box::new(move |c, d| h.set_hint(c, d)),
                                Box::new(move |peel| {
                                    let mut b = h2.summary();
                                    b.peel = peel;
                                    (None, Some(b))
                                }),
                                resolve_threads(o.threads),
                                (enc, Some(o.jpeg_max_file), BALANCED_CEILING),
                                part,
                            )
                        }
                        _ => {
                            return Err(CoreError::InvalidOption(
                                "the model needs a prepared encoder of its own tier".into(),
                            ))
                        }
                    };
                for input in &inputs {
                    validate_input(input)?;
                }
                let t = Instant::now();
                let mut clusters = cluster(&inputs)?;
                if soft.is_some() {
                    // Compressible clusters first, stored-by-class last (stable), so an open
                    // block is never forced closed by a stored cluster.
                    clusters.sort_by_key(|c| stored_by_class(c.class));
                }
                timings.classify = t.elapsed();
                if let Some(f) = fold.as_deref() {
                    let mode = f.ordering();
                    // The version groups only when the mode uses them (finding them is a pass
                    // over the paths).
                    let versions = if mode == FileOrder::Versions {
                        Versions::from_inputs(&roots, &inputs)
                    } else {
                        Versions::default()
                    };
                    for c in &mut clusters {
                        order_cluster(&mut c.inputs, mode, &versions);
                    }
                }
                wopts.block_size = block_size;
                wopts.encoder = encoder;
                let (mut enc, peel_cap, ceiling) = memory;
                // The BWT stage's terms count only when a `Text` cluster is present (as the
                // Deflate stage's below, D-69 (4)): no other block runs the candidate.
                if let EncoderMemory::Balanced { bwt, .. } = &mut enc {
                    if !clusters.iter().any(|c| c.class == Class::Text) {
                        *bwt = None;
                    }
                }
                let (chunk_size, avg_chunk) = if fold.is_some() {
                    (
                        crate::fold::chunker::MAX_CHUNK as u64,
                        crate::fold::chunker::AVG_CHUNK as u64,
                    )
                } else {
                    (wopts.chunk_size, wopts.chunk_size)
                };
                let model = ModelInputs {
                    block_size,
                    chunk_size,
                    avg_chunk,
                    encoder: enc,
                    peel_max_file: if peel.is_empty() { None } else { peel_cap },
                    // The Deflate stage's set counts only when some file is of a class it
                    // examines (and within its cap), sized to the largest such file.
                    deflate: match (&deflate, &part) {
                        (Some(d), Some(p)) => clusters
                            .iter()
                            .filter(|c| d.applies_to(c.class))
                            .flat_map(|c| c.inputs.iter())
                            .map(|i| i.len)
                            .filter(|&l| l > 0 && l <= d.max_file)
                            .max()
                            .map(|largest| {
                                // No text of these files can exceed Deflate's expansion of
                                // the largest one.
                                let plain =
                                    d.plain_limit().min(largest.saturating_mul(
                                        crate::peel::deflate::stage::MAX_EXPANSION,
                                    ));
                                DeflateMemory {
                                    max_file: largest,
                                    plain_limit: plain,
                                    // The PNG re-encoding holds the Up text and the first
                                    // encoding beside the encoder's set: two more texts.
                                    encoder: p.memory_for(plain).saturating_add(if d.png_filter {
                                        plain.saturating_mul(2)
                                    } else {
                                        0
                                    }),
                                    records: d.records_cap,
                                }
                            }),
                        _ => None,
                    },
                    entries: files,
                    path_bytes,
                    input_bytes,
                    prefetch: PrefetchOptions::default(),
                    recovery,
                    base_chunks,
                };
                let mut plan = model.plan(Budget::resolve(seal.memory, ceiling), threads)?;
                // The Deflate peel pool (design `docs/notes/e2-10-peel-pool-design.md`, section
                // 2): the files the loop below peels, in its order. B is chosen first as
                // without the pool; with the pool the CPU-bound threads stay at `threads`: B =
                // min(B, max(1, (threads − 1) / 2)) and W = threads − max(B, 1); P is what the B blocks leave.
                // The JPEG peel joins the pool through its worker copy (design section 4).
                let copies: Vec<Option<Box<dyn PeelStage>>> =
                    peel.iter().map(|s| s.worker_copy()).collect();
                let pooled_stages: Vec<bool> = copies.iter().map(Option::is_some).collect();
                let deflate_jobs = deflate.is_some() && part.is_some() && model.deflate.is_some();
                let mut work: Vec<Job> = Vec::new();
                if threads > 1 {
                    for c in &clusters {
                        for i in &c.inputs {
                            let stage = match feed_of(&peel, deflate.as_ref(), c.class, i.len) {
                                Feed::Deflate if deflate_jobs => None,
                                Feed::Peel(s) => match stage_index(&peel, s) {
                                    Some(x) if pooled_stages[x] => Some(x),
                                    _ => continue,
                                },
                                _ => continue,
                            };
                            work.push(Job {
                                input: i.clone(),
                                stage,
                            });
                        }
                    }
                }
                let jpeg_jobs = work.iter().any(|j| j.stage.is_some());
                let pool = match (deflate.as_ref(), part.as_ref()) {
                    (stage, template) if !work.is_empty() => {
                        // The coordinator's ruling of 2026-10-17 on the width: with examined
                        // files the block encodes get at most half the threads, the pool the
                        // rest.
                        let b = plan.blocks_in_flight.min((threads - 1) / 2).max(1);
                        let p = model.peel_pool(plan.budget.bytes, b, jpeg_jobs);
                        let default_stage = DeflatePeel::default();
                        let stage = stage.unwrap_or(&default_stage);
                        let pool = Pool::start(
                            work,
                            copies,
                            block_size,
                            Settings::of(stage, block_size),
                            template.filter(|_| deflate_jobs),
                            threads - b,
                            p,
                            model.deflate.map_or(0, |d| d.reserve()),
                            stage.hints,
                        );
                        // A pool none of whose threads started: the sequential path, with the
                        // blocks in flight chosen without the pool.
                        if let Some(pool) = &pool {
                            plan.blocks_in_flight = b;
                            plan.peel_workers = pool.workers();
                            plan.peel_pool = p;
                        }
                        pool
                    }
                    _ => None,
                };
                let in_flight = plan.blocks_in_flight;
                wopts.encode_threads = in_flight;
                wopts.threads_hint = model.threads_hint(ceiling);
                let max_part = wopts.block_size;
                // The header's version_minor is the revision this writer writes under (spec
                // section 2), whether or not a stage peels or a block uses `bwt`: 4 whenever the
                // Deflate peel's PNG row-filter re-encoding is enabled (revision 1.4), else 3 whenever
                // the Balanced tier's BWT stage is enabled (the header precedes every block),
                // else 2 whenever the Deflate peel is, else 1 whenever a peel stage is, else 0.
                let minor = if deflate.as_ref().is_some_and(|d| d.png_filter) {
                    4
                } else if bwt_on {
                    3
                } else if deflate.is_some() {
                    2
                } else if peel.is_empty() {
                    0
                } else {
                    1
                };
                let mut writer = open_writer(out, wopts, sync, minor, fold.as_deref(), opener)?;
                let mut summary = PeelSummary {
                    dropped_stages: dropped,
                    ..PeelSummary::default()
                };
                if deflate.as_ref().is_some_and(|d| d.record_files) {
                    summary.deflate.files = Some(Vec::new());
                }
                let mut part = part;
                let mut dcx = match (deflate.as_ref(), part.as_mut()) {
                    (Some(stage), Some(encoder)) => Some(Context {
                        stage,
                        encoder,
                        block_size,
                    }),
                    _ => None,
                };
                let mut next_job = 0usize;
                let mut waste = Waste::default();
                let mut peel_time = Duration::ZERO;
                let t = Instant::now();
                let mut meta: Vec<&Input> = inputs
                    .iter()
                    .filter(|i| i.kind != EntryKind::File)
                    .collect();
                meta.sort_by(|a, b| a.path.as_bytes().cmp(b.path.as_bytes()));
                for input in meta {
                    rep.check()?;
                    if input.kind == EntryKind::Directory {
                        writer.add_directory(&input.path, input.flags, input.mtime_ns)?;
                    } else {
                        add_symlink(&mut writer, input)?;
                    }
                }
                // The files streamed whole, in the order the loop below adds them, read
                // ahead; the list and the loop take the choice from the same function.
                let mut reads = ReadAhead::spawn(
                    clusters.iter().flat_map(|c| {
                        let peel = &peel;
                        let deflate = deflate.as_ref();
                        c.inputs.iter().filter(move |input| {
                            matches!(
                                feed_of(peel, deflate, c.class, input.len),
                                Feed::Stream(_) | Feed::DeflateCap
                            )
                        })
                    }),
                    in_flight > 1,
                    rep,
                )?;
                let io_threads = reads.threads() + usize::from(writer.has_write_thread());
                // Plain bytes fed since the last block boundary (approximate across the
                // writer's own size splits).
                let mut in_block = 0u64;
                let mut fed = Fed::default();
                for (i, c) in clusters.iter().enumerate() {
                    if in_block == 0 {
                        // A block takes the hint of its first cluster.
                        steer(c.class, c.dictionary);
                    }
                    for input in &c.inputs {
                        rep.check()?;
                        in_block += input.len;
                        if in_block >= block_size {
                            in_block %= block_size;
                        }
                        let stage = match feed_of(&peel, deflate.as_ref(), c.class, input.len) {
                            Feed::Stream(cause) => {
                                if let Some(cause) = cause {
                                    // Too long to read whole: streamed like any file, never held.
                                    summary.note_fallback(cause, input.len);
                                }
                                reads.add_file(&mut writer, input)?;
                                fed.note(rep, Stage::Encode, input.len, &writer);
                                continue;
                            }
                            Feed::DeflateCap => {
                                // Above the Deflate peel's size cap: refused unread.
                                summary.deflate.note_size_cap(input.len);
                                reads.add_file(&mut writer, input)?;
                                fed.note(rep, Stage::Encode, input.len, &writer);
                                continue;
                            }
                            Feed::Deflate => {
                                let tp = Instant::now();
                                if let (Some(pool), Some(cx), true) =
                                    (pool.as_ref(), dcx.as_mut(), deflate_jobs)
                                {
                                    let k = next_job;
                                    next_job += 1;
                                    // The pool read and prepared it; commit it here, in order.
                                    let mut published = Published::default();
                                    let publish = pool.hints().then_some(&mut published);
                                    let r = match pool.take(k) {
                                        Some(Outcome::Read(f)) => f.raise(),
                                        Some(Outcome::Ready(data, prepared)) => commit(
                                            &mut writer,
                                            cx,
                                            input,
                                            &data,
                                            PeelSource::Ready(Box::new(prepared)),
                                            &mut summary.deflate,
                                            &mut waste,
                                            publish,
                                        ),
                                        Some(Outcome::Peeled(..)) => Err(CoreError::InvalidOption(
                                            "the peel pool out of step with the run".into(),
                                        )),
                                        None => {
                                            read_all_watched(&source, input, rep).and_then(|data| {
                                                peel_file(
                                                    &mut writer,
                                                    cx,
                                                    input,
                                                    &data,
                                                    &mut summary.deflate,
                                                )
                                            })
                                        }
                                    };
                                    pool.publish(published);
                                    pool.committed(k);
                                    peel_time += tp.elapsed();
                                    r?;
                                    fed.note(rep, Stage::Peel, input.len, &writer);
                                    continue;
                                }
                                let data = read_all_watched(&source, input, rep)?;
                                let r = match dcx.as_mut() {
                                    Some(cx) => peel_file(
                                        &mut writer,
                                        cx,
                                        input,
                                        &data,
                                        &mut summary.deflate,
                                    ),
                                    None => writer
                                        .add_file(
                                            &input.path,
                                            input.flags,
                                            input.mtime_ns,
                                            &mut &data[..],
                                        )
                                        .map_err(CoreError::from),
                                };
                                peel_time += tp.elapsed();
                                r?;
                                fed.note(rep, Stage::Peel, input.len, &writer);
                                continue;
                            }
                            Feed::Peel(stage) => stage,
                        };
                        // Each input is read once: the peel and the writer use the same bytes.
                        let tp = Instant::now();
                        let pooled = stage_index(&peel, stage).is_some_and(|i| pooled_stages[i]);
                        let r = match pool.as_ref().filter(|_| pooled) {
                            Some(pool) => {
                                // The pool read and peeled it; dedup and the writes happen
                                // here, in order.
                                let k = next_job;
                                next_job += 1;
                                let r = match pool.take(k) {
                                    Some(Outcome::Read(f)) => f.raise(),
                                    Some(Outcome::Peeled(data, r)) => commit_peel(
                                        &mut writer,
                                        stage,
                                        input,
                                        &data,
                                        Some(r),
                                        &mut summary,
                                        max_part,
                                    ),
                                    Some(Outcome::Ready(..)) => Err(CoreError::InvalidOption(
                                        "the peel pool out of step with the run".into(),
                                    )),
                                    None => {
                                        read_all_watched(&source, input, rep).and_then(|data| {
                                            commit_peel(
                                                &mut writer,
                                                stage,
                                                input,
                                                &data,
                                                None,
                                                &mut summary,
                                                max_part,
                                            )
                                        })
                                    }
                                };
                                pool.committed(k);
                                r
                            }
                            None => read_all_watched(&source, input, rep).and_then(|data| {
                                commit_peel(
                                    &mut writer,
                                    stage,
                                    input,
                                    &data,
                                    None,
                                    &mut summary,
                                    max_part,
                                )
                            }),
                        };
                        peel_time += tp.elapsed();
                        r?;
                        fed.note(rep, Stage::Peel, input.len, &writer);
                    }
                    let next_stored = clusters.get(i + 1).is_none_or(|n| stored_by_class(n.class));
                    let close = match soft {
                        None => true,
                        Some(min) => in_block >= min || stored_by_class(c.class) || next_stored,
                    };
                    if close {
                        writer.close_block()?;
                        in_block = 0;
                    }
                }
                // Only peel time spent inside the model interval is taken out of it.
                timings.peel = peel_time;
                timings.model = t.elapsed().saturating_sub(peel_time);
                let mut peel_pool = pool.as_ref().map(Pool::summary).unwrap_or_default();
                peel_pool.waste = waste;
                // Cancel (nothing is left) and join the workers before sealing.
                drop(pool);
                let t = Instant::now();
                let written = seal_stage(rep, &fed, writer)?;
                timings.seal = t.elapsed();
                let (fast, balanced) = finish(summary.clone());
                Ok(RunSummary {
                    writer: written,
                    fast,
                    balanced,
                    peel: summary,
                    timings,
                    threads,
                    blocks_in_flight: in_flight,
                    memory: plan,
                    io_threads,
                    hash_threads: hash_threads(in_flight, reads.threads() > 0),
                    peel_pool,
                })
            }
        }
    }
}

/// The run's file and byte counts so far, for the progress events.
#[derive(Default)]
struct Fed {
    files: u64,
    bytes: u64,
}

impl Fed {
    /// A file of `len` bytes was handed to the writer: an event of `stage` with the writer's
    /// position and blocks (rate-limited by the reporter).
    fn note<W: Write>(&mut self, rep: &Reporter, stage: Stage, len: u64, writer: &OutWriter<W>) {
        self.files += 1;
        self.bytes += len;
        rep.set(
            stage,
            self.files,
            self.bytes,
            writer.position(),
            writer.blocks_closed(),
        );
    }
}

/// The seal stage: the last `Peel` and `Encode` events (of the stages that ran), a `Seal`
/// event, the token polled (a run cancelled here never seals), the writer finished, the
/// stage's last event.
fn seal_stage<W: Write>(
    rep: &Reporter,
    fed: &Fed,
    writer: OutWriter<W>,
) -> Result<WriterSummary, CoreError> {
    rep.check()?;
    rep.done_if_started(Stage::Peel);
    rep.done_if_started(Stage::Encode);
    rep.set(
        Stage::Seal,
        fed.files,
        fed.bytes,
        writer.position(),
        writer.blocks_closed(),
    );
    rep.check()?;
    let written = writer.finish()?;
    rep.set(
        Stage::Seal,
        fed.files,
        fed.bytes,
        written.archive_len,
        written.blocks,
    );
    rep.done(Stage::Seal);
    Ok(written)
}

/// The paths of an archive's entry table.
fn old_paths<R: Read + Seek>(existing: &mut Archive<R>) -> Result<Vec<String>, CoreError> {
    Ok(existing
        .entry_table()?
        .table()?
        .iter()
        .map(|e| e.map(|e| e.path))
        .collect::<Result<_, _>>()?)
}

/// An append's old archive for the memory model: chunks, entries, path bytes.
fn base_inventory<R: Read + Seek>(existing: &Archive<R>, paths: &[String]) -> (u64, u64, u64) {
    (
        existing.chunks().len(),
        paths.len() as u64,
        paths.iter().map(|p| p.len() as u64).sum(),
    )
}

/// Entries, path bytes and file bytes of a run's inputs, for the memory model.
fn inventory(inputs: &[Input]) -> (u64, u64, u64) {
    inputs.iter().fold((0, 0, 0), |(n, p, b), i| {
        (
            n + 1,
            p + i.path.len() as u64,
            b + if i.kind == EntryKind::File { i.len } else { 0 },
        )
    })
}

/// Cuts an archive back to the length it had before an append, on the error path and on the
/// panic path alike (its `Drop`), unless disarmed by a completed append.
struct Restore {
    file: std::fs::File,
    len: u64,
    armed: bool,
}

impl Restore {
    fn open(path: &Path) -> Result<Self, CoreError> {
        let file = std::fs::OpenOptions::new()
            .write(true)
            .open(path)
            .map_err(|e| CoreError::io(path, e))?;
        let len = file.metadata().map_err(|e| CoreError::io(path, e))?.len();
        Ok(Restore {
            file,
            len,
            armed: true,
        })
    }

    /// The append completed: the file keeps its new generation.
    fn disarm(&mut self) {
        self.armed = false;
    }

    /// Cut the file back (once).
    fn truncate(&mut self) -> std::io::Result<()> {
        if !self.armed {
            return Ok(());
        }
        self.armed = false;
        self.file.set_len(self.len)
    }
}

impl Drop for Restore {
    fn drop(&mut self) {
        // The panic path: clean up, then the panic goes on. The error path reports a failed
        // cut itself, so nothing is lost by ignoring the result here.
        let _ = self.truncate();
    }
}

/// Tells the encoder the class and dictionary kind of the next cluster.
type Steer = Box<dyn Fn(Class, DictionaryKind)>;

/// A tier's encoder working set, its peel's file cap and its ceiling, for the memory budget.
type TierMemory = (EncoderMemory, Option<u64>, u64);
/// A tier's encoder, block size, soft boundary, steering, counts, threads, memory figures and
/// the Deflate peel's part encoder.
type Tier = (
    Box<dyn lpk_format::BlockEncoder>,
    u64,
    Option<u64>,
    Steer,
    Finish,
    usize,
    TierMemory,
    Option<PartEncoder>,
);
/// Reads the encoder's counts once the peel summary is known.
type Finish = Box<dyn Fn(PeelSummary) -> (Option<FastSummary>, Option<BalancedSummary>)>;

type OutWriter<W> = Writer<BufWriter<W>>;

/// Opens the writer of a run from the output, the writer options (the fold stage's chunker
/// installed), the revision the pipeline writes under and the fold stage's chunker: a new
/// archive ([`new_archive`]) or the next generation of an existing one ([`Pipeline::append`]).
pub(crate) type Opener<'a, W> = Box<
    dyn FnOnce(
            BufWriter<W>,
            WriterOptions,
            u16,
            Option<Box<dyn Chunker>>,
        ) -> Result<OutWriter<W>, CoreError>
        + 'a,
>;

/// The opener of a new archive.
pub(crate) fn new_archive<W: Write>() -> Opener<'static, W> {
    Box::new(|out, wopts, minor, chunker| {
        Ok(match chunker {
            Some(c) => Writer::new_revision_with_chunker(out, wopts, minor, c)?,
            None => Writer::new_revision(out, wopts, minor)?,
        })
    })
}

/// The opener of a new archive file: [`new_archive`], the file written by a write thread so
/// writing overlaps the cut when more than one block is in flight.
pub(crate) fn new_archive_file() -> Opener<'static, std::fs::File> {
    Box::new(|out, wopts, minor, chunker| {
        let pipelined = wopts.encode_threads > 1;
        let w = match chunker {
            Some(c) => Writer::new_revision_with_chunker(out, wopts, minor, c)?,
            None => Writer::new_revision(out, wopts, minor)?,
        };
        Ok(if pipelined { w.with_write_thread() } else { w })
    })
}

fn open_writer<W: Write>(
    out: W,
    mut wopts: WriterOptions,
    sync: Option<SyncFn>,
    version_minor: u16,
    fold: Option<&dyn FoldStage>,
    opener: Opener<'_, W>,
) -> Result<OutWriter<W>, CoreError> {
    let out = BufWriter::with_capacity(OUT_BUF, out);
    let chunker = match fold {
        Some(f) => Some(f.install(&mut wopts)?),
        None => None,
    };
    let mut writer = opener(out, wopts, version_minor, chunker)?;
    if let Some(sync) = sync {
        writer = writer.with_sync(sync);
    }
    Ok(writer)
}

fn add_symlink<W: Write>(writer: &mut OutWriter<W>, input: &Input) -> Result<(), CoreError> {
    let target = input.symlink_target.as_deref().unwrap_or_default();
    writer.add_symlink(&input.path, input.flags, input.mtime_ns, target)?;
    Ok(())
}

/// Read a whole input (a file a peel stage applies to); a length that changed since the walk is
/// `ChangedWhileReading`, the walk's changed-file rule. At most one byte past the walked length
/// is read, so a file that grew is never read whole.
pub(crate) fn read_all(source: &Source, input: &Input) -> Result<Vec<u8>, CoreError> {
    read_all_from(source.open(input)?, input)
}

/// [`read_all`] through a reader `rep` watches (the token polled before every read).
fn read_all_watched(
    source: &Source,
    input: &Input,
    rep: &Arc<Reporter>,
) -> Result<Vec<u8>, CoreError> {
    read_all_from(rep.watch(source.open(input)?), input)
}

fn read_all_from(reader: Box<dyn Read + Send>, input: &Input) -> Result<Vec<u8>, CoreError> {
    let mut data = Vec::with_capacity(usize::try_from(input.len).unwrap_or(0));
    reader
        .take(input.len.saturating_add(1))
        .read_to_end(&mut data)
        .map_err(|e| CoreError::io(&input.source, e))?;
    if data.len() as u64 != input.len {
        return Err(CoreError::ChangedWhileReading {
            path: input.source.clone(),
        });
    }
    Ok(data)
}

/// The position of `stage` in the run's peel stages.
fn stage_index(peel: &[Box<dyn PeelStage>], stage: &dyn PeelStage) -> Option<usize> {
    peel.iter()
        .position(|s| std::ptr::addr_eq(s.as_ref() as *const dyn PeelStage, stage))
}

/// The writer's half of a peel stage's file, on the feeding thread in input order: whole-file
/// dedup (a file whose chunks are all stored already is never peeled), then the stage's result
/// (`ready`, from a pool worker; else peeled here) written or its fallback counted.
fn commit_peel<W: Write>(
    writer: &mut OutWriter<W>,
    stage: &dyn PeelStage,
    input: &Input,
    data: &[u8],
    ready: Option<Result<Result<PeelPlan, crate::peel::Fallback>, Failure>>,
    summary: &mut PeelSummary,
    max_part: u64,
) -> Result<(), CoreError> {
    if writer.add_file_if_known(&input.path, input.flags, input.mtime_ns, data)? {
        summary.note_deduplicated(input.len);
        return Ok(());
    }
    let r = match ready {
        Some(Ok(r)) => r,
        Some(Err(f)) => return f.raise(),
        None => stage.peel(data, max_part),
    };
    match r {
        Ok(plan) => {
            let sizes = (
                plan.stream.len() as u64,
                plan.primary_len,
                plan.original_len,
            );
            if write_peeled(writer, stage, input, data, plan)? {
                summary.note_primary_deduplicated(sizes.2);
            } else {
                summary.note_peeled(sizes.0, sizes.1, sizes.2);
            }
        }
        Err(cause) => {
            summary.note_fallback(cause, data.len() as u64);
            writer.add_file(&input.path, input.flags, input.mtime_ns, &mut &data[..])?;
        }
    }
    Ok(())
}

/// Write a peeled input; true when its primary part was stored already (dedup) and the entry
/// lists those chunks with no record and no block of its own.
///
/// (spec section 9, revision 1.1): the nested parts first, through the
/// model, so their chunks lie in lower blocks; then the record; then the peeled part as a block
/// of its own whose graph names the record.
fn write_peeled<W: Write>(
    writer: &mut OutWriter<W>,
    stage: &dyn PeelStage,
    input: &Input,
    data: &[u8],
    plan: PeelPlan,
) -> Result<bool, CoreError> {
    writer.begin_entry(&input.path, input.flags, input.mtime_ns)?;
    // Dedup: a primary part whose chunks are all stored already needs no block and no record
    // (the entry lists those chunks); the nested parts go through the normal path.
    if writer
        .add_part_known(0, &data[..plan.primary_len as usize])?
        .is_some()
    {
        for p in &plan.nested {
            let (a, b) = (p.offset as usize, (p.offset + p.len) as usize);
            writer.add_part(p.offset, &mut &data[a..b])?;
        }
        writer.end_entry()?;
        return Ok(true);
    }
    let mut lists = Vec::with_capacity(plan.nested.len());
    for p in &plan.nested {
        let (a, b) = (p.offset as usize, (p.offset + p.len) as usize);
        lists.push(writer.add_part(p.offset, &mut &data[a..b])?);
    }
    let id = writer.add_record(stage.record(&plan, &lists))?;
    let mut params = Vec::new();
    lpk_format::varint::write(&mut params, id)?;
    let encoded = Encoded {
        graph: Graph {
            steps: vec![Step {
                primitive: plan.primitive,
                params,
            }],
        },
        bytes: plan.stream,
        resources: GraphResources::default(),
        memory: 0,
    };
    writer.add_part_encoded(0, &data[..plan.primary_len as usize], encoded, plan.memory)?;
    writer.end_entry()?;
    Ok(false)
}

/// Add a file read on this thread as it is added (the sequential path); a length that changed
/// since the walk is `ChangedWhileReading`, after its bytes were added.
fn add_file_here<W: Write>(
    writer: &mut OutWriter<W>,
    input: &Input,
    rep: &Arc<Reporter>,
) -> Result<(), CoreError> {
    let mut r = Counting {
        inner: rep.watch(Source::new().open(input)?),
        n: 0,
    };
    writer.add_file(&input.path, input.flags, input.mtime_ns, &mut r)?;
    if r.n != input.len {
        return Err(CoreError::ChangedWhileReading {
            path: input.source.clone(),
        });
    }
    Ok(())
}

/// Counts what passes through a reader.
struct Counting<R> {
    inner: R,
    n: u64,
}

impl<R: Read> Read for Counting<R> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        let n = self.inner.read(buf)?;
        self.n += n as u64;
        Ok(n)
    }
}

/// How the run adds a file of `class` and length `len`.
enum Feed<'a> {
    /// Streamed whole: no peel stage applies, or the stage refuses it unread (the cause).
    Stream(Option<crate::peel::Fallback>),
    /// Streamed whole: above the Deflate peel's size cap (counted as `size cap`).
    DeflateCap,
    /// Read whole for this peel stage.
    Peel(&'a dyn PeelStage),
    /// Read whole for the Deflate peel.
    Deflate,
}

/// The one place the run decides how a file is added (the read-ahead's list and the loop both
/// ask it, so they cannot disagree). The peel stages first, then the Deflate peel (their
/// classes do not overlap).
fn feed_of<'a>(
    peel: &'a [Box<dyn PeelStage>],
    deflate: Option<&DeflatePeel>,
    class: Class,
    len: u64,
) -> Feed<'a> {
    match peel.iter().find(|s| s.applies_to(class)) {
        Some(stage) => match stage.refuse_unread(len) {
            Some(cause) => Feed::Stream(Some(cause)),
            None => Feed::Peel(stage.as_ref()),
        },
        None => match deflate {
            Some(d) if d.applies_to(class) => {
                if len > d.max_file {
                    Feed::DeflateCap
                } else {
                    Feed::Deflate
                }
            }
            _ => Feed::Stream(None),
        },
    }
}

/// The files a run streams whole. Above one block in flight they are read ahead by a reader
/// thread in the order the run adds them ([`Prefetch`]; joined when this is dropped); with one
/// block in flight each is read on the run's thread as it is added.
struct ReadAhead {
    prefetch: Option<Prefetch<CoreError>>,
    /// Files handed to the writer so far: the id the next file must carry.
    next: usize,
    /// Watches every reader (the token polled before each read, the bytes counted).
    rep: Arc<Reporter>,
}

impl ReadAhead {
    /// Start reading `files` (in this order) ahead when `pipelined`.
    fn spawn<'a>(
        files: impl Iterator<Item = &'a Input>,
        pipelined: bool,
        rep: &Arc<Reporter>,
    ) -> Result<Self, CoreError> {
        if !pipelined {
            return Ok(ReadAhead {
                prefetch: None,
                next: 0,
                rep: Arc::clone(rep),
            });
        }
        let list: Vec<(usize, OpenFn<CoreError>)> = files
            .enumerate()
            .map(|(id, input)| {
                let input = input.clone();
                let rep = Arc::clone(rep);
                let open: OpenFn<CoreError> =
                    Box::new(move || Source::new().open(&input).map(|r| rep.watch(r)));
                (id, open)
            })
            .collect();
        let prefetch = Prefetch::spawn(list, PrefetchOptions::default())
            .map_err(|e| CoreError::Format(FormatError::Io(e)))?;
        Ok(ReadAhead {
            prefetch: Some(prefetch),
            next: 0,
            rep: Arc::clone(rep),
        })
    }

    /// Reader threads running (0 or 1).
    fn threads(&self) -> usize {
        usize::from(self.prefetch.is_some())
    }

    /// Add the next file read ahead, which must be `input`; a length that changed since the
    /// walk is `ChangedWhileReading`, after its bytes were added.
    fn add_file<W: Write>(
        &mut self,
        writer: &mut OutWriter<W>,
        input: &Input,
    ) -> Result<(), CoreError> {
        let Some(prefetch) = &mut self.prefetch else {
            return add_file_here(writer, input, &self.rep);
        };
        let mut file = match prefetch.next_file() {
            Ok(f) => f,
            Err(NextFileError::Open(e)) => return Err(e),
            Err(NextFileError::Panicked(p)) => std::panic::resume_unwind(p),
            Err(NextFileError::OutOfStep | NextFileError::Ended) => {
                return Err(CoreError::InvalidOption(
                    "read-ahead out of step with the run".into(),
                ))
            }
        };
        if file.id() != self.next {
            return Err(CoreError::InvalidOption(
                "read-ahead out of step with the run".into(),
            ));
        }
        self.next += 1;
        writer.add_file_segments(
            &input.path,
            input.flags,
            input.mtime_ns,
            &mut file,
            input.len,
        )?;
        if file.bytes_read() != input.len {
            return Err(CoreError::ChangedWhileReading {
                path: input.source.clone(),
            });
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ingest::tests::{clear_readonly, make_tree};

    #[test]
    fn stages_run_in_order_and_timings_are_filled() {
        let dir = tempfile::tempdir().unwrap();
        make_tree(dir.path());
        let mut out = Vec::new();
        let p = Pipeline::fast(FastOptions::default());
        assert!(p.peel.len() == 1 && p.fold.is_some());
        let s = p.run(dir.path(), &mut out).unwrap();
        assert_eq!(s.writer.archive_len, out.len() as u64);
        let fast = s.fast.unwrap();
        assert!(fast.zstd_blocks + fast.stored_by_class + fast.stored_by_gate > 0);
        let t = s.timings;
        assert!(t.walk > Duration::ZERO && t.model > Duration::ZERO);
        assert!(t.seal > Duration::ZERO);
        assert_eq!(t.fold, Duration::ZERO);
        assert_eq!(s.peel, PeelSummary::default());
        let b = Pipeline::balanced(BalancedOptions::default());
        assert!(b.deflate.is_some() && Pipeline::fast(FastOptions::default()).deflate.is_none());
        let mut out = Vec::new();
        let s = Pipeline::store(StoreOptions::default())
            .run(dir.path(), &mut out)
            .unwrap();
        assert!(s.fast.is_none());
        assert_eq!(s.timings.classify, Duration::ZERO);
        clear_readonly(&dir.path().join("ro.txt"));
    }

    #[test]
    fn run_file_refuses_bad_options_before_creating_the_file() {
        let dir = tempfile::tempdir().unwrap();
        let out = tempfile::tempdir().unwrap();
        let arch = out.path().join("x.lpk");
        let opts = FastOptions {
            window_log: 40,
            ..FastOptions::default()
        };
        let e = Pipeline::fast(opts)
            .run_file(dir.path(), &arch)
            .unwrap_err();
        assert!(matches!(e, CoreError::InvalidOption(_)));
        assert!(!arch.exists());
    }

    /// The default fold stage, except that its chunker panics once it has been fed more than
    /// `panic_after` bytes: a panic part-way through a run, after blocks were written.
    #[derive(Debug)]
    struct PanickingFold {
        panic_after: usize,
    }

    struct PanickingChunker {
        inner: Box<dyn lpk_format::Chunker>,
        fed: usize,
        panic_after: usize,
    }

    impl lpk_format::Chunker for PanickingChunker {
        fn feed(&mut self, bytes: &[u8], eof: bool) -> Vec<usize> {
            self.fed += bytes.len();
            assert!(
                self.fed <= self.panic_after,
                "test hook: the chunker panics mid-run"
            );
            self.inner.feed(bytes, eof)
        }

        fn reset(&mut self) {
            self.inner.reset();
        }
    }

    impl FoldStage for PanickingFold {
        fn name(&self) -> &'static str {
            "panicking"
        }

        fn install(
            &self,
            options: &mut WriterOptions,
        ) -> Result<Box<dyn lpk_format::Chunker>, CoreError> {
            Ok(Box::new(PanickingChunker {
                inner: Dedup::default().install(options)?,
                fed: 0,
                panic_after: self.panic_after,
            }))
        }
    }

    #[test]
    fn a_panic_mid_run_removes_the_new_file_then_is_re_raised() {
        let dir = tempfile::tempdir().unwrap();
        let mut x = 0x9E37_79B9_7F4A_7C15u64;
        let noise: Vec<u8> = (0..4 << 20)
            .map(|_| {
                x ^= x << 13;
                x ^= x >> 7;
                x ^= x << 17;
                x as u8
            })
            .collect();
        for (i, part) in noise.chunks(512 << 10).enumerate() {
            std::fs::write(dir.path().join(format!("{i}.bin")), part).unwrap();
        }
        for threads in [1, 4] {
            let out = tempfile::tempdir().unwrap();
            let arch = out.path().join("x.lpk");
            let mut p = Pipeline::fast(FastOptions {
                block_size: 512 << 10,
                threads: Some(threads),
                ..FastOptions::default()
            });
            p.fold = Some(Box::new(PanickingFold {
                panic_after: 3 << 20,
            }));
            let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                p.run_file(dir.path(), &arch)
            }));
            let payload = match r {
                Ok(r) => panic!("threads {threads}: the panic was not re-raised: {r:?}"),
                Err(payload) => payload,
            };
            let msg = payload
                .downcast_ref::<&str>()
                .map(|s| s.to_string())
                .or_else(|| payload.downcast_ref::<String>().cloned())
                .unwrap_or_default();
            assert_eq!(
                msg, "test hook: the chunker panics mid-run",
                "threads {threads}"
            );
            assert!(
                !arch.exists(),
                "threads {threads}: a partial archive of {} bytes was left",
                std::fs::metadata(&arch).map_or(0, |m| m.len())
            );
        }
    }
}
