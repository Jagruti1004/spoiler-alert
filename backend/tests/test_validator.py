from app.text import distinctive_words, normalize, stem
from app.validator import Clue, ClueSet, NameRules, closest_sentence, evidence_in_plot, validate

from .conftest import GOOD_CLUES, PLOT, make_meta


def rules_for(meta=None) -> NameRules:
    meta = meta or make_meta()
    return NameRules.build(meta.title, meta.original_title, [(c.name, c.character) for c in meta.cast])


def clueset(clues=GOOD_CLUES) -> ClueSet:
    return ClueSet(clues=[Clue(text=t, evidence=e) for t, e in clues])


def with_clue(n: int, text: str | None = None, evidence: str | None = None) -> ClueSet:
    clues = list(GOOD_CLUES)
    t, e = clues[n - 1]
    clues[n - 1] = (text if text is not None else t, evidence if evidence is not None else e)
    return clueset(clues)


def codes(violations) -> set[tuple[int | None, str]]:
    return {(v.clue, v.code) for v in violations}


# ------------------------------------------------------------------ text helpers


def test_normalize_ignores_case_punctuation_accents_and_whitespace():
    assert normalize("  Ravi’s  “lamp”—ROOM… Café ") == "ravi s lamp room cafe"


def test_distinctive_words_drop_stopwords_numbers_and_short_words():
    assert distinctive_words("The Keeper of Storms") == {"keeper", "storms"}
    assert distinctive_words("3 Idiots") == {"idiots"}
    assert distinctive_words("Kuch Kuch Hota Hai") == {"kuch", "hota"}


def test_stem_matches_simple_plurals():
    assert stem("storms") == stem("storm")
    assert stem("idiots") == "idiot"


# ------------------------------------------------------------------ happy path


def test_good_clue_set_passes():
    assert validate(clueset(), PLOT, rules_for()) == []


# ------------------------------------------------------------------ count, length, duplicate


def test_wrong_number_of_clues():
    v = validate(clueset(GOOD_CLUES[:9]), PLOT, rules_for())
    assert (None, "count") in codes(v)


def test_length_limits():
    assert (3, "length") in codes(validate(with_clue(3, text="Too short"), PLOT, rules_for()))
    assert (3, "length") in codes(validate(with_clue(3, text="word " * 31), PLOT, rules_for()))


def test_duplicate_clue():
    v = validate(with_clue(2, text=GOOD_CLUES[0][0]), PLOT, rules_for())
    assert (2, "duplicate") in codes(v)


# ------------------------------------------------------------------ evidence grounding


def test_evidence_must_be_in_plot_and_hint_names_closest_sentence():
    v = validate(with_clue(4, evidence="Asha is writing a story about pirates who hide silver"), PLOT, rules_for())
    assert (4, "evidence") in codes(v)
    msg = next(x.message for x in v if x.code == "evidence")
    assert "closest plot sentence" in msg and "smugglers" in msg


def test_evidence_survives_punctuation_and_case_changes():
    v = validate(with_clue(8, evidence="ravi switches off the lamp, so the smugglers ship runs aground!"), PLOT, rules_for())
    assert v == []


def test_evidence_too_short_is_rejected():
    assert (1, "evidence") in codes(validate(with_clue(1, evidence="hates visitors"), PLOT, rules_for()))


def test_pronoun_swapped_for_name_is_not_a_quote():
    # the real bug from the build: "He befriends" quoted as "Rancho befriends"
    assert (2, "evidence") in codes(validate(with_clue(2, evidence="Ravi feeds a one-eyed cat named Biscuit"), PLOT, rules_for()))


def test_elided_quote_passes_when_fragments_are_in_order_and_close():
    plot_norm = f" {normalize(PLOT)} "
    assert evidence_in_plot("Karan returns with the smugglers ... faked his own death", plot_norm)
    assert evidence_in_plot("Karan returns with the smugglers … faked his own death", plot_norm)


def test_elided_quote_fails_out_of_order_too_short_or_too_far_apart():
    plot_norm = f" {normalize(PLOT)} "
    assert not evidence_in_plot("faked his own death ... Karan returns with the smugglers", plot_norm)
    assert not evidence_in_plot("Karan returns ... death", plot_norm)
    # both fragments are real, but ~150 words apart
    assert not evidence_in_plot("a lighthouse keeper on a remote island ... Biscuit sleeps on the guestbook", plot_norm)


def test_closest_sentence_returns_none_for_unrelated_text():
    assert closest_sentence("quantum physics lecture", ["A cat sleeps."]) is None


# ------------------------------------------------------------------ title words


def test_title_word_is_banned_in_every_clue_including_plurals():
    v = validate(with_clue(1, text="Someone keeps away from a storm and visitors."), PLOT, rules_for())
    assert (1, "title") in codes(v)
    v = validate(with_clue(10, text="Arjun Kapoorwala plays the keeper of the lamp."), PLOT, rules_for())
    assert (10, "title") in codes(v)


def test_non_latin_original_title_is_ignored():
    meta = make_meta(original_title="तूफ़ानों का रखवाला")
    assert validate(clueset(), PLOT, rules_for(meta)) == []


def test_latin_original_title_words_are_banned_too():
    meta = make_meta(original_title="Toofan Ka Rakhwala")
    v = validate(with_clue(3, text="A toofan at sea brings an uninvited guest."), PLOT, rules_for(meta))
    assert (3, "title") in codes(v)


# ------------------------------------------------------------------ actor vs character names


def test_actor_full_name_only_allowed_in_clue_10():
    v = validate(with_clue(9, text="Meera Sundaram gets her front-page scoop."), PLOT, rules_for())
    assert (9, "actor") in codes(v)
    assert validate(clueset(), PLOT, rules_for()) == []  # clue 10 names Arjun Kapoorwala


def test_actor_surname_alone_is_caught():
    v = validate(with_clue(5, text="Sundaram's pet is a better detective than the humans."), PLOT, rules_for())
    assert (5, "actor") in codes(v)


def test_character_names_allowed_anywhere():
    v = validate(with_clue(1, text="Ravi really, really does not want company."), PLOT, rules_for())
    assert v == []


def test_surname_shared_with_a_character_is_allowed():
    # actor "Kabir Mehra" plays "Karan Mehra": "Mehra" is a character name, so it is allowed
    v = validate(with_clue(6, text="Underground, the Mehra family secret turns up next to some loot."), PLOT, rules_for())
    assert v == []


# ------------------------------------------------------------------ copying


def test_copying_six_consecutive_plot_words_is_rejected():
    v = validate(with_clue(3, text="Then a fishing boat crashes on the rocks one night."), PLOT, rules_for())
    assert (3, "copy") in codes(v)
