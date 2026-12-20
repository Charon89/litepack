# The graphical app

LitePack's window has a page here for each of its dialogs. Each page says what the dialog is for, what its
controls do, and what you see when it works and when it does not.

Every dialog has a **Help** button (a small question mark) in its header. Pressing **F1** does the same: it
opens the page of the dialog that has the focus in your browser, or the page about the main window when no
dialog is open.

- [The main window](browser.md): opening an archive, the list, the preview and the buttons.
- [New archive](create.md): packing files into a new archive.
- [Extract](extract.md): unpacking an archive.
- [Test](test.md): checking that an archive is whole.
- [Check and repair](check.md): finding damage and writing a repaired copy.
- [History](history.md): earlier generations of an archive, and rolling back.
- [Update from folder](update.md): adding a folder's changes as a new generation.
- [Settings](settings.md)
- [About LitePack](about.md)

Most of what the window does, the [`lpk` command](../cli/lpk.md) can do too, and each page names the equivalent
command. Settings, About and the preview have no command.

Passwords are never typed into the window itself. When an archive needs one, or a new archive is given one,
LitePack shows its own password box (a native window) and the page here calls it the password box.

{{#include ../footer.md}}
