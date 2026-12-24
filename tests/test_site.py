"""The page the demo is served as."""
import copy
import re

from ferry import edits as ED
from ferry import evals
from ferry import mapping as M
from ferry import sitebuild as SB
from ferry.service import USERS


def test_the_ready_made_start_points_leave_only_the_owners_to_the_approver():
    m = copy.deepcopy(evals.SAMPLE)
    for c in SB.FIXED:
        ED.apply(m, c)
    assert {o for o, l in M.check_mapping(m).items() for i in l if i["level"] == "block"} == {"owners"}


def test_the_page_is_self_contained_and_every_action_has_a_handler():
    app = "\n".join((SB.WEB / "ui" / f).read_text() for f in SB.UI)
    assert sorted(p.name for p in (SB.WEB / "ui").iterdir()) == sorted(SB.UI)
    page = (SB.WEB / "index.html").read_text()
    used = set(re.findall(r'data-act="(\w+)"', app + page)) | set(re.findall(r'U\.btn\([^\n]*?", "(\w+)"', app))
    known = set(re.findall(r"^\s{4}(\w+): \(", app, re.M)) | set(re.findall(r"(\w+): \(\) => U\.back", app))
    assert used and used <= known, used - known
    assert not re.search(r"\son\w+=|https?://(?!github\.com/sibrahimpa1)", page + re.sub(r"placeholder=\"[^\"]*\"", "", app))


def test_the_page_knows_the_same_permissions_as_the_service():
    p = SB.payload()
    assert p["perms"] == SB.PERMISSIONS and {u["role"] for u in p["svc"]["users"].values()} == {u["role"] for u in USERS.values()}
