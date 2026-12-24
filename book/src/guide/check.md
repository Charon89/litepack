# Check and repair

**Check and repair…** (Ctrl+Shift+K) looks at the recovery records of the open `.lpk` archive and, if
something is damaged, writes a repaired copy. It never changes the archive itself.

## Check

The dialog says "Checking the recovery records of NAME…" and shows progress with **Cancel**. The result is one of:

- "NAME has no recovery records, so it cannot be repaired." (archives made with 0% recovery).
- "No damage found."
- "Damage found. A repair writes a corrected copy; the archive itself is not touched." with the counts: "Recovery
  frames: N. Unusable frames: N. Damaged shards: N."

- "The archive is damaged." with a detail: the archive's index is damaged, and a repair cannot help (below).

## What a repair cannot fix

The recovery records cover the files and their names. They do not cover:

- **The archive's index,** a small part at the very end of the file. An archive whose end is damaged or missing (a
  download that stopped early, for example) does not open, and no repair can rebuild it.
- **Files that a later update added without recovery records.** A check does not look at them either: use
  [Test](test.md).

Keep a second copy of anything you cannot lose.

## Repair

**Repair to a copy…** opens the repair dialog. The copy is named after the archive with (repaired) added, and never
replaces a file. It goes beside the archive, or into the folder you pick with **Choose folder…**. **Repair**
writes it.

- Done: "Wrote COPY: N of N damaged shards rebuilt." and "The original archive was not changed." **Open the copy**
  opens it.
- Some damage was beyond the recovery records: "Some damage was beyond the recovery records; the copy has every
  repair that was possible." and a detail.
- If the copy does not pass its test cleanly, the dialog says "The copy did not pass its test cleanly, so it is not
  offered first; open it only to look."
- Cancelled: "Cancelled. No copy was kept."

An encrypted archive's password is asked for in the password box. Failures read "NAME: failed." with the reason.

On the command line: [`lpk check`](../cli/lpk.md#lpk-check) and [`lpk repair`](../cli/lpk.md#lpk-repair).

{{#include ../footer.md}}
