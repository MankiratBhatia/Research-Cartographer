"""A small, tolerant element tree built with the standard library's `html.parser`.

Fetched HTML is untrusted: the builder never executes or resolves anything, ignores comments
and processing instructions, closes unmatched end tags leniently, and caps the nesting depth
(deeper elements are attached to the deepest allowed parent), so a hostile document cannot
make a recursive walk exceed Python's recursion limit.

Dependency rule: standard library only.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser

MAX_DEPTH = 200
MAX_ELEMENTS = 400_000  # a larger document is rejected, never partly read


class DocumentTooLarge(ValueError):
    """The document exceeds a memory bound (elements or passages): it is rejected."""


# Elements that never have content (HTML's void elements).
_VOID = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


@dataclass(eq=False)
class Element:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[Element | str] = field(default_factory=list)

    @property
    def classes(self) -> frozenset[str]:
        return frozenset(self.attrs.get("class", "").split())

    def has_class(self, *names: str) -> bool:
        return not self.classes.isdisjoint(names)

    def elements(self) -> Iterator[Element]:
        """Child elements, in order (text nodes skipped)."""
        return (c for c in self.children if isinstance(c, Element))

    def iter(self) -> Iterator[Element]:
        """This element and every descendant element, in document order (iterative)."""
        stack: list[Element] = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed([c for c in node.children if isinstance(c, Element)]))

    def find(self, tag: str | None = None, cls: str | None = None) -> Element | None:
        for node in self.iter():
            if node is self:
                continue
            if (tag is None or node.tag == tag) and (cls is None or cls in node.classes):
                return node
        return None

    def find_all(self, tag: str | None = None, cls: str | None = None) -> list[Element]:
        return [
            n
            for n in self.iter()
            if n is not self and (tag is None or n.tag == tag) and (cls is None or cls in n.classes)
        ]


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("#root")
        self._stack: list[Element] = [self.root]
        self._count = 0

    def _new(self, tag: str, attrs: list[tuple[str, str | None]]) -> Element:
        self._count += 1
        if self._count > MAX_ELEMENTS:
            raise DocumentTooLarge(f"more than {MAX_ELEMENTS} elements")
        return Element(tag, {k: (v or "") for k, v in attrs})

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = self._new(tag, attrs)
        self._stack[-1].children.append(node)
        if tag not in _VOID and len(self._stack) < MAX_DEPTH:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._stack[-1].children.append(self._new(tag, attrs))

    def handle_endtag(self, tag: str) -> None:
        for depth in range(len(self._stack) - 1, 0, -1):
            if self._stack[depth].tag == tag:
                del self._stack[depth:]
                return
        # An end tag with no open element of its name is ignored.

    def handle_data(self, data: str) -> None:
        if data:
            self._stack[-1].children.append(data)


def parse_html(html: str) -> Element:
    """The document as a tree under a synthetic `#root` element. Raises `DocumentTooLarge`
    beyond `MAX_ELEMENTS` elements."""
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.root
