# The main window

The main window is where you open an archive and look inside it. It has a bar of buttons, a list of the
archive's entries, and a preview of the entry you select.

## Opening an archive

Drop an archive on the window, press **Open…** (Ctrl+O), or open it from Explorer. Before you open one, the
window says **Drop an archive here** and lists your recent archives. **Clear recent lists** empties the lists of
recent archives and folders.

If the archive is encrypted, LitePack asks for its password in the password box. A wrong password shows
"That password was not right."

Once an archive is open, a band above the list tells you what it is: how much it packs into how much, the number
of entries, the format, its generation, and whether it is encrypted or a read-only view.

## The list

- **Folders** shows the archive as a tree; **All files** shows every entry in one list.
- The filter box (Ctrl+F) narrows the list by name or path. **Patterns** makes it read wildcards.
- The headings **Name**, **Size** and **Modified** sort the list.
- Opening an entry shows it in the preview pane. Entries of some kinds are not opened as files:
  "is not opened directly; it is shown in the preview pane."

## The preview

The preview (Alt+P hides or shows it) shows text, an image or the bytes of the selected entry. A folder shows
how many items it holds. An encrypted entry says **Encrypted** and offers **Unlock...**. When an entry cannot be
shown, it says "Cannot preview this entry" and why.

## The buttons

| Button | Keys | Opens |
| --- | --- | --- |
| **Open…** | Ctrl+O | A file picker for an archive. |
| **New archive…** | Ctrl+N | [New archive](create.md). |
| **Extract…** | Ctrl+E | [Extract](extract.md). |
| **Test** | Ctrl+Shift+T | [Test](test.md). |
| **Check and repair…** | Ctrl+Shift+K | [Check and repair](check.md). |
| **History…** | Ctrl+Shift+H | [History](history.md). |
| **Update from folder…** | Ctrl+Shift+U | [Update from folder](update.md). |
| The gear | | [Settings](settings.md). |
| The question mark | F1 | This page. |

A button that cannot work says why when you point at it: "Open an archive first.", "Only .lpk archives have this;
Test works on this one." (for an archive in another format), or "This is an earlier generation, shown read-only. Go
back to the latest first." F6 moves between the panes.

When the window shows an earlier generation, a bar says "Generation N of M, shown read-only." and **Back to the
latest** returns to the newest.

## Notices and errors

A failure that is not tied to a dialog shows in the status line at the bottom, starting with "Error:". Notices
about the last run appear above the list, for example that an interrupted write could not be cleaned up and will be
tried again at the next start. Each one has **Dismiss**.

On the command line, `lpk l` lists an archive: see [`lpk l`](../cli/lpk.md#lpk-l).

{{#include ../footer.md}}
