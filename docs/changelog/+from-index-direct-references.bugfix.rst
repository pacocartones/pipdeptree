``from-index`` now keeps the extras and the environment marker of a git or ``file:`` requirement such as
``name[extra] @ git+https://...``. It passed only the name to the resolver, so the tree missed the extra's dependencies
and included requirements whose marker did not match.
