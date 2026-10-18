from __future__ import annotations

from datetime import UTC, datetime

from app.ingestion.dedupe import dedupe_papers
from app.ingestion.models import AuthorDTO, PaperDTO


def paper(
    id_: str = "2005.11401",
    title: str = "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
    authors: tuple[str, ...] = ("Patrick Lewis", "Ethan Perez"),
    updated: str = "2020-05-22",
    **kw: object,
) -> PaperDTO:
    return PaperDTO(
        id=id_,
        title=title,
        abstract="abstract",
        authors=[AuthorDTO(name=a) for a in authors],
        updated_at=datetime.fromisoformat(updated).replace(tzinfo=UTC),
        **kw,  # type: ignore[arg-type]
    )


def test_same_id_collapses_and_later_update_wins():
    old = paper(updated="2020-05-22", version=1, categories=["cs.CL"])
    new = paper(updated="2021-04-12", version=4, categories=["cs.LG"])
    result = dedupe_papers([old, new])
    assert result.removed == 1
    (kept,) = result.papers
    assert kept.version == 4
    assert kept.categories == ["cs.LG", "cs.CL"]  # merged, winner's first


def test_doi_match_collapses_different_ids():
    a = paper("1111.0001", title="Alpha", doi="10.1/ABC", authors=("A One",))
    b = paper(
        "2222.0002", title="Totally different", doi="https://doi.org/10.1/abc", authors=("B Two",)
    )
    assert len(dedupe_papers([a, b]).papers) == 1


def test_doi_backfilled_from_loser():
    a = paper(updated="2021-01-01")
    b = paper(updated="2020-01-01", doi="10.1/x", comment="NeurIPS 2020")
    (kept,) = dedupe_papers([a, b]).papers
    assert kept.doi == "10.1/x" and kept.comment == "NeurIPS 2020"


def test_exact_normalised_title_with_shared_author_collapses():
    a = paper("1.1", title="Attention: A Survey")
    b = paper("2.2", title="attention a survey!", authors=("Ethan Perez",))
    assert len(dedupe_papers([a, b]).papers) == 1


def test_near_identical_titles_with_shared_author_collapse():
    a = paper("1.1", title="Dense Passage Retrieval for Open-Domain Question Answering")
    b = paper("2.2", title="Dense Passage Retrieval for Open Domain Question Answering (Extended)")
    assert len(dedupe_papers([a, b]).papers) == 1


def test_same_title_with_disjoint_authors_does_not_collapse():
    a = paper("1.1", title="A Survey", authors=("Alice Smith",))
    b = paper("2.2", title="A Survey", authors=("Bob Jones",))
    assert len(dedupe_papers([a, b]).papers) == 2


def test_near_title_with_disjoint_authors_does_not_collapse():
    a = paper(
        "1.1", title="Dense Passage Retrieval for Question Answering", authors=("Alice Smith",)
    )
    b = paper(
        "2.2", title="Dense Passage Retrieval for Question Answering!!", authors=("Bob Jones",)
    )
    assert len(dedupe_papers([a, b]).papers) == 2


def test_different_titles_with_shared_author_do_not_collapse():
    a = paper("1.1", title="Retrieval Augmented Generation")
    b = paper("2.2", title="Mixture of Experts Routing")
    assert len(dedupe_papers([a, b]).papers) == 2


def test_surname_matching_ignores_accents_and_initials():
    a = paper("1.1", title="Same Title", authors=("José Müller",))
    b = paper("2.2", title="Same Title", authors=("J. Muller",))
    assert len(dedupe_papers([a, b]).papers) == 1


def test_order_follows_first_appearance_and_is_stable():
    ps = [
        paper("1.1", title="One", authors=("A A",)),
        paper("2.2", title="Two", authors=("B B",)),
        paper("1.1", title="One", authors=("A A",)),
    ]
    out = dedupe_papers(ps).papers
    assert [p.id for p in out] == ["1.1", "2.2"]


def test_empty_input():
    assert dedupe_papers([]).papers == []
