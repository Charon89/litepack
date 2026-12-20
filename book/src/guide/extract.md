# Extract

**Extract…** (Ctrl+E) unpacks the open archive. It also runs when you choose an extract command from Explorer's
menu.

## Where to

- **Smart: beside the archive, in a new folder when needed** (the default).
- **A new folder beside the archive.**
- **This folder, the archive's own.**
- **Choose…**: any folder; the dialog then says "Folder: NAME". Recent folders are listed below.

## What to extract

**Everything**, or **Selected (N)**, the entries you selected in the list. When a filter hides some of the
selection, the dialog says "N selected items are hidden by the filter and are left out."

Before it writes anything, the dialog counts what will be written: "N files, N bytes, into FOLDER."

## When files already exist

If items already exist, the dialog asks once: "N items already exist in FOLDER. What should happen to them?"

- **Skip** leaves the existing ones.
- **Keep both** writes the new ones under a new name.
- **Replace** overwrites them.
- **Cancel** stops.

## When it runs

Progress shows files, bytes and the rate, with the time left when it is known. When several archives are queued
the dialog says "Archive N of M: NAME". **Cancel** stops it: "Any files already extracted were kept in FOLDER." or
"cancelled before anything was written."

If the archive is encrypted, the password box asks for the password.

## The result

"NAME: extracted N files (N bytes) into FOLDER." The lines that follow say what else happened:

- how many items were skipped or written under a new name;
- whether the files were checked: "every file matched its BLAKE3 hash", "each member matched its stored checksum", or
  "Not verifiable: this format stores nothing to check against.";
- that some files could not be marked as downloaded from the internet on this drive;
- that some folders kept the times or attributes they had when created;
- links that were not created, and why (a refused link, or an account that may not create links).

## Errors

- "NAME: extraction failed." followed by the reason, and the entries that failed ("Entries that failed:") with a
  reason each.
- "this archive needs N; this PC allows N": the archive asks for more memory than the computer's limit. **Allow
  N** raises the limit for this extraction and tries again.
- "Not enough room: this needs N bytes and only N bytes are free."

On the command line: [`lpk x`](../cli/lpk.md#lpk-x).

{{#include ../footer.md}}
