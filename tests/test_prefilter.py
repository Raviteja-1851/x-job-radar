from tests.helpers import post

from x_job_radar.prefilter import prefilter_post

ROLES = ["AI Engineer", "Machine Learning Engineer"]
EXCLUDED = ["unpaid", "c2c", "volunteer"]


def decide(text: str, **overrides: object) -> str:
    decision = prefilter_post(
        post(text, **overrides),
        target_roles=ROLES,
        excluded_keywords=EXCLUDED,
        lang="en",
    )
    return "kept" if decision.keep else decision.reason


def test_hiring_post_is_kept() -> None:
    text = "We're hiring an AI Engineer to build agents. Remote in the US. Apply today."
    assert decide(text) == "kept"


def test_team_is_hiring_is_kept() -> None:
    text = "My team is hiring ML engineers in New York. Two years of Python required here."
    assert decide(text) == "kept"


def test_celebration_is_dropped() -> None:
    text = "I'm thrilled to announce I've joined Lumenforge Labs as an AI engineer today."
    assert decide(text) == "not_an_opening_pattern"


def test_giveaway_is_dropped() -> None:
    text = "Follow and RT to win a GPU giveaway. This is not a job. #airdrop today."
    assert decide(text) == "not_an_opening_pattern"


def test_excluded_keyword_is_case_insensitive() -> None:
    text = "C2C contract: we're hiring an AI engineer for a client. Remote US. DM me."
    assert decide(text) == "excluded_keyword:c2c"


def test_unrelated_hiring_is_dropped() -> None:
    text = "We're hiring baristas in Portland this weekend. Espresso experience required."
    assert decide(text) == "no_target_role"


def test_retweet_and_short_and_language() -> None:
    hiring = "We're hiring an AI Engineer for a remote US role starting this month."
    assert decide(hiring, is_retweet=True) == "retweet"
    assert decide("RT @someone: " + hiring) == "retweet"
    assert decide("hiring now") == "too_short"
    assert decide(hiring, lang="fr") == "language"
    assert decide("Nice weather for a walk around the block this morning, friends.") == (
        "no_hiring_intent"
    )
