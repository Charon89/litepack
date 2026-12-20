# History

An `.lpk` archive can grow in generations: each update adds one, and the earlier ones stay in the file.
**History…** (Ctrl+Shift+H) lists them.

## The list

Each generation shows "Generation N, N bytes". The newest is marked **latest**, and the one the window shows is
marked **shown now**.

- **Browse** opens that generation in the main window, read-only. A bar there says "Generation N of M, shown
  read-only." and **Back to the latest** returns.
- **Roll back** removes every generation after the chosen one, in place. The latest generation cannot be rolled
  back to: "The latest generation is the archive as it is. Choose an earlier one to roll back to it."

## Rolling back

Rolling back cannot be undone, so LitePack asks first in a native box (the dialog cannot answer it): "Remove every
generation after the one you chose? This cannot be undone." with "generations N to N (N in all) will be removed."

- Done: "NAME: rolled back. It now ends at generation N; N generations were removed."
- Failed: "NAME: the rollback failed." with the reason.

An encrypted archive asks for its password in the password box.

On the command line: [`lpk rollback`](../cli/lpk.md#lpk-rollback) and [`lpk info`](../cli/lpk.md#lpk-info).

{{#include ../footer.md}}
