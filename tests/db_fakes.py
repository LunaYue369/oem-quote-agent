from test_graph import ONE_SHOT, Fake, Run

PID = "3f2a9c1e-7b4d-4c1a-9e2f-0a1b2c3d4e5f"


class FakeCursor:

    def __init__(self, *results, rowcount=1):
        self.results = list(results)
        self.executed = []
        self.rowcount = rowcount

    def execute(self, sql, params):
        self.executed.append((" ".join(sql.split()), params))

    def fetchone(self):
        return self.results.pop(0)


def quote_and_view(monkeypatch):
    fake = Fake()
    fake.install(monkeypatch)
    run = Run(fake)
    run.start(ONE_SHOT)
    state = run.state()
    return state["quote"], state["quote_view"]
