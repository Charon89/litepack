//! E5-1: the session's operations end to end, the per-block hooks' cancellation, the error
//! classes.
#![allow(clippy::unwrap_used)]

use std::ops::ControlFlow;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;

use lpk_api::{
    CancelToken, Class, CreateSettings, Credentials, Destination, ExtractOptions, Monitor,
    OpenOptions, Seal, Selection, Session, Sources, Suite,
};

fn archive(dir: &std::path::Path, recovery: u8) -> std::path::PathBuf {
    let src = dir.join("src");
    std::fs::create_dir_all(src.join("sub")).unwrap();
    for i in 0..20 {
        std::fs::write(
            src.join(format!("sub/f{i}.txt")),
            vec![b'a' + i as u8; 50_000],
        )
        .unwrap();
    }
    std::fs::write(src.join("top.txt"), b"top").unwrap();
    let out = dir.join("a.lpk");
    let s = CreateSettings {
        recovery,
        ..CreateSettings::default()
    };
    lpk_api::create(&Sources::contents_of(&src), &out, &s, &Monitor::default()).unwrap();
    out
}

#[test]
fn test_check_repair_and_their_cancellation() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 10);
    let s = Session::open(&a, &Default::default()).unwrap();
    let events = Arc::new(AtomicU64::new(0));
    let e2 = Arc::clone(&events);
    let m = Monitor::new(
        Arc::new(move |_: &lpk_api::Event| {
            e2.fetch_add(1, Ordering::Relaxed);
        }),
        CancelToken::new(),
    );
    let t = s.test(&m).unwrap();
    assert!(t.chunks_checked);
    assert!(events.load(Ordering::Relaxed) >= 2, "first and last events");
    let r = s.check(&Monitor::default()).unwrap();
    assert!(r.frames > 0);
    assert_eq!(r.shards_damaged, 0);
    let copy = dir.path().join("copy.lpk");
    let (r2, unrepairable) = s.repair(&copy, &Monitor::default()).unwrap();
    assert!(unrepairable.is_none());
    assert_eq!(r2.frames, r.frames);
    assert_eq!(std::fs::read(&copy).unwrap(), std::fs::read(&a).unwrap());

    let cancel = CancelToken::new();
    cancel.cancel();
    let m = Monitor::with_cancel(cancel);
    assert_eq!(s.test(&m).unwrap_err().class, Class::Cancelled);
    assert_eq!(s.check(&m).unwrap_err().class, Class::Cancelled);
    let copy2 = dir.path().join("copy2.lpk");
    assert_eq!(s.repair(&copy2, &m).unwrap_err().class, Class::Cancelled);
    assert!(!copy2.exists(), "a cancelled repair removes its copy");
    // A refused target (it exists) is neither touched nor removed.
    let before = std::fs::read(&copy).unwrap();
    assert!(s.repair(&copy, &Monitor::default()).is_err());
    assert_eq!(std::fs::read(&copy).unwrap(), before);
}

/// Recovery records do not cover the index (spec section 13). With the password the open says
/// that it is damaged; `check` and `repair` without the password must say so too, never "no
/// damage" for an archive that cannot be opened.
#[test]
fn a_damaged_index_is_reported_with_and_without_the_password() {
    let dir = tempfile::tempdir().unwrap();
    let src = dir.path().join("sealed-src");
    std::fs::create_dir(&src).unwrap();
    std::fs::write(src.join("a.txt"), vec![b'a'; 100_000]).unwrap();
    let a = dir.path().join("sealed.lpk");
    let credentials = Credentials::password("pw");
    let s = CreateSettings {
        recovery: 10,
        seal: Some(Seal {
            suite: Suite::AesGcm,
            listable: false,
            credentials: credentials.clone(),
        }),
        ..CreateSettings::default()
    };
    lpk_api::create(&Sources::contents_of(&src), &a, &s, &Monitor::default()).unwrap();
    let s = Session::open(&a, &Default::default()).unwrap();
    assert!(s.check(&Monitor::default()).is_ok(), "intact, no password");
    drop(s);

    // The trailer is the last 133 bytes (spec section 6); the index frame ends where it starts,
    // with its 32-byte hash.
    let mut bytes = std::fs::read(&a).unwrap();
    let at = bytes.len() - 133 - 40;
    bytes[at] ^= 1;
    std::fs::write(&a, &bytes).unwrap();
    let opened = Session::open(
        &a,
        &OpenOptions {
            credentials: Some(&credentials),
            ..Default::default()
        },
    )
    .err()
    .expect("a damaged index does not open");
    assert_eq!(opened.class, Class::Damaged);
    assert!(opened.message.contains("index is damaged"), "{opened}");

    let s = Session::open(&a, &Default::default()).unwrap();
    let e = s.check(&Monitor::default()).unwrap_err();
    assert_eq!((e.class, &e.message), (Class::Damaged, &opened.message));
    let copy = dir.path().join("sealed-copy.lpk");
    let e = s.repair(&copy, &Monitor::default()).unwrap_err();
    assert_eq!((e.class, &e.message), (Class::Damaged, &opened.message));
    assert!(
        !copy.exists(),
        "no copy of an archive that cannot be opened"
    );
}

/// The same check reads the index frame of the generation that is open: the newest one of an
/// archive that was added to, and an earlier one.
#[test]
fn every_generation_of_a_sealed_archive_checks_without_the_password() {
    let dir = tempfile::tempdir().unwrap();
    let src = dir.path().join("grown-src");
    std::fs::create_dir(&src).unwrap();
    std::fs::write(src.join("a.txt"), vec![b'a'; 100_000]).unwrap();
    let a = dir.path().join("grown.lpk");
    let credentials = Credentials::password("pw");
    let s = CreateSettings {
        recovery: 10,
        seal: Some(Seal {
            suite: Suite::AesGcm,
            listable: false,
            credentials: credentials.clone(),
        }),
        ..CreateSettings::default()
    };
    lpk_api::create(&Sources::contents_of(&src), &a, &s, &Monitor::default()).unwrap();
    let first_end = std::fs::metadata(&a).unwrap().len() as usize;
    std::fs::write(src.join("b.txt"), vec![b'b'; 100_000]).unwrap();
    let grow = CreateSettings {
        recovery: 10,
        ..CreateSettings::default()
    };
    lpk_api::append(&a, &src, &grow, Some(&credentials), &Monitor::default()).unwrap();

    let check = |generation: Option<u64>| {
        let o = OpenOptions {
            generation,
            ..Default::default()
        };
        let s = Session::open(&a, &o).unwrap();
        s.check(&Monitor::default()).map(|r| r.shards_damaged)
    };
    assert_eq!(check(None).unwrap(), 0, "the newest generation, intact");
    assert_eq!(check(Some(0)).unwrap(), 0, "the first generation, intact");

    // Damage in the first generation's index is the first generation's alone.
    let good = std::fs::read(&a).unwrap();
    let mut bytes = good.clone();
    bytes[first_end - 133 - 40] ^= 1;
    std::fs::write(&a, &bytes).unwrap();
    assert_eq!(check(Some(0)).unwrap_err().class, Class::Damaged);
    assert!(check(None).is_ok(), "the newest generation does not use it");
    let mut bytes = good.clone();
    let at = bytes.len() - 133 - 40;
    bytes[at] ^= 1;
    std::fs::write(&a, &bytes).unwrap();
    assert_eq!(check(None).unwrap_err().class, Class::Damaged);
    assert!(check(Some(0)).is_ok(), "the first generation is whole");
}

#[test]
fn extract_smart_destination_ids_and_history() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let s = Session::open(&a, &Default::default()).unwrap();
    let m = s.model(&CancelToken::new()).unwrap();
    let mut picks = m.new_selection();
    let top = (0..m.len() as u32)
        .find(|&i| m.path(i) == "top.txt")
        .unwrap();
    picks.insert(top);
    let beside = dir.path().join("out");
    std::fs::create_dir(&beside).unwrap();
    let r = s
        .extract(
            &Selection::Ids(Arc::new(picks)),
            &Destination::Smart {
                beside: beside.clone(),
            },
            &ExtractOptions::default(),
            &Monitor::default(),
        )
        .unwrap();
    assert_eq!(r.dir, beside, "a lone free item goes beside the archive");
    assert_eq!(std::fs::read(beside.join("top.txt")).unwrap(), b"top");
    // Two top-level items: a fresh `<stem>` folder.
    let p = s
        .preflight(
            &Selection::All,
            &Destination::Smart {
                beside: beside.clone(),
            },
            &CancelToken::new(),
        )
        .unwrap();
    assert_eq!(p.dir, beside.join("a"));
    assert_eq!(p.existing, 0);
    let h = s.history(&CancelToken::new()).unwrap();
    assert_eq!(h.len(), 1);
    assert_eq!(h[0].generation, 0);
    let mut n = 0;
    s.for_each(&Selection::All, &mut |_| {
        n += 1;
        ControlFlow::Continue(())
    })
    .unwrap();
    assert_eq!(n, m.len());
}

#[test]
fn append_then_open_the_earlier_generation_and_roll_back() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let more = dir.path().join("more");
    std::fs::create_dir(&more).unwrap();
    std::fs::write(more.join("new.txt"), b"new").unwrap();
    let s = Session::open(&a, &Default::default()).unwrap();
    let (s, _) = s
        .append(&more, &CreateSettings::default(), &Monitor::default())
        .unwrap();
    assert_eq!(s.info().generation, 1);
    let old = Session::open(
        &a,
        &lpk_api::OpenOptions {
            generation: Some(0),
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(old.info().generation, 0);
    assert!(old.test(&Monitor::default()).is_ok());
    drop(old);
    let g = s.rollback(0).unwrap();
    assert_eq!(g.generation, 0);
    let back = Session::open(&a, &Default::default()).unwrap();
    assert_eq!(back.info().generation, 0);
}

#[test]
fn every_class_has_a_message_and_only_usage_exits_1() {
    for c in Class::ALL {
        assert!(!c.message().is_empty(), "{c:?}");
        assert_eq!(c.exit_code(), if c == Class::Usage { 1 } else { 2 });
        assert_eq!(format!("{c:?}"), c.name());
    }
    let missing = Session::open(std::path::Path::new("no/such.lpk"), &Default::default());
    let e = missing.unwrap_err();
    assert_eq!((e.class, e.kind.as_str()), (Class::NotFound, "Io"));
}

/// A monitor whose first event signals `started` and then holds the walk for `hold`, so
/// another thread acts while the read is in flight.
fn holding_monitor(
    token: CancelToken,
    started: std::sync::mpsc::Sender<()>,
    hold: std::time::Duration,
) -> Monitor {
    let started = std::sync::Mutex::new(Some(started));
    Monitor::new(
        Arc::new(move |_: &lpk_api::Event| {
            if let Some(tx) = started.lock().unwrap().take() {
                let _ = tx.send(());
                std::thread::sleep(hold);
            }
        }),
        token,
    )
}

#[test]
fn history_cancels_a_read_in_flight_and_leaves_the_callers_token_alone() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let s = Arc::new(Session::open(&a, &Default::default()).unwrap());
    let caller = CancelToken::new();
    let (tx, rx) = std::sync::mpsc::channel();
    let m = holding_monitor(caller.clone(), tx, std::time::Duration::from_millis(300));
    let reader = {
        let s = Arc::clone(&s);
        std::thread::spawn(move || {
            let t = std::time::Instant::now();
            (s.test(&m).map(|_| ()).map_err(|e| e.class), t)
        })
    };
    rx.recv().unwrap();
    let h = s.history(&CancelToken::new()).unwrap();
    assert_eq!(h.len(), 1, "history completes once the read ended");
    let (r, started) = reader.join().unwrap();
    assert_eq!(r, Err(Class::Cancelled));
    assert!(
        started.elapsed() < std::time::Duration::from_secs(5),
        "the read stopped promptly"
    );
    assert!(
        !caller.is_cancelled(),
        "only the read's own token was cancelled"
    );
    // The caller's token is reused: the next read runs to the end.
    assert!(s.test(&Monitor::with_cancel(caller)).is_ok());
}

#[test]
fn the_callers_token_cancels_its_read_and_close_refuses_later_calls() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let s = Arc::new(Session::open(&a, &Default::default()).unwrap());
    let caller = CancelToken::new();
    let (tx, rx) = std::sync::mpsc::channel();
    let m = holding_monitor(caller.clone(), tx, std::time::Duration::from_millis(300));
    let reader = {
        let s = Arc::clone(&s);
        std::thread::spawn(move || s.test(&m).map(|_| ()).map_err(|e| e.class))
    };
    rx.recv().unwrap();
    caller.cancel();
    assert_eq!(reader.join().unwrap(), Err(Class::Cancelled));
    s.close().unwrap();
    let e = s.test(&Monitor::default()).unwrap_err();
    assert_eq!((e.class, e.kind.as_str()), (Class::Usage, "SessionClosed"));
    assert_eq!(s.close().unwrap_err().kind, "SessionClosed");
    // Closed, the free rollback runs on the file.
    assert_eq!(lpk_api::rollback(&a, 0).unwrap().generation, 0);
}

#[test]
fn picking_a_directory_picks_its_subtree_and_all_picks_are_the_archive() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let s = Session::open(&a, &Default::default()).unwrap();
    let m = s.model(&CancelToken::new()).unwrap();
    let sub = (0..m.len() as u32).find(|&i| m.path(i) == "sub").unwrap();
    let mut picks = m.new_selection();
    picks.insert(sub);
    let out = dir.path().join("x1");
    let r = s
        .extract(
            &Selection::Ids(Arc::new(picks)),
            &Destination::Dir(out.clone()),
            &ExtractOptions::default(),
            &Monitor::default(),
        )
        .unwrap();
    let lpk_api::Extracted::Lpk(sum) = r.outcome else {
        panic!("an .lpk")
    };
    assert_eq!(sum.files, 20);
    assert!(!out.join("top.txt").exists());
    let mut all = m.new_selection();
    for i in 0..m.len() as u32 {
        all.insert(i);
    }
    let out2 = dir.path().join("x2");
    s.extract(
        &Selection::Ids(Arc::new(all)),
        &Destination::Dir(out2.clone()),
        &ExtractOptions::default(),
        &Monitor::default(),
    )
    .unwrap();
    assert!(out2.join("top.txt").exists());
}

// ---- E5-4: the engine's id-set selection ----

fn count(s: &Session, sel: &Selection) -> usize {
    let mut n = 0;
    s.for_each(sel, &mut |_| {
        n += 1;
        ControlFlow::Continue(())
    })
    .unwrap();
    n
}

fn id_of(m: &lpk_api::ListModel, path: &str) -> u32 {
    (0..m.len() as u32).find(|&i| m.path(i) == path).unwrap()
}

#[test]
fn more_than_ten_thousand_separate_picks_extract_exactly_the_picked_files() {
    let dir = tempfile::tempdir().unwrap();
    let src = dir.path().join("src");
    std::fs::create_dir_all(src.join("many")).unwrap();
    for i in 0..12_000u32 {
        std::fs::write(src.join(format!("many/f{i:05}.txt")), i.to_string()).unwrap();
    }
    let a = dir.path().join("many.lpk");
    let st = CreateSettings {
        tier: lpk_api::Tier::Store,
        ..CreateSettings::default()
    };
    lpk_api::create(&Sources::contents_of(&src), &a, &st, &Monitor::default()).unwrap();
    let s = Session::open(&a, &Default::default()).unwrap();
    let m = s.model(&CancelToken::new()).unwrap();
    let mut picks = m.new_selection();
    // Every file but the multiples of 7: 10,285 separate picks, over the old cap of 10,000
    // (`MAX_PICKED_GLOBS`, which refused the call `TooLarge`).
    for i in (0..12_000u32).filter(|i| i % 7 != 0) {
        picks.insert(id_of(&m, &format!("many/f{i:05}.txt")));
    }
    let sel = Selection::Ids(Arc::new(picks));
    let out = dir.path().join("out");
    let p = s
        .preflight(&sel, &Destination::Dir(out.clone()), &CancelToken::new())
        .unwrap();
    assert_eq!((p.entries, p.files), (10_285, 10_285));
    assert_eq!(count(&s, &sel), 10_285);
    s.extract(
        &sel,
        &Destination::Dir(out.clone()),
        &ExtractOptions::default(),
        &Monitor::default(),
    )
    .unwrap();
    let mut got: Vec<String> = std::fs::read_dir(out.join("many"))
        .unwrap()
        .map(|e| e.unwrap().file_name().into_string().unwrap())
        .collect();
    got.sort();
    let want: Vec<String> = (0..12_000u32)
        .filter(|i| i % 7 != 0)
        .map(|i| format!("f{i:05}.txt"))
        .collect();
    assert_eq!(got, want);
    for i in [1u32, 5_998, 11_999] {
        let b = std::fs::read(out.join(format!("many/f{i:05}.txt"))).unwrap();
        assert_eq!(b, i.to_string().as_bytes());
    }
}

#[test]
fn a_picked_directory_is_its_subtree_and_not_a_sibling_that_sorts_between() {
    // The table is sorted by path bytes: `sub`, `sub.d` ('.' < '/'), `sub/a.txt`. A directory
    // always sorts before its children (a prefix), so no valid table lists it after them;
    // the closure does not depend on the order, and the sibling in between is not caught.
    let dir = tempfile::tempdir().unwrap();
    let src = dir.path().join("src");
    std::fs::create_dir_all(src.join("sub")).unwrap();
    std::fs::create_dir_all(src.join("sub.d")).unwrap();
    std::fs::write(src.join("sub/a.txt"), b"a").unwrap();
    std::fs::write(src.join("sub/b.txt"), b"b").unwrap();
    std::fs::write(src.join("sub.d/c.txt"), b"c").unwrap();
    std::fs::write(src.join("top.txt"), b"top").unwrap();
    let a = dir.path().join("t.lpk");
    lpk_api::create(
        &Sources::contents_of(&src),
        &a,
        &CreateSettings::default(),
        &Monitor::default(),
    )
    .unwrap();
    let s = Session::open(&a, &Default::default()).unwrap();
    let m = s.model(&CancelToken::new()).unwrap();
    let mut picks = m.new_selection();
    picks.insert(id_of(&m, "sub"));
    let sel = Selection::Ids(Arc::new(picks));
    let mut seen = Vec::new();
    s.for_each(&sel, &mut |e| {
        seen.push(e.path().to_string());
        ControlFlow::Continue(())
    })
    .unwrap();
    assert_eq!(seen, ["sub", "sub/a.txt", "sub/b.txt"]);
    let out = dir.path().join("out");
    let p = s
        .preflight(&sel, &Destination::Dir(out.clone()), &CancelToken::new())
        .unwrap();
    assert_eq!((p.entries, p.files), (3, 2));
    s.extract(
        &sel,
        &Destination::Dir(out.clone()),
        &ExtractOptions::default(),
        &Monitor::default(),
    )
    .unwrap();
    assert_eq!(std::fs::read(out.join("sub/b.txt")).unwrap(), b"b");
    assert!(!out.join("sub.d").exists() && !out.join("top.txt").exists());
}

#[test]
fn export_of_an_id_selection_exports_exactly_the_picked_entries() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let s = Session::open(&a, &Default::default()).unwrap();
    let m = s.model(&CancelToken::new()).unwrap();
    let mut picks = m.new_selection();
    for p in ["top.txt", "sub/f3.txt", "sub/f7.txt"] {
        picks.insert(id_of(&m, p));
    }
    let out = dir.path().join("o.zip");
    let o = lpk_api::ExportOptions {
        container: lpk_api::Container::Zip,
        method: lpk_api::Method::Store,
        password: None,
        force: false,
        threads: Some(1),
        memory: None,
    };
    let sum = s
        .export(
            &Selection::Ids(Arc::new(picks)),
            &out,
            &o,
            &Monitor::default(),
        )
        .unwrap();
    assert_eq!(sum.files, 3);
    let mut z = zip::ZipArchive::new(std::fs::File::open(&out).unwrap()).unwrap();
    let mut names: Vec<String> = (0..z.len())
        .map(|i| z.by_index(i).unwrap().name().unwrap().to_string())
        .collect();
    names.sort();
    assert_eq!(names, ["sub/f3.txt", "sub/f7.txt", "top.txt"]);
}

fn force_options() -> lpk_api::ExportOptions<'static> {
    lpk_api::ExportOptions {
        container: lpk_api::Container::Zip,
        method: lpk_api::Method::Store,
        password: None,
        force: true,
        threads: Some(1),
        memory: None,
    }
}

/// The names in `dir` that end in `.partial`.
fn partials(dir: &std::path::Path) -> Vec<String> {
    std::fs::read_dir(dir)
        .unwrap()
        .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
        .filter(|n| n.ends_with(".partial"))
        .collect()
}

#[test]
fn a_failed_forced_export_keeps_the_old_file_and_leaves_no_partial() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let outdir = dir.path().join("out");
    std::fs::create_dir(&outdir).unwrap();
    let out = outdir.join("o.zip");
    std::fs::write(&out, b"the old file").unwrap();
    let s = Session::open(&a, &Default::default()).unwrap();
    // Cancel once the temporary file exists, so the failure comes after it was created.
    let token = CancelToken::new();
    let seen = Arc::new(std::sync::Mutex::new(None::<String>));
    let m = {
        let (t, seen, outdir) = (token.clone(), Arc::clone(&seen), outdir.clone());
        Monitor::new(
            Arc::new(move |_: &lpk_api::Event| {
                let mut seen = seen.lock().unwrap();
                if seen.is_none() {
                    if let Some(n) = partials(&outdir).pop() {
                        *seen = Some(n);
                        t.cancel();
                    }
                }
            }),
            token,
        )
    };
    let r = s.export(&Selection::All, &out, &force_options(), &m);
    assert_eq!(r.map(|_| ()).map_err(|e| e.class), Err(Class::Cancelled));
    let name = seen
        .lock()
        .unwrap()
        .clone()
        .expect("a .partial file existed");
    let pid = std::process::id().to_string();
    assert!(
        name.starts_with(&format!("o.zip.{pid}-")),
        "named after the output and the process: {name}"
    );
    assert_eq!(std::fs::read(&out).unwrap(), b"the old file");
    assert_eq!(partials(&outdir), Vec::<String>::new());
}

#[test]
fn a_forced_export_replaces_the_content_and_leaves_no_partial() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let outdir = dir.path().join("out");
    std::fs::create_dir(&outdir).unwrap();
    let out = outdir.join("o.zip");
    std::fs::write(&out, b"the old file").unwrap();
    let s = Session::open(&a, &Default::default()).unwrap();
    let sum = s
        .export(&Selection::All, &out, &force_options(), &Monitor::default())
        .unwrap();
    assert_eq!(sum.files, 21);
    let z = zip::ZipArchive::new(std::fs::File::open(&out).unwrap()).unwrap();
    assert_eq!(z.len(), 22, "21 files and the directory sub");
    assert_eq!(partials(&outdir), Vec::<String>::new());
    // A forced export to a path that does not exist yet creates it the same way.
    let fresh = outdir.join("fresh.zip");
    s.export(
        &Selection::All,
        &fresh,
        &force_options(),
        &Monitor::default(),
    )
    .unwrap();
    assert!(fresh.is_file());
    assert_eq!(partials(&outdir), Vec::<String>::new());
}

/// A monitor whose observer panics (once) at the first event after `exists` is true: a panic
/// part-way through a run, after the run created its output.
fn panic_once_when(exists: impl Fn() -> bool + Send + Sync + 'static) -> Monitor {
    let fired = std::sync::atomic::AtomicBool::new(false);
    Monitor::new(
        Arc::new(move |_: &lpk_api::Event| {
            if exists() && !fired.swap(true, Ordering::SeqCst) {
                panic!("test hook: the observer panics mid-run");
            }
        }),
        CancelToken::new(),
    )
}

fn panic_text(payload: &(dyn std::any::Any + Send)) -> String {
    payload
        .downcast_ref::<&str>()
        .map(|s| s.to_string())
        .or_else(|| payload.downcast_ref::<String>().cloned())
        .unwrap_or_default()
}

#[test]
fn a_panic_mid_export_removes_the_new_file_then_goes_on() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let out = dir.path().join("o.zip");
    let s = Session::open(&a, &Default::default()).unwrap();
    let o = lpk_api::ExportOptions {
        force: false,
        ..force_options()
    };
    let m = panic_once_when({
        let out = out.clone();
        move || out.exists()
    });
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        s.export(&Selection::All, &out, &o, &m)
    }));
    let payload = r.expect_err("the panic did not go on");
    assert_eq!(
        panic_text(&*payload),
        "test hook: the observer panics mid-run"
    );
    assert!(
        !out.exists(),
        "a partial export of {} bytes was left",
        std::fs::metadata(&out).map_or(0, |m| m.len())
    );
}

#[test]
fn a_panic_mid_forced_export_keeps_the_old_file_and_leaves_no_partial() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 0);
    let outdir = dir.path().join("out");
    std::fs::create_dir(&outdir).unwrap();
    let out = outdir.join("o.zip");
    std::fs::write(&out, b"the old file").unwrap();
    let s = Session::open(&a, &Default::default()).unwrap();
    let m = panic_once_when({
        let outdir = outdir.clone();
        move || !partials(&outdir).is_empty()
    });
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        s.export(&Selection::All, &out, &force_options(), &m)
    }));
    let payload = r.expect_err("the panic did not go on");
    assert_eq!(
        panic_text(&*payload),
        "test hook: the observer panics mid-run"
    );
    assert_eq!(std::fs::read(&out).unwrap(), b"the old file");
    assert_eq!(partials(&outdir), Vec::<String>::new());
}

#[test]
fn a_panic_mid_repair_removes_the_copy_then_goes_on() {
    let dir = tempfile::tempdir().unwrap();
    let a = archive(dir.path(), 10);
    let copy = dir.path().join("copy.lpk");
    let s = Session::open(&a, &Default::default()).unwrap();
    let m = panic_once_when({
        let copy = copy.clone();
        move || copy.exists()
    });
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| s.repair(&copy, &m)));
    let payload = r.expect_err("the panic did not go on");
    assert_eq!(
        panic_text(&*payload),
        "test hook: the observer panics mid-run"
    );
    assert!(!copy.exists(), "a partial copy was left");
}
