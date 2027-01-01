import hashlib
import importlib.util
from pathlib import Path


def load_fetch():
    path = Path(__file__).resolve().parents[1] / "lj-fetch" / "scripts" / "fetch_oa.py"
    spec = importlib.util.spec_from_file_location("fetch_oa_conflict", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Store:
    def __init__(self):
        self.calls = []

    def update(self, *args, **kwargs):
        self.calls.append((args, kwargs))


def test_conflict_review_preserves_digest_and_disables_retry(tmp_path):
    mod = load_fetch()
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-conflict")
    store = Store()
    detail = mod.mark_conflict_review(store, state_key="10/x", slug="paper", doi="10/x",
                                      title="Paper", pdf_path=pdf,
                                      validation={"status": "needs-review", "reason": "metadata-only-doi"})
    assert "metadata-only-doi" in detail
    args, kwargs = store.calls[0]
    assert args[:2] == ("10/x", "conflict_review")
    assert kwargs["sha256"] == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert kwargs["outcome"]["retry_pending"] is False
