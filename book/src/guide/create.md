# New archive

**New archive…** (Ctrl+N) packs files and folders into a new `.lpk` archive. Explorer's menu has two commands for
it. **Add to archive…** opens this dialog with the selected files already added. **Add to "NAME.lpk"** does not
open the dialog: it creates the archive at once with the default choices (Balanced, no password) and shows only
the progress and the summary described below. Dropping files on the window does not start this dialog; it opens
the first dropped file as an archive.

## What to add

**Add files…** and **Add folder…** pick what goes in. The list shows each input with **Remove**, and a line
gives the totals: "N files, size". Until you add something it says "Nothing added yet."

## Where it goes

- **Archive name**: the name of the new archive. If the name is taken, the dialog says "NAME already exists in
  this folder. Choose another name or folder." and does not create anything.
- The folder is the first input's folder until you press **Choose…**; **Recent folders** lists earlier choices.
  Before you add anything it says "No folder yet: add something, or choose one."

## How small

- **Fast**: quick to make and to open. A good size.
- **Balanced** (the default): smaller, takes longer to make. Opens quickly.
- **Store**: no compression; the files as they are, in one archive.

Under each choice the dialog shows an estimate of the time and size for this input, measured on this computer. It
says "estimating…" while it works, and "No estimate for this input" when it cannot give one.

## Password

**Set password…** asks for a password twice in the password box ("The two entries differ. Type the password again."
if they do not match). **Change password…** and **Remove password** appear once one is set. **Encrypt file names**
hides the names too; without it, names can be listed without the password.

## Options

- **Recovery records (percent, 0 to 20)**: extra data that can repair a damaged archive. 0 adds none. LitePack
  proposes a value.
- **Test when done**: tests the archive once it is made.

## When it runs

**Create** shows progress ("N files, N bytes, N MB/s, about N left") and **Cancel**. After a cancel, "NAME:
cancelled. Nothing was kept."

When it finishes, the summary reads "Created NAME: N entries, N bytes in, N bytes out", then where it was saved,
the recovery percentage and whether it is encrypted. With **Test when done** it adds "Tested: all N entries
passed." or "The test found a problem". **Open** opens the new archive. **Copy as command** shows the equivalent
`lpk` command; the password is not in it, because `lpk` asks for it.

If creation fails, the dialog says "NAME could not be created" with the reason.

On the command line: [`lpk a`](../cli/lpk.md#lpk-a).

{{#include ../footer.md}}
