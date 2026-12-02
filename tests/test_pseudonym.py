"""A pseudonym must not be reversible from the public list of users."""
import hashlib

from plant_copilot import auth, config, governance


def test_pseudonym_is_keyed_and_stable(tmp_path, monkeypatch):
    monkeypatch.delenv("PLANT_SESSION_SECRET", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    names = [u["name"] for u in auth.list_users()]
    assert names
    for n in names:
        p = governance.pseudonym(n)
        assert p.startswith("עובד-") and p == governance.pseudonym(n)          # stable on one server
        # the old, unkeyed form: anyone could rebuild it from /api/users
        assert p != "עובד-" + hashlib.sha256(("plant|" + n).encode("utf-8")).hexdigest()[:5].upper()
        assert p != "עובד-" + hashlib.sha256(n.encode("utf-8")).hexdigest()[:5].upper()
    assert len({governance.pseudonym(n) for n in names}) == len(names)


def test_pseudonym_differs_between_servers(tmp_path, monkeypatch):
    monkeypatch.delenv("PLANT_SESSION_SECRET", raising=False)
    a, b = tmp_path / "a", tmp_path / "b"
    monkeypatch.setattr(config, "DATA_DIR", a)
    pa = governance.pseudonym("דנה לוי")
    monkeypatch.setattr(config, "DATA_DIR", b)
    assert governance.pseudonym("דנה לוי") != pa
