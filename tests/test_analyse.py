from types import SimpleNamespace

from saw.analyse import ANALYSIS_VERSION, _apply, _specific


def test_specific_drops_boilerplate_asks():
    asks = [
        {"text": "Reply if you believe this reminder was sent to you in error", "from": "HR"},
        {"text": "Please do not reply to this email"},
        {"text": "Contact the helpdesk for support"},
        {"text": "Send Loryan's SOW review to Jane by Friday", "from": "Jane"},
    ]
    assert [a["text"] for a in _specific(asks)] == ["Send Loryan's SOW review to Jane by Friday"]


def test_apply_filters_and_stamps_version():
    t = SimpleNamespace(status_locked=False, status=None)
    _apply(
        t,
        {
            "status": "waiting_on_me",
            "asks_of_me": [{"text": "Unsubscribe here"}, {"text": "Approve the timesheet", "from": "Sam"}],
            "my_commitments": [],
            "their_commitments": [],
            "importance": 3,
        },
    )
    assert t.asks == [{"text": "Approve the timesheet", "from": "Sam"}]
    assert t.analysis_version == ANALYSIS_VERSION
    assert t.status == "waiting_on_me"
