from sandbox_bridge.utils.links import SITE_URL, feedback_url


def test_feedback_url_ko():
    assert feedback_url("ko") == f"{SITE_URL}/ko/updates/#feedback"


def test_feedback_url_en():
    assert feedback_url("en") == f"{SITE_URL}/en/updates/#feedback"


def test_feedback_url_unknown_falls_back_to_en():
    assert feedback_url("fr") == f"{SITE_URL}/en/updates/#feedback"
    assert feedback_url("") == f"{SITE_URL}/en/updates/#feedback"
