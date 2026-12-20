# Update from folder

**Update from folder…** (Ctrl+Shift+U) adds a new generation to the open `.lpk` archive from a folder. Only what
changed is stored.

## Choose the folder

**Choose folder…** picks it; until then the dialog says "No folder chosen." The new generation mirrors the folder:
paths the folder no longer has are removed from the archive (earlier generations keep them). Files dropped on
the window never append; this dialog is the only way.

## Options

- **How small**: Fast, Balanced or Store, as in [New archive](create.md).
- **Recovery records (percent, 0 to N)**: extra data that can repair a damaged archive.
- **Test when done.**

An encrypted archive says "you will be asked for its password first."

## Result

**Update** shows "Updating NAME…" with progress and **Cancel**.

- Done: "NAME: now at generation N. N entries, N new chunks, N blocks; N bytes in all."
- Cancelled: "NAME: cancelled. The archive is as it was."
- Failed: "NAME: the update failed. The archive is as it was."

The archive is safe on every outcome: an update that does not finish leaves the archive as it was. To undo a
finished one, use [History](history.md).

On the command line: [`lpk append`](../cli/lpk.md#lpk-append).

{{#include ../footer.md}}
