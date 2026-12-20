# Check and repair

**Check and repair…** (Ctrl+Shift+K) looks at the recovery records of the open `.lpk` archive and, if
something is damaged, writes a repaired copy. It never changes the archive itself.

## Check

The dialog says "Checking the recovery records of NAME…" and shows progress with **Cancel**. The result is one of:

- "NAME has no recovery records, so it cannot be repaired." (archives made with 0% recovery).
- "No damage found."
- "Damage found. A repair writes a corrected copy; the archive itself is not touched." with the counts: "Recovery
  frames: N. Unusable frames: N. Damaged shards: N."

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
