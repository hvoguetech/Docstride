"""@mention → Slack DM (lightweight 'ask the right person' loop).

When a comment/spec @mentions someone, DM them on Slack (resolved by email) so the ask reaches them
where they work — the in-app inbox mention still stands. Best-effort / fail-open."""

import uuid


def _mention(db, ws, author, target):
    from app.models.mention import Mention
    m = Mention(source_type="spec_body", source_id=uuid.uuid4(), workspace_id=ws.id,
                mentioned_user_id=target.id, author_id=author.id)
    db.add(m)
    db.flush()
    return m


def test_notify_dms_mentioned_user(db, owner, support_ws, make_user, monkeypatch):
    from app.services import mentions, slack_install
    from app.services.connectors import slack_api

    target = make_user(user_type="human")
    m = _mention(db, support_ws, owner, target)

    monkeypatch.setattr(slack_install, "bot_token_for_workspace", lambda _db, ws_id: "xoxb-test")
    monkeypatch.setattr(slack_api, "lookup_user_by_email",
                        lambda tok, email: "U999" if email == target.email else None)
    sent: dict = {}
    monkeypatch.setattr(slack_api, "post_message",
                        lambda tok, ch, text: (sent.update(channel=ch, text=text) or True))

    mentions.notify_mention_slack(m.id, db=db)

    assert sent.get("channel") == "U999"                 # DM'd the mentioned person's Slack id
    assert f"@{owner.username}" in sent["text"]           # names who mentioned them


def test_notify_noop_without_slack_install(db, owner, support_ws, make_user, monkeypatch):
    from app.services import mentions, slack_install
    from app.services.connectors import slack_api

    target = make_user(user_type="human")
    m = _mention(db, support_ws, owner, target)

    monkeypatch.setattr(slack_install, "bot_token_for_workspace", lambda _db, ws_id: None)  # not installed
    calls = {"n": 0}
    monkeypatch.setattr(slack_api, "post_message", lambda *a, **k: calls.__setitem__("n", calls["n"] + 1) or True)

    mentions.notify_mention_slack(m.id, db=db)
    assert calls["n"] == 0                                # no install → no DM (fail-open)


def test_notify_noop_when_user_not_on_slack(db, owner, support_ws, make_user, monkeypatch):
    from app.services import mentions, slack_install
    from app.services.connectors import slack_api

    target = make_user(user_type="human")
    m = _mention(db, support_ws, owner, target)

    monkeypatch.setattr(slack_install, "bot_token_for_workspace", lambda _db, ws_id: "xoxb-test")
    monkeypatch.setattr(slack_api, "lookup_user_by_email", lambda tok, email: None)  # email not on this Slack
    calls = {"n": 0}
    monkeypatch.setattr(slack_api, "post_message", lambda *a, **k: calls.__setitem__("n", calls["n"] + 1) or True)

    mentions.notify_mention_slack(m.id, db=db)
    assert calls["n"] == 0
