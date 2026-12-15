"""A connection that drops part way through a model reply (14 Dec 2026).

The chat's check step lost a finished answer when the stream was cut off ("peer closed connection without
sending complete message body"). Now the request is asked once more, and if the check still cannot run the
answer is shown as not checked instead of being thrown away."""
from types import SimpleNamespace

import httpx
import pytest

from mangotree.brain import agent, llm, verify


class _Stream:
    def __init__(self, events, final, fail):
        self.events, self.final, self.fail = events, final, fail

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        for e in self.events:
            yield e
        if self.fail:
            raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")

    def get_final_message(self):
        if self.fail:
            list(self)
        return self.final


class _Client:
    """Hands out streams in order: True = this one drops, False = it completes."""

    def __init__(self, plan, final):
        self.plan, self.final, self.calls = list(plan), final, 0
        self.messages = SimpleNamespace(stream=self._stream)

    def _stream(self, **params):
        self.calls += 1
        fail = self.plan.pop(0)
        events = [SimpleNamespace(type="text", text="half an ans")] if fail else [SimpleNamespace(type="text", text="The answer.")]
        return _Stream(events, self.final, fail)


class _Block(SimpleNamespace):
    def model_dump(self, **k):
        return {"type": self.type, "text": self.text}


def _message(text):
    return SimpleNamespace(content=[_Block(type="text", text=text)], stop_reason="end_turn", usage=None)


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm.METER, "record_anthropic", lambda *a, **k: None)
    monkeypatch.setattr(agent.METER, "record_anthropic", lambda *a, **k: None)
    monkeypatch.setattr(llm, "usage_dict", lambda r: {})
    monkeypatch.setattr(agent, "usage_dict", lambda r: {})


def test_dropped_is_a_broken_stream_not_a_bad_request():
    assert llm.dropped(httpx.RemoteProtocolError("x"))
    assert llm.dropped(httpx.ReadTimeout("x"))
    assert not llm.dropped(ValueError("x"))
    assert not llm.dropped(llm.BrainError("x"))


def test_structured_asks_once_more_after_a_drop(monkeypatch, quiet):
    fake = _Client([True, False], _message('{"ok": true}'))
    monkeypatch.setattr(llm, "client", lambda: fake)
    r = llm.structured(system="s", user="u", schema={"type": "object"}, effort="low", label="t")
    assert r["data"] == {"ok": True}
    assert fake.calls == 2


def test_two_drops_reach_the_caller(monkeypatch, quiet):
    fake = _Client([True, True], _message("{}"))
    monkeypatch.setattr(llm, "client", lambda: fake)
    with pytest.raises(httpx.RemoteProtocolError):
        llm.structured(system="s", user="u", schema={"type": "object"}, effort="low", label="t")
    assert fake.calls == 2


def test_the_check_says_it_could_not_run_instead_of_failing_the_answer(monkeypatch, quiet):
    fake = _Client([True, True], _message("{}"))
    monkeypatch.setattr(llm, "client", lambda: fake)
    v = verify.check(system=[{"type": "text", "text": "s"}], asked="q", written="a", evidence="", freshness="", kind="answer")
    assert v["ran"] is False and v["problems"] == [] and "peer closed" in v["error"]


def test_a_real_error_in_the_check_is_not_hidden(monkeypatch, quiet):
    def boom(**k):
        raise ValueError("a bug, not a dropped connection")
    monkeypatch.setattr(verify, "structured", boom)
    with pytest.raises(ValueError):
        verify.check(system=[{"type": "text", "text": "s"}], asked="q", written="a", evidence="", freshness="", kind="answer")


def test_the_writer_forgets_the_half_round_and_keeps_the_full_one(monkeypatch, quiet):
    fake = _Client([True, False], _message("The answer."))
    monkeypatch.setattr(llm, "client", lambda: fake)
    kit = SimpleNamespace(specs=lambda: [])
    res = agent.run_loop(system=[{"type": "text", "text": "s"}], messages=[{"role": "user", "content": "q"}],
                         toolkit=kit, effort="low", max_rounds=2)
    assert res.text == "The answer."
    assert fake.calls == 2
