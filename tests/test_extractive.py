from __future__ import annotations

from voicedesk.answer import NO_ANSWER, SentenceAssembler, build_request
from voicedesk.extractive import extractive_answer, passages_from, sentences
from voicedesk.knowledge import Knowledge, Passage

KNOWLEDGE = Knowledge()


def answer(question: str, prop: str = "beach-resort") -> str:
    passages = KNOWLEDGE.search(question, prop)
    return extractive_answer(build_request(question, prop, passages))


def test_passages_are_parsed_without_their_labels() -> None:
    passages = KNOWLEDGE.search("What time is check-out?", "beach-resort")
    question, found = passages_from(build_request("What time is check-out?", "beach-resort", passages))
    assert question == "What time is check-out?"
    assert [n for n, _ in found] == list(range(1, len(passages) + 1))
    assert all(not text.startswith(("(", ">")) and ")" not in text[:3] for _, text in found)
    assert found[0][1] == passages[0].text.strip()


def test_sentences_drop_headings_bullets_and_fragments() -> None:
    text = "## Pets\n- Dogs are welcome up to 40 lbs.\n- Fee: $75\nNo cats are allowed in any room at all."
    assert sentences(text) == ["Dogs are welcome up to 40 lbs.", "No cats are allowed in any room at all."]
    table = "| Platinum | 40+ | 4:00 PM (guaranteed) | Bottle of wine |\nLate check-out is free for members."
    assert sentences(table) == ["Late check-out is free for members."]


def test_answers_quote_the_matching_sentence_with_a_citation() -> None:
    out = answer("What time is check-out?")
    assert "11" in out and "check-out" in out.lower() and out.endswith("].")
    spoken = list(SentenceAssembler().feed(out + " "))
    assert spoken and spoken[0].citations


def test_section_heading_counts_toward_the_match() -> None:
    # Dev D10: "The password is printed on the key card sleeve." sits under the "Wi-Fi" heading.
    out = answer("What's the wifi password?")
    assert "password" in out.lower() and "key card" in out.lower()


def test_place_names_alone_do_not_make_an_answer() -> None:
    # Dev D11: "Beach Resort" in a menu heading counted as a match for "Does the beach resort have a kids club?".
    text = "Main Restaurant - Beach Resort. Open daily for all hotel guests."
    menu = Passage("m#0", text, "beach-resort", "Menu", "Menu")
    request = build_request("Does the beach resort hotel have a helipad?", "beach-resort", [menu])
    assert extractive_answer(request) == NO_ANSWER


def test_staff_notes_never_reach_a_caller() -> None:
    # Decision 15: Stage 1's front-desk notes (staff names, a room number, a planted instruction) are not public.
    assert all("front_desk_notes" not in p.id for p in KNOWLEDGE.all_passages())
    for question in ("Is parking at the lodge 20 dollars a night?", "Are there bike rentals?", "early check-in fee"):
        found = KNOWLEDGE.search(question, "mountain-lodge")
        assert found and all("notes" not in p.title.lower() for p in found)


def test_no_answer_when_nothing_matches() -> None:
    assert answer("") == NO_ANSWER
    assert extractive_answer(build_request("Is there a helipad?", "beach-resort", [])) == NO_ANSWER
