import os, sys, tempfile, itertools
import pytest

_tmp = tempfile.mkdtemp()
os.environ["CAMPUSCARE_DB"] = os.path.join(_tmp, "test.db")
os.environ["CAMPUSCARE_UPLOADS"] = os.path.join(_tmp, "uploads")
os.environ["ADMIN_PASSWORD"] = "admin-test-pw"
os.environ["SCHEDULER"] = "0"
os.environ["DEMO_STAFF"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as campus  # noqa: E402

_ids = itertools.count(1)


class Client:
    """Flask test client that sends the CSRF token like the real frontend does."""
    def __init__(self):
        self.c = campus.app.test_client()
        self.token = self.c.get("/api/me").get_json()["csrf"]

    def req(self, method, url, **kw):
        kw.setdefault("headers", {})["X-CSRF-Token"] = self.token
        return getattr(self.c, method)(url, **kw)

    def get(self, url, **kw): return self.req("get", url, **kw)
    def post(self, url, json=None, **kw): return self.req("post", url, json=json, **kw)
    def patch(self, url, json=None, **kw): return self.req("patch", url, json=json, **kw)
    def put(self, url, json=None, **kw): return self.req("put", url, json=json, **kw)


@pytest.fixture(autouse=True)
def reset_throttle():
    campus.FAILS.clear()


@pytest.fixture
def student():
    c = Client()
    n = next(_ids)
    r = c.post("/api/register", {"name": f"Test Student {n}", "email": f"t{n}@x.edu", "password": "secret1"})
    assert r.status_code == 201
    c.email = f"t{n}@x.edu"
    return c


@pytest.fixture
def admin():
    c = Client()
    assert c.post("/api/login", {"email": "admin@campus.edu", "password": "admin-test-pw", "role": "admin"}).status_code == 200
    return c


def report(c, title="Fan not working in the hostel room", desc="The ceiling fan makes noise and stops.", cat="Hostel", loc="Hostel B, 2nd floor", **extra):
    # force=1: file a separate ticket even though earlier tests reported similar text (the app would otherwise add a +1)
    r = c.post("/api/issues", {"title": title, "description": desc, "category": cat, "location": loc, "force": "1", **extra})
    assert r.status_code == 201, r.get_json()
    return r.get_json()
