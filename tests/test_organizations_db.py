import uuid

from persistence import organizations_db

ORG = "6c1d8e2a-4b7f-4e09-a3d5-1f2e3d4c5b6a"
Heron = "0e9f8a7b-1c2d-4e3f-8a9b-0c1d2e3f4a5b"


class FakeCursor:

    def __init__(self, *rows, all_rows=()):
        self.rows = list(rows)
        self.all_rows = list(all_rows)
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchone(self):
        return self.rows.pop(0)

    def fetchall(self):
        return self.all_rows


def test_list_organizations():
    cur = FakeCursor(all_rows=[(uuid.UUID(ORG), "Acme Devices Inc."), (uuid.UUID(Heron), "Heron")])
    assert organizations_db.list_organizations(cur) == [{"id": ORG, "name": "Acme Devices Inc."}, {"id": Heron, "name": "Heron"}]
    assert cur.executed == [("select id, name from organizations order by lower(name)", None)]


def test_list_organizations_empty():
    assert organizations_db.list_organizations(FakeCursor()) == []


def test_create_organization_new():
    cur = FakeCursor((uuid.UUID(ORG), "Acme Devices Inc."))
    assert organizations_db.create_organization(cur, "Acme Devices Inc.") == ({"id": ORG, "name": "Acme Devices Inc."}, True)
    assert cur.executed == [
        ("insert into organizations (name) values (%s) on conflict (lower(name)) do nothing returning id, name", ("Acme Devices Inc.",))
    ]


def test_create_organization_existing():
    cur = FakeCursor(None, (uuid.UUID(Heron), "Heron"))
    assert organizations_db.create_organization(cur, "reference_case") == ({"id": Heron, "name": "Heron"}, False)
    assert cur.executed[1] == ("select id, name from organizations where lower(name) = lower(%s)", ("reference_case",))
