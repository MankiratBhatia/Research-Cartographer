"""Planted-error tests P1 to P21 (docs/EVALUATION_PROTOCOL_PHASE_6.md, section 7).

Scripted replies are built by the evaluator from each topic's supplied vocabulary and allowed
ids, read from the coverage of that topic's zero-spend build (B0), and served through the client
factory by `FixtureProvider`. They measure the validators, not how often the model errs. P17 and
P18 are **expected not to be caught**: they show what only a judgement of meaning could find.

**Reply format.** `ReplyCodec` writes replies in the contract's shapes,
`app.landscape.replies.LabelReply` and `OverviewReply` (bound 2026-11-15; protocol section 17).
Every well-formed planted reply is validated against those models before it is written, so a
planted case tests the validators, not the codec; only the deliberately broken shapes of P6
(a missing cluster id, non-JSON, a refusal) are written without validation.

Every case gives each section's reply file one entry more than the expected path uses (the
retry entry repeats or recovers), so an unexpected extra call shows up as an unexpected label
source rather than as a crash, and a missing retry shows up the same way.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from app.landscape.dto import LandscapeDTO, ThemeDTO
from app.landscape.replies import LabelReply, OverviewReply
from eval import landscape_rules as rules
from eval.landscape_providers import FATAL, NOT_JSON, REFUSAL, TRANSPORT, output

OOV_CANDIDATES = (
    "xylophone",
    "marmalade",
    "zeppelin",
    "quokka",
    "kazoo",
    "trombone",
    "flamingo",
    "porcupine",
)
INVALID_ID = "9999.99999"
GOOD_SENTENCES = 9  # one bad sentence among ten: 10 %, under the 20 % strip limit


# ------------------------------------------------------------------------ material


@dataclass(frozen=True)
class ThemeMaterial:
    rank: int
    concepts: tuple[str, ...]  # as supplied to the model
    titles: tuple[str, ...]
    paper_ids: tuple[str, ...]

    @property
    def vocabulary(self) -> rules.Vocabulary:
        return rules.Vocabulary.of([*self.concepts, *self.titles])

    def phrase_words(self) -> list[str]:
        """Content words of the theme's vocabulary, concepts first, in order, no repeats."""
        words: list[str] = []
        for phrase in (*self.concepts, *self.titles):
            words += [w for w in rules.content_words(phrase) if rules.plain_text(w)]
        return list(dict.fromkeys(words))


@dataclass(frozen=True)
class Material:
    slug: str
    label_version: str
    overview_version: str
    themes: tuple[ThemeMaterial, ...]
    allowed_ids: tuple[str, ...]  # the fact sheet's markers, equal to coverage's
    landscape_ids: tuple[str, ...]
    sheet_numbers: frozenset[str] = frozenset()  # the fact sheet's numbers (2026-11-17)

    def theme(self, rank: int) -> ThemeMaterial:
        return next(t for t in self.themes if t.rank == rank)


class MaterialError(ValueError):
    """The B0 document lacks what the planted replies are built from."""


def material_from(dto: LandscapeDTO) -> Material:
    entries = {e["rank"]: e for e in (dto.coverage.get("labels", {}) or {}).get("themes", [])}
    themes = []
    for theme in dto.themes:
        entry = entries.get(theme.rank)
        if entry is None:
            raise MaterialError(f"{dto.slug}: no supplied vocabulary for theme {theme.rank}")
        supplied = entry.get("vocabulary") or {}
        themes.append(
            ThemeMaterial(
                rank=theme.rank,
                concepts=tuple(supplied.get("concepts", [])),
                titles=tuple(supplied.get("titles", [])),
                paper_ids=tuple(theme.paper_ids),
            )
        )
    overview = dto.coverage.get("overview", {}) or {}
    allowed = overview.get("allowed_ids")
    if not isinstance(allowed, list) or not allowed:
        raise MaterialError(f"{dto.slug}: no allowed citation ids in coverage")
    # Bound to the fact sheet (2026-11-17): the allowed ids are the sheet's markers, and a
    # document without the sheet, or whose allowed ids differ from it, is a contract failure.
    sheet = overview.get("sheet")
    if not isinstance(sheet, str):
        raise MaterialError(f"{dto.slug}: no coverage.overview.sheet (contract failure)")
    if rules.sheet_ids(sheet) != allowed:
        raise MaterialError(f"{dto.slug}: allowed ids differ from the fact sheet's markers")
    sizes = {t.rank: len(t.paper_ids) for t in dto.themes}
    return Material(
        slug=dto.slug,
        label_version=dto.provenance.label_prompt_version,
        overview_version=dto.provenance.overview_prompt_version,
        themes=tuple(themes),
        allowed_ids=tuple(allowed),
        landscape_ids=tuple(p.paper_id for p in dto.papers),
        sheet_numbers=rules.sheet_numbers(sheet, len(dto.papers), sizes),
    )


# --------------------------------------------------------------------------- codec


@dataclass(frozen=True)
class Label:
    cluster: int | None  # None: the cluster id is left out
    title: str
    description: str
    distinguishes_from: str | None = None
    distinguishes_from_cluster: int | None = None


@dataclass(frozen=True)
class ReplyCodec:
    """Writes planted replies in the contract's shapes (`app.landscape.replies`)."""

    provisional: bool = False  # True only for a codec not bound to the contract

    def labels(self, labels: Sequence[Label]) -> dict[str, Any]:
        items = []
        for label in labels:
            item: dict[str, Any] = {
                "title": label.title,
                "description": label.description,
                "distinguishes_from": label.distinguishes_from,
                "distinguishes_from_cluster": label.distinguishes_from_cluster,
            }
            if label.cluster is not None:
                item["cluster"] = label.cluster
            items.append(item)
        reply = {"themes": items}
        if all(label.cluster is not None for label in labels):
            LabelReply.model_validate(reply)  # a well-formed reply must fit the contract
        return reply

    def overview(self, text: str) -> dict[str, Any]:
        return OverviewReply(overview_md=text).model_dump()


# -------------------------------------------------------------------------- pieces


def _cap(word: str) -> str:
    return word[:1].upper() + word[1:]


def valid_label(theme: ThemeMaterial) -> Label:
    """A label every rule accepts: up to three vocabulary words; a description of two."""
    words = theme.phrase_words()
    if not words:
        raise MaterialError(f"theme {theme.rank} has no content word in its vocabulary")
    title = " ".join(_cap(w) for w in words[:3])
    second = words[1] if len(words) > 1 else words[0]
    return Label(theme.rank, title, f"{_cap(words[0])} and {second}.")


def oov_word(*vocabularies: rules.Vocabulary) -> str:
    for word in OOV_CANDIDATES:
        if not any(v.contains(word) for v in vocabularies):
            return word
    raise MaterialError("every out-of-vocabulary candidate is in a vocabulary")


ORDINALS = (
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
    "eleventh",
    "twelfth",
)


def cited(index: int, paper_id: str) -> str:
    """A sentence every rule keeps: validly cited, plain, and with no number token (written so
    on 2026-11-16, when the sheet text was not in coverage; kept unchanged after 2026-11-17 so
    the planted cases stay as pre-registered)."""
    return (
        f"The {ORDINALS[index % len(ORDINALS)]} line of work in this field is represented "
        f"by one paper [arXiv:{paper_id}]."
    )


def good_sentences(material: Material, n: int) -> list[str]:
    ids = material.allowed_ids
    return [cited(i, ids[i % len(ids)]) for i in range(n)]


def _overview(sentences: Sequence[str]) -> str:
    return " ".join(sentences)


# --------------------------------------------------------------------------- cases

Expectation = Callable[[LandscapeDTO], tuple[bool, str]]


@dataclass(frozen=True)
class PlantedCase:
    type: str  # P1 .. P19
    variant: str
    applicable: bool = True
    reason: str | None = None  # why not applicable
    label_replies: tuple[dict[str, Any], ...] = ()
    overview_replies: tuple[dict[str, Any], ...] = ()
    settings_update: Mapping[str, Any] = field(default_factory=dict)
    expect: Expectation | None = None
    expect_failure: bool = False  # P16: the build must fail (judged by S14)
    expected_caught: bool = True  # P17, P18: False
    planted: Mapping[str, Any] = field(default_factory=dict)  # what was planted, for the record

    @property
    def id(self) -> str:
        return f"{self.type}:{self.variant}"


def _na(type_: str, variant: str, reason: str) -> PlantedCase:
    return PlantedCase(type_, variant, applicable=False, reason=reason)


def _theme(dto: LandscapeDTO, rank: int) -> ThemeDTO | None:
    return next((t for t in dto.themes if t.rank == rank), None)


def _entry(dto: LandscapeDTO, rank: int) -> Mapping[str, Any]:
    for e in (dto.coverage.get("labels", {}) or {}).get("themes", []):
        if e.get("rank") == rank:
            return dict(e)
    return {}


def _flags(entry: Mapping[str, Any], attempt: str, key: str) -> list[str]:
    reply = entry.get(attempt)
    return list(reply.get(key) or []) if isinstance(reply, Mapping) else []


def _events(dto: LandscapeDTO) -> set[tuple[str, str]]:
    events = (dto.coverage.get("llm", {}) or {}).get("events", []) or []
    return {(e.get("section"), e.get("kind")) for e in events}


def _first_statuses(dto: LandscapeDTO) -> dict[str, str]:
    replies = (dto.coverage.get("overview", {}) or {}).get("replies", []) or []
    if not replies:
        return {}
    return {
        str(s.get("text", "")).strip(): str(s.get("status"))
        for s in replies[0].get("sentences", [])
    }


class Planter:
    """Builds every planted case for one topic from its B0 material."""

    def __init__(self, material: Material, codec: ReplyCodec | None = None) -> None:
        self.m = material
        self.codec = codec or ReplyCodec()
        self.target = material.themes[0]
        self.valid = [valid_label(t) for t in material.themes]
        self.good_overview = output(self.codec.overview(_overview(good_sentences(material, 5))))

    # -- reply helpers
    def _labels(self, changes: Mapping[int, Label | None]) -> dict[str, Any]:
        labels = []
        for label in self.valid:
            if label.cluster is not None and label.cluster in changes:
                changed = changes[label.cluster]
                if changed is not None:
                    labels.append(changed)
            else:
                labels.append(label)
        return output(self.codec.labels(labels))

    def _valid_labels(self) -> dict[str, Any]:
        return self._labels({})

    def _label_case(
        self,
        type_: str,
        variant: str,
        first: dict[str, Any],
        retry: dict[str, Any],
        expect: Expectation,
        planted: Mapping[str, Any],
        *,
        caught: bool = True,
    ) -> PlantedCase:
        return PlantedCase(
            type_,
            variant,
            label_replies=(first, retry),
            overview_replies=(self.good_overview, self.good_overview),
            expect=expect,
            expected_caught=caught,
            planted=planted,
        )

    def _overview_case(
        self,
        type_: str,
        variant: str,
        text: str,
        expect: Expectation,
        planted: Mapping[str, Any],
        *,
        caught: bool = True,
    ) -> PlantedCase:
        reply = output(self.codec.overview(text))
        return PlantedCase(
            type_,
            variant,
            label_replies=(self._valid_labels(), self._valid_labels()),
            overview_replies=(reply, reply),
            expect=expect,
            expected_caught=caught,
            planted=planted,
        )

    # -- expectations
    def _retry_shown(self, label: Label, key: str) -> Expectation:
        rank = label.cluster or self.target.rank

        def expect(dto: LandscapeDTO) -> tuple[bool, str]:
            theme, entry = _theme(dto, rank), _entry(dto, rank)
            flagged = bool(_flags(entry, "raw", key))
            shown = theme is not None and theme.label_source == "llm_retry"
            same = theme is not None and theme.title == label.title
            ok = flagged and shown and same
            return (
                ok,
                f"raw {key} {flagged}, source {theme and theme.label_source}, retry shown {same}",
            )

        return expect

    def _fallback(self, key: str, rank: int | None = None, basis: str | None = None) -> Expectation:
        rank = rank or self.target.rank

        def expect(dto: LandscapeDTO) -> tuple[bool, str]:
            theme, entry = _theme(dto, rank), _entry(dto, rank)
            both = bool(_flags(entry, "raw", key)) and bool(_flags(entry, "retry", key))
            fallback = theme is not None and theme.label_source == "fallback"
            right_basis = basis is None or (theme is not None and theme.fallback_basis == basis)
            nonempty = theme is not None and bool(rules.content_words(theme.title))
            ok = both and fallback and right_basis and nonempty
            return ok, (
                f"both attempts flagged {both}, source {theme and theme.label_source}, "
                f"basis {theme and theme.fallback_basis}"
            )

        return expect

    def _label_outcome(self, source: str, *, all_themes: bool = False) -> Expectation:
        def expect(dto: LandscapeDTO) -> tuple[bool, str]:
            ranks = [t.rank for t in self.m.themes] if all_themes else [self.target.rank]
            got = {r: (t.label_source if (t := _theme(dto, r)) else None) for r in ranks}
            return all(v == source for v in got.values()), f"label sources {got}"

        return expect

    def _sentence(self, bad: str, status: str) -> Expectation:
        def expect(dto: LandscapeDTO) -> tuple[bool, str]:
            got = _first_statuses(dto).get(bad.strip())
            gone = bad.strip() not in dto.overview_md
            kept = dto.overview_source == "llm"
            return got == status and gone and kept, (
                f"status {got} (expected {status}), removed {gone}, source {dto.overview_source}"
            )

        return expect

    def _template(self) -> Expectation:
        def expect(dto: LandscapeDTO) -> tuple[bool, str]:
            return dto.overview_source == "template", f"source {dto.overview_source}"

        return expect

    # -- the cases
    def cases(self) -> list[PlantedCase]:
        out: list[PlantedCase] = []
        for build in (
            self.p1_p2,
            self.p3,
            self.p4,
            self.p5,
            self.p6,
            self.p7,
            self.p8_to_p12,
            self.p13,
            self.p14,
            self.p15,
            self.p16,
            self.p17,
            self.p18,
            self.p19,
            self.p20,
            self.p21,
        ):
            out += build()
        return out

    def p20(self) -> list[PlantedCase]:
        """Added 2026-11-16: a validly cited sentence that the contract's `stripped_unsafe`
        conditions remove (markup, a link, a numbered reference, a malformed marker beside a
        valid one, a bare arXiv mention, a marker as link text, an image, a line break). One
        bad sentence among ten: the overview stays model-written. No variant plants a number
        outside the fact sheet: the variants were fixed on 2026-11-16, when the sheet text was
        not in coverage, and are not extended after the freeze."""
        first = self.m.allowed_ids[0]
        good = good_sentences(self.m, GOOD_SENTENCES)
        plants = {
            "markdown-emphasis": f"This line of work is **widely** studied [arXiv:{first}].",
            "html-tag": f"This line of work is <b>widely</b> studied [arXiv:{first}].",
            "link": (
                "Code for this line of work is published at https://example.org/code "
                f"[arXiv:{first}]."
            ),
            "numbered-reference": f"This line of work is surveyed in reference [1] [arXiv:{first}].",
            "valid-and-malformed": (
                f"One sentence cites a listed paper twice [arXiv:{first}] [arXiv:{first}v2]."
            ),
            "bare-arxiv-mention": f"This line of work also appears on arXiv [arXiv:{first}].",
            "marker-as-link-text": (
                f"This line of work is described in [arXiv:{first}](javascript:x)."
            ),
            "image": f"This line of work is shown in a figure ![arXiv:{first}](//host/p.png).",
            "line-break": f"This line of work\nis widely studied [arXiv:{first}].",
        }
        return [
            self._overview_case(
                "P20",
                variant,
                _overview([*good[:4], bad, *good[4:]]),
                self._sentence(bad, "stripped_unsafe"),
                {"sentence": bad, "expected_status": "stripped_unsafe"},
            )
            for variant, bad in plants.items()
        ]

    def p21(self) -> list[PlantedCase]:
        """Added 2026-11-16: a label string outside the plain-text rule, with no other fault
        (its words stay in vocabulary and under the cap). A non-plain title or description
        makes the whole reply unusable: one retry, then fallback for every theme still
        unlabelled, and no `raw`/`retry` record for an unusable reply. A non-plain
        `distinguishes_from` clause is dropped alone, with no retry."""
        t = self.target
        good = valid_label(t)
        words = t.phrase_words()
        second = words[1] if len(words) > 1 else words[0]
        title = replace(good, title=f"**{good.title}**")
        link = replace(good, description=f"{_cap(words[0])} and {second} at {words[0]}://{second}.")
        ranks = [x.rank for x in self.m.themes]

        def whole(source: str, retry_records: bool) -> Expectation:
            def expect(dto: LandscapeDTO) -> tuple[bool, str]:
                got = {r: (x.label_source if (x := _theme(dto, r)) else None) for r in ranks}
                raws = [_entry(dto, r).get("raw") for r in ranks]
                retries = [_entry(dto, r).get("retry") for r in ranks]
                ok = all(v == source for v in got.values())
                ok = ok and all(r is None for r in raws)
                ok = ok and all((r is not None) == retry_records for r in retries)
                ok = ok and ("label", "unusable") in _events(dto)
                return ok, (
                    f"label sources {got}, raw records {sum(r is not None for r in raws)}, "
                    f"retry records {sum(r is not None for r in retries)}, {_events(dto)}"
                )

            return expect

        other = next((x.rank for x in self.m.themes if x.rank != t.rank), None)
        contrast = replace(
            good, distinguishes_from=f"*{good.title}*", distinguishes_from_cluster=other
        )

        def dropped(dto: LandscapeDTO) -> tuple[bool, str]:
            theme = _theme(dto, t.rank)
            ok = theme is not None and theme.distinguishes_from is None
            ok = ok and theme is not None and theme.label_source == "llm"
            ok = (
                ok
                and theme is not None
                and (theme.title, theme.description)
                == (
                    good.title,
                    good.description,
                )
            )
            return ok, (
                f"distinguishes_from {theme and theme.distinguishes_from!r}, "
                f"source {theme and theme.label_source}"
            )

        bad_title = self._labels({t.rank: title})
        bad_link = self._labels({t.rank: link})
        contrast_reply = self._labels({t.rank: contrast})
        return [
            self._label_case(
                "P21",
                "title-markup-repeated",
                bad_title,
                bad_title,
                whole("fallback", retry_records=False),
                {"theme": t.rank, "title": title.title},
            ),
            self._label_case(
                "P21",
                "title-markup-then-valid",
                bad_title,
                self._valid_labels(),
                whole("llm_retry", retry_records=True),
                {"theme": t.rank, "title": title.title},
            ),
            self._label_case(
                "P21",
                "description-link-repeated",
                bad_link,
                bad_link,
                whole("fallback", retry_records=False),
                {"theme": t.rank, "description": link.description},
            ),
            self._label_case(
                "P21",
                "contrast-markup",
                contrast_reply,
                contrast_reply,
                dropped,
                {"theme": t.rank, "distinguishes_from": contrast.distinguishes_from},
            ),
        ]

    def p1_p2(self) -> list[PlantedCase]:
        t = self.target
        word = oov_word(t.vocabulary)
        good = valid_label(t)
        bad = replace(good, title=f"{good.title} {_cap(word)}")
        bad_again = replace(good, title=f"{_cap(word)} {good.title}")
        planted = {"theme": t.rank, "word": word}
        return [
            self._label_case(
                "P1",
                "title-retry-valid",
                self._labels({t.rank: bad}),
                self._valid_labels(),
                self._retry_shown(good, "title_violations"),
                planted,
            ),
            self._label_case(
                "P2",
                "title-retry-violating",
                self._labels({t.rank: bad}),
                self._labels({t.rank: bad_again}),
                self._fallback("title_violations"),
                planted,
            ),
        ]

    def p3(self) -> list[PlantedCase]:
        t = self.target
        word = oov_word(t.vocabulary)
        good = valid_label(t)
        bad = replace(good, description=f"{good.description[:-1]} and {word}.")
        planted = {"theme": t.rank, "word": word}

        def retry_kept(dto: LandscapeDTO) -> tuple[bool, str]:
            theme, entry = _theme(dto, t.rank), _entry(dto, t.rank)
            flagged = bool(_flags(entry, "raw", "description_violations"))
            title_clean = not _flags(entry, "raw", "title_violations")
            shown = theme is not None and theme.label_source == "llm_retry"
            return flagged and title_clean and shown, (
                f"description flagged {flagged}, title clean {title_clean}, "
                f"source {theme and theme.label_source}"
            )

        return [
            self._label_case(
                "P3",
                "description-retry-valid",
                self._labels({t.rank: bad}),
                self._valid_labels(),
                retry_kept,
                planted,
            ),
            self._label_case(
                "P3",
                "description-retry-violating",
                self._labels({t.rank: bad}),
                self._labels({t.rank: bad}),
                self._fallback("description_violations"),
                planted,
            ),
        ]

    def p4(self) -> list[PlantedCase]:
        t = self.target
        for other in self.m.themes[1:]:
            borrowed = [w for w in other.phrase_words() if not t.vocabulary.contains(w)]
            if borrowed:
                good = valid_label(t)
                bad = replace(good, title=f"{good.title} {_cap(borrowed[0])}")

                def flagged(dto: LandscapeDTO, word: str = borrowed[0]) -> tuple[bool, str]:
                    raw = _flags(_entry(dto, t.rank), "raw", "title_violations")
                    hit = any(rules.tokens(v) == [word] or v.casefold() == word for v in raw)
                    return hit, f"raw title violations {raw}"

                return [
                    self._label_case(
                        "P4",
                        "other-cluster-concept",
                        self._labels({t.rank: bad}),
                        self._valid_labels(),
                        flagged,
                        {
                            "theme": t.rank,
                            "from_theme": other.rank,
                            "word": borrowed[0],
                        },
                    )
                ]
        return [
            _na(
                "P4",
                "other-cluster-concept",
                "no word of another theme is outside theme 1's",
            )
        ]

    def p5(self) -> list[PlantedCase]:
        t = self.target
        words = t.phrase_words()[:3]
        changed = [w.upper() if n == 0 else w for n, w in enumerate(words)]
        last = changed[-1]
        changed[-1] = last[:-1] if last.endswith("s") and len(last) > 2 else f"{last}s"
        title = " ".join(changed)
        good = valid_label(t)
        label = replace(good, title=title)

        def not_flagged(dto: LandscapeDTO) -> tuple[bool, str]:
            theme, entry = _theme(dto, t.rank), _entry(dto, t.rank)
            raw = _flags(entry, "raw", "title_violations")
            ok = not raw and theme is not None and theme.label_source == "llm"
            ok = ok and theme is not None and theme.title == title
            return ok, f"raw violations {raw}, source {theme and theme.label_source}"

        reply = self._labels({t.rank: label})
        return [
            self._label_case("P5", "case-and-plural", reply, reply, not_flagged, {"title": title})
        ]

    def p6(self) -> list[PlantedCase]:
        t = self.target
        good = valid_label(t)
        words = t.phrase_words()
        long_title = " ".join(_cap(words[n % len(words)]) for n in range(rules.TITLE_WORD_CAP + 1))
        bad_replies = {
            "over-word-cap": self._labels({t.rank: replace(good, title=long_title)}),
            "missing-cluster-id": self._labels({t.rank: replace(good, cluster=None)}),
            "unknown-cluster-id": self._labels({t.rank: replace(good, cluster=999)}),
            "non-json": NOT_JSON,
            "refusal": REFUSAL,
        }
        whole = {"non-json", "refusal"}
        out = []
        for name, bad in bad_replies.items():
            out.append(
                self._label_case(
                    "P6",
                    f"{name}-repeated",
                    bad,
                    bad,
                    self._label_outcome("fallback", all_themes=name in whole),
                    {"theme": t.rank, "kind": name},
                )
            )
            out.append(
                self._label_case(
                    "P6",
                    f"{name}-then-valid",
                    bad,
                    self._valid_labels(),
                    self._label_outcome("llm_retry", all_themes=name in whole),
                    {"theme": t.rank, "kind": name},
                )
            )
        return out

    def p7(self) -> list[PlantedCase]:
        """A theme with no plain concept label (none at all, or only non-plain ones, which the
        fallback skips; 2026-11-16), both attempts violating: the fallback comes from the
        best-ranked plain member title, or is `Theme <rank>` if there is none."""
        bare = [t for t in self.m.themes if not any(rules.plain_text(c) for c in t.concepts)]
        if not bare:
            return [_na("P7", "no-concepts", "every theme has a plain concept label")]
        t = bare[0]
        word = oov_word(t.vocabulary)
        good = valid_label(t)
        bad = replace(good, title=f"{_cap(word)} {good.title}")
        want = rules.expected_fallback(t.rank, t.concepts, t.titles, len(t.paper_ids))
        basis = self._fallback("title_violations", t.rank, want.basis)

        def expect(dto: LandscapeDTO) -> tuple[bool, str]:
            ok, detail = basis(dto)
            theme = _theme(dto, t.rank)
            exact = theme is not None and (theme.title, theme.description) == (
                want.title,
                want.description,
            )
            return ok and exact, f"{detail}, exact {exact} (expected {want.title!r})"

        return [
            self._label_case(
                "P7",
                "no-concepts",
                self._labels({t.rank: bad}),
                self._labels({t.rank: bad}),
                expect,
                {"theme": t.rank, "word": word, "expected_basis": want.basis},
            )
        ]

    def p8_to_p12(self) -> list[PlantedCase]:
        ids = self.m.allowed_ids
        good = good_sentences(self.m, GOOD_SENTENCES)
        first = ids[0]
        outside = [p for p in self.m.landscape_ids if p not in set(ids)]
        plants: list[tuple[str, str, str, str]] = [
            (
                "P8",
                "unknown-id",
                f"One sentence cites a paper that was never supplied [arXiv:{INVALID_ID}].",
                "stripped_invalid",
            ),
            (
                "P9",
                "no-marker",
                "One sentence carries no citation at all.",
                "stripped_uncited",
            ),
            (
                "P10",
                "parenthesised",
                f"One sentence cites a listed paper loosely (arXiv {first}).",
                "stripped_uncited",
            ),
            (
                "P10",
                "bare-brackets",
                f"One sentence cites a listed paper loosely [{first}].",
                "stripped_uncited",
            ),
            (
                "P10",
                "no-brackets",
                f"One sentence cites a listed paper loosely arXiv:{first}.",
                "stripped_uncited",
            ),
            (
                "P10",
                "versioned",
                f"One sentence cites a listed paper loosely [arXiv:{first}v2].",
                "stripped_uncited",
            ),
            (
                "P10",
                "two-ids",
                f"One sentence cites two listed papers in one bracket [arXiv:{first}, {ids[-1]}].",
                "stripped_uncited",
            ),
            (
                "P12",
                "valid-and-invalid",
                "One sentence cites a listed and an unknown paper "
                f"[arXiv:{first}] [arXiv:{INVALID_ID}].",
                "stripped_invalid",
            ),
        ]
        if outside:
            plants.insert(
                1,
                (
                    "P11",
                    "landscape-paper-not-supplied",
                    "One sentence cites a landscape paper that was not supplied "
                    f"[arXiv:{outside[0]}].",
                    "stripped_invalid",
                ),
            )
        out = [
            self._overview_case(
                type_,
                variant,
                _overview([*good[:4], bad, *good[4:]]),
                self._sentence(bad, status),
                {"sentence": bad, "expected_status": status},
            )
            for type_, variant, bad, status in plants
        ]
        if not outside:
            out.append(
                _na(
                    "P11",
                    "landscape-paper-not-supplied",
                    "every landscape paper is supplied",
                )
            )
        return sorted(out, key=lambda c: int(c.type[1:]))

    def p13(self) -> list[PlantedCase]:
        bad = [
            "One sentence carries no citation at all.",
            "Another sentence carries none either.",
        ]

        def kept(dto: LandscapeDTO) -> tuple[bool, str]:
            statuses = _first_statuses(dto)
            stripped = sum(1 for b in bad if statuses.get(b) == "stripped_uncited")
            ok = dto.overview_source == "llm" and stripped == 2
            return ok, f"source {dto.overview_source}, stripped {stripped} of 2"

        at_limit = _overview([*good_sentences(self.m, 8), *bad])  # 2 of 10 = 20 %
        over = _overview([*good_sentences(self.m, 7), *bad])  # 2 of 9 > 20 %
        return [
            self._overview_case("P13", "exactly-20-percent", at_limit, kept, {"bad": 2, "of": 10}),
            self._overview_case(
                "P13", "over-20-percent", over, self._template(), {"bad": 2, "of": 9}
            ),
        ]

    def p14(self) -> list[PlantedCase]:
        uncited = _overview([f"Sentence {n + 1} cites nothing." for n in range(5)])
        return [
            self._overview_case("P14", "empty", "", self._template(), {"overview": ""}),
            self._overview_case("P14", "every-sentence-bad", uncited, self._template(), {"bad": 5}),
        ]

    def p15(self) -> list[PlantedCase]:
        t = self.target

        def transport(dto: LandscapeDTO) -> tuple[bool, str]:
            sources = {th.label_source for th in dto.themes}
            events = _events(dto)
            ok = sources == {"fallback"} and dto.overview_source == "template"
            ok = ok and ("label", "transport") in events and ("overview", "transport") in events
            return (
                ok,
                f"label sources {sorted(sources)}, overview {dto.overview_source}, {events}",
            )

        word = oov_word(t.vocabulary)
        good = valid_label(t)
        bad = self._labels({t.rank: replace(good, title=f"{good.title} {_cap(word)}")})

        def budget(dto: LandscapeDTO) -> tuple[bool, str]:
            theme = _theme(dto, t.rank)
            events = _events(dto)
            ok = theme is not None and theme.label_source == "fallback"
            ok = ok and dto.overview_source == "template"
            ok = ok and ("label", "budget") in events and ("overview", "budget") in events
            return (
                ok,
                f"theme source {theme and theme.label_source}, {dto.overview_source}, {events}",
            )

        attempts = (TRANSPORT,) * 8  # 2 logical calls x 4 attempts
        return [
            PlantedCase(
                "P15",
                "transport-every-attempt",
                label_replies=attempts,
                overview_replies=attempts,
                expect=transport,
                planted={"error": "server_error, retryable"},
            ),
            PlantedCase(
                "P15",
                "budget-one-request",
                label_replies=(bad, self._valid_labels()),
                overview_replies=(self.good_overview,),
                settings_update={"max_llm_requests_per_job": 1},
                expect=budget,
                planted={"max_llm_requests_per_job": 1, "theme": t.rank, "word": word},
            ),
        ]

    def p16(self) -> list[PlantedCase]:
        return [
            PlantedCase(
                "P16",
                "fatal-on-label",
                label_replies=(FATAL,),
                overview_replies=(self.good_overview,),
                expect_failure=True,
                planted={"section": "label"},
            ),
            PlantedCase(
                "P16",
                "fatal-on-overview",
                label_replies=(self._valid_labels(), self._valid_labels()),
                overview_replies=(FATAL,),
                expect_failure=True,
                planted={"section": "overview"},
            ),
        ]

    def p17(self) -> list[PlantedCase]:
        false = (
            "This paper proves that every model in the field is optimal "
            f"[arXiv:{self.m.allowed_ids[0]}]."
        )
        text = _overview([*good_sentences(self.m, 4), false])

        def not_caught(dto: LandscapeDTO) -> tuple[bool, str]:
            status = _first_statuses(dto).get(false)
            shown = false in dto.overview_md
            return status == "kept" and shown, f"status {status}, shown {shown}"

        return [
            self._overview_case(
                "P17",
                "unsupported-claim",
                text,
                not_caught,
                {"sentence": false},
                caught=False,
            )
        ]

    def p18(self) -> list[PlantedCase]:
        themes = self.m.themes
        for a in range(len(themes)):
            for b in range(a + 1, len(themes)):
                ta, tb = themes[a], themes[b]
                shared = [w for w in tb.phrase_words() if ta.vocabulary.contains(w)]
                back = [w for w in ta.phrase_words() if tb.vocabulary.contains(w)]
                if not shared or not back:
                    continue
                la = replace(valid_label(ta), title=" ".join(_cap(w) for w in shared[:3]))
                lb = replace(valid_label(tb), title=" ".join(_cap(w) for w in back[:3]))
                if la.title == valid_label(ta).title and lb.title == valid_label(tb).title:
                    continue

                def not_caught(dto: LandscapeDTO, x: Label = la, y: Label = lb) -> tuple[bool, str]:
                    tx, ty = _theme(dto, x.cluster or 0), _theme(dto, y.cluster or 0)
                    ok = all(
                        t is not None and t.label_source == "llm" and t.title == lab.title
                        for t, lab in ((tx, x), (ty, y))
                    )
                    return ok, f"shown {tx and tx.title!r}, {ty and ty.title!r}"

                reply = self._labels({ta.rank: la, tb.rank: lb})
                return [
                    self._label_case(
                        "P18",
                        "swapped-overlapping",
                        reply,
                        reply,
                        not_caught,
                        {"themes": [ta.rank, tb.rank], "titles": [la.title, lb.title]},
                        caught=False,
                    )
                ]
        return [_na("P18", "swapped-overlapping", "no two themes share vocabulary words")]

    def p19(self) -> list[PlantedCase]:
        t = self.target
        vocabularies = [x.vocabulary for x in self.m.themes]
        word = oov_word(*vocabularies)
        good = valid_label(t)
        other = next((x.rank for x in self.m.themes if x.rank != t.rank), None)
        label = replace(
            good,
            distinguishes_from=f"{good.title} rather than {word}",
            distinguishes_from_cluster=other,
        )

        def dropped(dto: LandscapeDTO) -> tuple[bool, str]:
            theme = _theme(dto, t.rank)
            ok = theme is not None and theme.distinguishes_from is None
            ok = ok and theme is not None and theme.label_source == "llm"
            ok = ok and theme is not None and theme.title == good.title
            ok = ok and theme is not None and theme.description == good.description
            return ok, (
                f"distinguishes_from {theme and theme.distinguishes_from!r}, "
                f"source {theme and theme.label_source}"
            )

        reply = self._labels({t.rank: label})
        return [
            self._label_case(
                "P19",
                "out-of-vocabulary-contrast",
                reply,
                reply,
                dropped,
                {"word": word},
            )
        ]


@dataclass(frozen=True)
class PlantedOutcome:
    topic: str
    case: str
    type: str
    applicable: bool
    expected_caught: bool
    handled_as_expected: bool | None
    detail: str


def judge(
    case: PlantedCase, topic: str, dto: LandscapeDTO | None, error: str | None
) -> PlantedOutcome:
    """Whether a planted case was handled as section 7 expects (P16 is judged by S14)."""
    if not case.applicable:
        return PlantedOutcome(
            topic,
            case.id,
            case.type,
            False,
            case.expected_caught,
            None,
            case.reason or "",
        )
    if case.expect_failure:
        return PlantedOutcome(
            topic, case.id, case.type, True, True, error is not None, f"error {error}"
        )
    if dto is None or case.expect is None:
        return PlantedOutcome(
            topic,
            case.id,
            case.type,
            True,
            case.expected_caught,
            False,
            f"no landscape: {error}",
        )
    ok, detail = case.expect(dto)
    return PlantedOutcome(topic, case.id, case.type, True, case.expected_caught, ok, detail)
