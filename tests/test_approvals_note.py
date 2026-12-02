"""A decision that is refused must not leave the refused person's note on the request."""
import pytest

from plant_copilot import approvals


def _item(db):
    return approvals.create("pilot", "מסך", "דנה לוי", "כותרת", "בקשה", ["ראיה"], "נמוך", ["פיילוט"], "פעולה",
                            ref="t:1", path=db)


def test_refused_decision_stores_no_note(tmp_path):
    db = tmp_path / "approvals.db"
    it = _item(db)
    with pytest.raises(PermissionError):
        approvals.decide(it["id"], "return", "דנה לוי", note="חסר", path=db)   # the proposer cannot decide
    assert approvals.comments(it["id"], db) == []
    with pytest.raises(KeyError):
        approvals.decide("ap-999", "approve", "יוסי כהן", note="אין בקשה כזו", path=db)
    assert approvals.comments("ap-999", db) == []


def test_accepted_decision_stores_the_note_once(tmp_path):
    db = tmp_path / "approvals.db"
    it = _item(db)
    out = approvals.decide(it["id"], "return", "יוסי כהן", note="להשלים ראיות", path=db)
    assert out["status"] == "RETURNED" and "_decided" not in out
    assert [c["text"] for c in approvals.comments(it["id"], db)] == ["להשלים ראיות"]
    out = approvals.decide(it["id"], "approve", "יוסי כהן", note="אושר", path=db)
    assert out["status"] == "APPROVED" and "_decided" not in out
    # a request that is already decided is not decided again, and takes no further note through decide()
    out = approvals.decide(it["id"], "reject", "אילייה נודלמן", note="מאוחר מדי", path=db)
    assert out["status"] == "APPROVED" and "_decided" not in out
    assert [c["text"] for c in approvals.comments(it["id"], db)] == ["להשלים ראיות", "אושר"]
