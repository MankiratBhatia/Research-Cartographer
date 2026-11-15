"""Small text rules shared by the landscape modules.

Dependency rule: pure; standard library only (never `app.llm`).
"""

from __future__ import annotations

import re

# An unversioned arXiv id: new style (`2005.11401`) or old style (`hep-th/9901001`,
# `math.AG/0501001`). Used with `fullmatch`.
ARXIV_ID = re.compile(r"\d{4}\.\d{4,5}|[a-z][a-z\-]*(\.[A-Z]{2})?/\d{7}")

_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\n?(?P<body>.*?)\n?[ \t]*```\s*\Z", re.DOTALL)


def strip_fence(text: str) -> str:
    """The body of a reply wrapped in one markdown code fence; any other text unchanged."""
    fenced = _FENCE.match(text)
    return fenced.group("body") if fenced else text
