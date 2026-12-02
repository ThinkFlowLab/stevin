"""Where a Lean name ends, for the regular expressions that find a declaration by its name. `\b` is not it: Lean
names may end in `'`, `!` or `?`, and after `claim_…_corr'` there is no word boundary before the space, so a
declaration so named would not be found."""

import re

NAME_END = r"(?![\w'.!?])"


def name_re(name: str) -> str:
    """`name` as a regular expression that matches it whole: not a prefix of a longer name, nor of a dotted one."""
    return re.escape(name) + NAME_END
