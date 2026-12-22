"""HTTP-level regression tests for SkillBank (pytest + requests).

These sit beside the 40-case Selenium suite rather than inside it: the Selenium
suite is the documented deliverable and drives the UI, while these talk to the app
over plain HTTP. That makes them fast, and lets them cover what a browser cannot
easily reach: requests without a CSRF token, forged form posts, and branches that
need the database put into an unusual state first.

The app must be running and the database reachable, exactly as for the Selenium
suite (see sb_config.py). Every test starts from a freshly reset database.

    pip install pytest requests
    python -m pytest tests/test_http.py -v
"""
import re

import pytest
import requests

import reset_db
from sb_config import BASE, mysql

PASSWORD = "password123"
AYESHA = "ayesha@skillbank.test"   # teaches Python, wants Guitar
RAHIM = "rahim@skillbank.test"     # teaches Guitar, wants Python
ADMIN = "admin@skillbank.test"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def db(sql):
    proc = mysql(["-N", "-B", "-e", sql], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def db_int(sql):
    value = db(sql)
    return int(value) if value else None


def credits_of(email):
    return db_int("SELECT credits FROM skillbank.users WHERE email='%s';" % email)


def offer_id(title):
    return db_int("SELECT id FROM skillbank.offers WHERE title='%s' LIMIT 1;" % title)


def skill_id(name):
    return db_int("SELECT id FROM skillbank.skills WHERE name='%s';" % name)


class Client:
    """One browser-like visitor: keeps its own cookies and CSRF token."""

    def __init__(self):
        self.http = requests.Session()

    def get(self, path, **kw):
        return self.http.get(BASE + "/" + path.lstrip("/"), timeout=15, **kw)

    def post(self, path, data=None, csrf=True, **kw):
        data = dict(data or {})
        if csrf:
            data["csrf"] = self.csrf_token()
        return self.http.post(BASE + "/" + path.lstrip("/"), data=data, timeout=15, **kw)

    def csrf_token(self):
        # Any page rendered with the layout for a logged-in user carries the token.
        html = self.get("dashboard").text
        m = re.search(r'name="csrf" value="([0-9a-f]+)"', html)
        assert m, "no CSRF token on the dashboard - not logged in?"
        return m.group(1)

    def login(self, email, password=PASSWORD):
        r = self.post("login", {"email": email, "password": password}, csrf=False)
        assert "Logged in." in r.text, "login failed for %s" % email
        return self


def member(email):
    return Client().login(email)


def flash(html):
    m = re.search(r'<div class="flash">(.*?)</div>', html, re.S)
    return m.group(1).strip() if m else ""


@pytest.fixture(autouse=True)
def fresh_db():
    assert reset_db.main() == 0, "database reset failed"


# --------------------------------------------------------------------------
# Access control and CSRF
# --------------------------------------------------------------------------
def test_guest_is_sent_to_login_from_dashboard():
    r = Client().get("dashboard")
    assert r.url.endswith("/login")
    assert flash(r.text) == "Please log in first."


def test_member_cannot_open_admin_pages():
    ayesha = member(AYESHA)
    for path in ("admin", "admin/skills"):
        r = ayesha.get(path)
        assert "Admins only." in r.text, path
        assert "All users" not in r.text and "Manage skills" not in r.text


def test_post_without_csrf_token_is_rejected():
    ayesha = member(AYESHA)
    before = db_int("SELECT COUNT(*) FROM skillbank.offers;")
    r = ayesha.post("offers/create", {"skill_id": skill_id("Guitar"),
                                      "title": "No token", "level": "Beginner"},
                    csrf=False)
    assert r.status_code == 400
    assert db_int("SELECT COUNT(*) FROM skillbank.offers;") == before


def test_member_cannot_update_someone_elses_offer():
    oid = offer_id("Learn Python basics")          # Ayesha's offer
    rahim = member(RAHIM)
    r = rahim.post("offers/edit?id=%d" % oid, {
        "skill_id": skill_id("Python Programming"), "title": "Hijacked",
        "description": "", "level": "Beginner", "status": "inactive"})
    assert flash(r.text) == "Offer not found or not yours."
    assert db("SELECT CONCAT(title, '|', status) FROM skillbank.offers WHERE id=%d;" % oid) \
        == "Learn Python basics|active"


def test_member_cannot_delete_someone_elses_offer():
    oid = offer_id("Learn Python basics")
    member(RAHIM).post("offers/delete", {"id": oid})
    assert offer_id("Learn Python basics") == oid


def session_cookie(client):
    return client.http.cookies.get("PHPSESSID")


def test_login_issues_a_new_session_id():
    # Session fixation: an id handed out before login (or planted by an attacker)
    # must not become the logged-in session.
    visitor = Client()
    visitor.get("login")
    before = session_cookie(visitor)
    assert before
    visitor.login(AYESHA)
    after = session_cookie(visitor)
    assert after and after != before

    stale = requests.Session()
    stale.cookies.set("PHPSESSID", before)
    r = stale.get(BASE + "/dashboard", timeout=15)
    assert r.url.endswith("/login"), "the pre-login session id still works"


def test_register_issues_a_new_session_id():
    visitor = Client()
    visitor.get("register")
    before = session_cookie(visitor)
    r = visitor.post("register", {"name": "Fix Ation", "email": "fixation@skillbank.test",
                                  "password": "abcd1234"}, csrf=False)
    assert "Welcome to SkillBank!" in r.text
    assert session_cookie(visitor) != before


def test_planted_session_id_is_not_adopted():
    planted = "attackerchosen0123456789abcdef"
    r = requests.get(BASE + "/login", cookies={"PHPSESSID": planted}, timeout=15)
    issued = r.cookies.get("PHPSESSID")
    assert issued and issued != planted


def test_session_cookie_is_httponly_and_samesite():
    r = requests.get(BASE + "/login", timeout=15)
    header = r.headers.get("Set-Cookie", "")
    assert "PHPSESSID=" in header
    assert "httponly" in header.lower()
    assert "samesite=lax" in header.lower()


# --------------------------------------------------------------------------
# Offer validation: bad input gets a message, never a crash or a bad row
# --------------------------------------------------------------------------
def errors_in(html):
    return [m.strip() for m in re.findall(r'<div class="error">(.*?)</div>', html, re.S)]


def offer_count():
    return db_int("SELECT COUNT(*) FROM skillbank.offers;")


def valid_offer(**overrides):
    fields = {"skill_id": skill_id("Calculus"), "title": "Limits made easy",
              "description": "", "level": "Beginner", "status": "active"}
    fields.update(overrides)
    return fields


@pytest.mark.parametrize("overrides, message", [
    ({"level": "Expert"}, "Choose a valid level."),
    ({"skill_id": 99999}, "Choose a skill."),
    ({"title": "x" * 151}, "Title must be at most 150 characters."),
])
def test_create_offer_rejects_invalid_fields(overrides, message):
    ayesha = member(AYESHA)
    before = offer_count()
    r = ayesha.post("offers/create", valid_offer(**overrides))
    assert r.status_code == 200 and "Fatal error" not in r.text
    assert message in errors_in(r.text)
    assert offer_count() == before


def test_create_offer_accepts_a_150_character_title():
    member(AYESHA).post("offers/create", valid_offer(title="x" * 150))
    assert offer_id("x" * 150)


@pytest.mark.parametrize("overrides, message", [
    ({"title": "   "}, "Title is required."),
    ({"level": "Expert"}, "Choose a valid level."),
    ({"status": "deleted"}, "Choose a valid status."),
    ({"skill_id": 0}, "Choose a skill."),
])
def test_edit_offer_rejects_invalid_fields(overrides, message):
    oid = offer_id("Learn Python basics")
    saved = db("SELECT CONCAT_WS('|', skill_id, title, level, status) "
               "FROM skillbank.offers WHERE id=%d;" % oid)
    r = member(AYESHA).post("offers/edit?id=%d" % oid, valid_offer(**overrides))
    assert r.status_code == 200 and "Fatal error" not in r.text
    assert message in errors_in(r.text)
    assert db("SELECT CONCAT_WS('|', skill_id, title, level, status) "
              "FROM skillbank.offers WHERE id=%d;" % oid) == saved


def test_edit_offer_with_missing_fields_does_not_crash():
    oid = offer_id("Learn Python basics")
    ayesha = member(AYESHA)
    r = ayesha.post("offers/edit?id=%d" % oid, {"title": "Only a title"})
    assert "Fatal error" not in r.text and "Warning" not in r.text
    assert "Choose a skill." in errors_in(r.text)
    assert offer_id("Learn Python basics") == oid


def test_edit_offer_still_saves_valid_changes():
    oid = offer_id("Learn Python basics")
    r = member(AYESHA).post("offers/edit?id=%d" % oid,
                            valid_offer(skill_id=skill_id("Python Programming"),
                                        title="Python from zero", level="Intermediate"))
    assert flash(r.text) == "Offer updated."
    assert db("SELECT CONCAT_WS('|', title, level) FROM skillbank.offers WHERE id=%d;"
              % oid) == "Python from zero|Intermediate"


# --------------------------------------------------------------------------
# Registration and login input
# --------------------------------------------------------------------------
def user_count():
    return db_int("SELECT COUNT(*) FROM skillbank.users;")


def register_with(**fields):
    data = {"name": "Nora Test", "email": "nora@skillbank.test", "password": "abcd1234"}
    data.update(fields)
    return Client().post("register", data, csrf=False)


@pytest.mark.parametrize("fields, message", [
    ({"name": "n" * 101}, "Name must be at most 100 characters."),
    ({"email": "e" * 150 + "@x.com"}, "Enter a valid email address."),
    ({"email": "notanemail"}, "Enter a valid email address."),
    ({"email": "two@@skillbank.test"}, "Enter a valid email address."),
    ({"password": "p" * 73}, "Password must be at most 72 characters."),
])
def test_register_rejects_invalid_fields(fields, message):
    before = user_count()
    r = register_with(**fields)
    assert r.status_code == 200 and "Fatal error" not in r.text
    assert message in errors_in(r.text)
    assert user_count() == before


def test_register_accepts_the_limits():
    # 150 characters is the email column size; a valid address that long needs a
    # local part of at most 64 and domain labels of at most 63.
    email = "a" * 64 + "@" + "d" * 63 + "." + "e" * 21
    assert len(email) == 150
    r = register_with(name="n" * 100, email=email, password="p" * 72)
    assert "Welcome to SkillBank!" in r.text


def test_register_with_all_fields_empty_still_gives_exactly_three_errors():
    r = register_with(name="", email="", password="")
    assert errors_in(r.text) == ["Name is required.", "Email is required.",
                                 "Password must be at least 6 characters."]


def test_register_email_is_unique_ignoring_case():
    r = register_with(email="AYESHA@skillbank.test")
    assert "That email is already registered." in errors_in(r.text)


@pytest.mark.parametrize("path, fields", [
    ("register", {"name[]": "x", "email": "arr@skillbank.test", "password": "abcd1234"}),
    ("register", {"name": "Nora", "email[]": "x", "password": "abcd1234"}),
    ("register", {"name": "Nora", "email": "arr@skillbank.test", "password[]": "x"}),
    ("login", {"email[]": "x", "password": "abcd1234"}),
    ("login", {"email": AYESHA, "password[]": "x"}),
])
def test_array_valued_fields_are_treated_as_empty_not_a_crash(path, fields):
    before = user_count()
    r = Client().post(path, fields, csrf=False)
    assert "Fatal error" not in r.text and "TypeError" not in r.text
    assert user_count() == before
    assert errors_in(r.text), "expected a validation message"


# --------------------------------------------------------------------------
# FR-10: the learning wishlist and mutual matches (no Selenium case covers it)
# --------------------------------------------------------------------------
def test_wishlist_add_shows_the_skill_once():
    ayesha = member(AYESHA)
    sid = skill_id("Calculus")
    r = ayesha.post("dashboard", {"add_wish": "1", "skill_id": sid})
    assert flash(r.text) == "Added to your learning wishlist."
    ayesha.post("dashboard", {"add_wish": "1", "skill_id": sid})   # duplicate is ignored
    assert db_int("SELECT COUNT(*) FROM skillbank.wishes w JOIN skillbank.users u "
                  "ON u.id = w.user_id WHERE u.email='%s' AND w.skill_id=%d;"
                  % (AYESHA, sid)) == 1


def test_wishlist_remove_only_touches_own_wishes():
    rahims_wish = db_int("SELECT w.id FROM skillbank.wishes w JOIN skillbank.users u "
                         "ON u.id = w.user_id WHERE u.email='%s';" % RAHIM)
    member(AYESHA).post("dashboard", {"remove_wish": "1", "wish_id": rahims_wish})
    assert db_int("SELECT COUNT(*) FROM skillbank.wishes WHERE id=%d;" % rahims_wish) == 1

    r = member(RAHIM).post("dashboard", {"remove_wish": "1", "wish_id": rahims_wish})
    assert flash(r.text) == "Removed from wishlist."
    assert db_int("SELECT COUNT(*) FROM skillbank.wishes WHERE id=%d;" % rahims_wish) == 0


def test_mutual_match_is_suggested_both_ways():
    # Seed: Ayesha teaches Python and wants Guitar; Rahim the reverse.
    page = member(AYESHA).get("dashboard").text
    assert re.search(r"Swap with <strong>Rahim</strong>.*?teach you <strong>Guitar</strong>"
                     r".*?teach them <strong>Python Programming</strong>", page, re.S)
    page = member(RAHIM).get("dashboard").text
    assert "Swap with <strong>Ayesha</strong>" in page


def test_mutual_match_disappears_when_the_wish_is_removed():
    ayesha = member(AYESHA)
    wish = db_int("SELECT w.id FROM skillbank.wishes w JOIN skillbank.users u "
                  "ON u.id = w.user_id WHERE u.email='%s';" % AYESHA)
    r = ayesha.post("dashboard", {"remove_wish": "1", "wish_id": wish})
    assert "No mutual matches yet." in r.text


# --------------------------------------------------------------------------
# Booking requests
# --------------------------------------------------------------------------
GUITAR = "Acoustic guitar for starters"       # Rahim's offer; Ayesha is the learner


def session_count():
    return db_int("SELECT COUNT(*) FROM skillbank.sessions;")


def request_session(client, title=GUITAR, scheduled_at="", **extra):
    data = {"offer_id": offer_id(title), "scheduled_at": scheduled_at}
    data.update(extra)
    return client.post("sessions/request", data)


def test_request_without_a_time_stores_no_time():
    r = request_session(member(AYESHA))
    assert flash(r.text) == "Request sent! The teacher will accept it."
    assert db("SELECT scheduled_at FROM skillbank.sessions ORDER BY id DESC LIMIT 1;") == "NULL"


@pytest.mark.parametrize("sent", ["2031-08-10T15:00", "2031-08-10T15:00:30"])
def test_request_accepts_the_datetime_local_formats(sent):
    request_session(member(AYESHA), scheduled_at=sent)
    stored = db("SELECT scheduled_at FROM skillbank.sessions ORDER BY id DESC LIMIT 1;")
    assert stored == sent.replace("T", " ") + (":00" if sent.count(":") == 1 else "")


@pytest.mark.parametrize("bad", ["garbage", "2031-02-31T10:00", "2031-13-01T10:00",
                                 "2031-08-10", "2031-08-10 15:00", "10:00"])
def test_request_with_an_invalid_time_is_refused_not_a_crash(bad):
    before = session_count()
    r = request_session(member(AYESHA), scheduled_at=bad)
    assert "Fatal error" not in r.text
    assert flash(r.text) == "Please choose a valid date and time."
    assert session_count() == before


def test_request_for_an_inactive_offer_is_refused():
    db("UPDATE skillbank.offers SET status='inactive' WHERE id=%d;" % offer_id(GUITAR))
    before = session_count()
    r = request_session(member(AYESHA))
    assert flash(r.text) == "That offer is not available right now."
    assert session_count() == before


def test_a_second_open_request_for_the_same_offer_is_refused():
    ayesha = member(AYESHA)
    request_session(ayesha)
    r = request_session(ayesha)
    assert flash(r.text) == "You already have an open request for this offer."
    assert session_count() == 1


def test_an_accepted_request_still_counts_as_open():
    ayesha, rahim, sid = book_and_accept(AYESHA, RAHIM, GUITAR)
    r = request_session(ayesha)
    assert flash(r.text) == "You already have an open request for this offer."
    assert session_count() == 1


def test_a_new_request_is_allowed_after_cancelling_or_completing():
    ayesha, rahim, sid = book_and_accept(AYESHA, RAHIM, GUITAR)
    rahim.post("sessions/action", {"id": sid, "action": "complete"})
    r = request_session(ayesha)
    assert flash(r.text) == "Request sent! The teacher will accept it."
    ayesha.post("sessions/action", {"id": db_int("SELECT MAX(id) FROM skillbank.sessions;"),
                                    "action": "cancel"})
    r = request_session(ayesha)
    assert flash(r.text) == "Request sent! The teacher will accept it."
    assert session_count() == 3


def test_another_learner_can_request_the_same_offer():
    request_session(member(AYESHA))
    request_session(member(ADMIN))
    assert session_count() == 2


def test_array_valued_offer_id_is_just_offer_not_found():
    r = member(AYESHA).post("sessions/request", {"offer_id[]": "1", "scheduled_at": ""})
    assert "Fatal error" not in r.text
    assert flash(r.text) == "Offer not found."


# --------------------------------------------------------------------------
# Credit transfer
# --------------------------------------------------------------------------
def book_and_accept(learner_email, teacher_email, title):
    learner, teacher = member(learner_email), member(teacher_email)
    learner.post("sessions/request", {"offer_id": offer_id(title), "scheduled_at": ""})
    sid = db_int("SELECT MAX(id) FROM skillbank.sessions;")
    teacher.post("sessions/action", {"id": sid, "action": "accept"})
    assert db("SELECT status FROM skillbank.sessions WHERE id=%d;" % sid) == "accepted"
    return learner, teacher, sid


def test_completing_moves_exactly_one_credit_and_writes_the_ledger():
    _, rahim, sid = book_and_accept(AYESHA, RAHIM, "Acoustic guitar for starters")
    r = rahim.post("sessions/action", {"id": sid, "action": "complete"})
    assert flash(r.text) == "Session completed. 1 credit transferred to you."
    assert (credits_of(AYESHA), credits_of(RAHIM)) == (2, 4)
    assert db_int("SELECT COUNT(*) FROM skillbank.transactions WHERE session_id=%d;" % sid) == 1


def test_complete_is_refused_when_the_learner_has_no_credits():
    # The branch the README lists as an untested coverage gap: the learner spent
    # every credit after booking, so completion must not drive them negative.
    _, rahim, sid = book_and_accept(AYESHA, RAHIM, "Acoustic guitar for starters")
    db("UPDATE skillbank.users SET credits = 0 WHERE email='%s';" % AYESHA)

    r = rahim.post("sessions/action", {"id": sid, "action": "complete"})
    assert flash(r.text) == "Cannot complete: the learner has no credits left."
    assert (credits_of(AYESHA), credits_of(RAHIM)) == (0, 3)
    assert db("SELECT status FROM skillbank.sessions WHERE id=%d;" % sid) == "accepted"
    assert db_int("SELECT COUNT(*) FROM skillbank.transactions;") == 0


def test_learner_cannot_complete_their_own_session():
    ayesha, _, sid = book_and_accept(AYESHA, RAHIM, "Acoustic guitar for starters")
    r = ayesha.post("sessions/action", {"id": sid, "action": "complete"})
    assert flash(r.text) == "That action is not allowed."
    assert (credits_of(AYESHA), credits_of(RAHIM)) == (3, 3)
