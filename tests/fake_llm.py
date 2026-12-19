import json
from types import SimpleNamespace

_KEEP = object()


class FakeClient:

    def __init__(self, *replies):
        self._replies = [r if isinstance(r, Reply) else Reply(r) for r in replies]
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        r = self._replies[len(self.calls) - 1]
        if r.error is not None:
            raise r.error
        message = SimpleNamespace(content=r.content, refusal=r.refusal)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason=r.finish_reason, message=message)])


class Reply:

    def __init__(self, payload=None, *, content=_KEEP, finish_reason="stop", refusal=None, error=None):
        self.content = json.dumps(payload, ensure_ascii=False) if content is _KEEP else content
        self.finish_reason = finish_reason
        self.refusal = refusal
        self.error = error
