from datetime import datetime, timedelta, timezone

from saw.collect.files import file_terms, store_file

NOW = datetime(2026, 10, 2, 6, 0, tzinfo=timezone.utc)
CUTOFF = NOW - timedelta(days=30)


class FakeSession:
    def __init__(self):
        self.rows = {}

    def get(self, _model, key):
        return self.rows.get(key)

    def add(self, row):
        self.rows[row.id] = row


def item(id_="A1", days_ago=1, **extra):
    return {
        "id": id_,
        "name": "Plan.docx",
        "webUrl": "https://example.sharepoint.com/Plan.docx",
        "lastModifiedDateTime": (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lastModifiedBy": {"user": {"displayName": "Sam Lee", "email": "Sam@Corp.com"}},
        "parentReference": {"driveId": "d1"},
        **extra,
    }


def test_file_terms_uses_name_and_long_keywords_deduped():
    assert file_terms("Apollo", ["apollo", "ap", "migration", "roadmap", "budget"]) == ["Apollo", "migration", "roadmap"]
    assert file_terms("Apollo", None) == ["Apollo"]
    assert file_terms("Apollo", ["  ", "abc"]) == ["Apollo"]


def test_store_file_upserts_and_dedupes():
    s, seen = FakeSession(), {}
    row = store_file(s, seen, item(), "sharepoint", 1, CUTOFF, NOW)
    assert row.id == "d1:A1" and row.modified_by == "Sam Lee" and row.modified_by_email == "sam@corp.com"
    assert not row.is_folder and row.project_id == 1
    again = store_file(s, seen, item(name="Plan v2.docx"), "sharepoint", 2, CUTOFF, NOW)
    assert again is row and len(s.rows) == 1
    assert row.name == "Plan v2.docx" and row.project_id == 1  # first project keeps it


def test_store_file_skips_old_and_undated_and_marks_folders():
    s, seen = FakeSession(), {}
    assert store_file(s, seen, item(days_ago=45), "onedrive", 1, CUTOFF, NOW) is None
    assert store_file(s, seen, item(lastModifiedDateTime=None), "onedrive", 1, CUTOFF, NOW) is None
    assert store_file(s, seen, {"name": "no id"}, "onedrive", 1, CUTOFF, NOW) is None
    folder = store_file(s, seen, item("F1", folder={"childCount": 3}), "onedrive", 1, CUTOFF, NOW)
    assert folder.is_folder and folder.source == "onedrive"
    assert list(s.rows) == ["d1:F1"]
