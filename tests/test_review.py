"""Offline report checks. No scene, credentials, renderer or network required."""
import hashlib
import json
from pathlib import Path
import pytest
from tools import review


def test_event_digest_and_boundary():
    rows = []
    prev = ""
    for n, name in enumerate(("job.start", "job.end"), 1):
        row = dict(seq=n, parent_hash=prev, event=name, announcement="café")
        prev = hashlib.sha256(json.dumps(row, ensure_ascii=False,
                                         separators=(",", ":")).encode()).hexdigest()
        row["event_hash"] = prev
        rows.append(json.dumps(row).encode())
    data = b"\n".join(rows)
    head = dict(length=2, digest=prev)
    assert review.chain(data, head)[1]["event"] == "job.end"
    for wrong in (rows[0], b"\n".join(reversed(rows)), data.replace(b"job.end", b"job.MOD")):
        with pytest.raises(ValueError):
            review.chain(wrong, head)
    with pytest.raises(ValueError):
        review.chain(data, dict(length=2, digest="0"*64))


def test_replay_identity_and_physics():
    proof = dict(data_equal=True, mesh_arrays_equal=True, bytes_equal_usd=True,
                 texture_hashes_equal=True, model_requests=0, simulation="PASS",
                 original_sha256="test_hash", replayed_sha256="test_hash")
    review.validate_replay(proof, "test_hash")
    for k, v in (("data_equal", False), ("mesh_arrays_equal", False),
                 ("texture_hashes_equal", False), ("replayed_sha256", "other"),
                 ("simulation", "SKIPPED"), ("model_requests", 1)):
        with pytest.raises(ValueError):
            review.validate_replay({**proof, k: v}, "test_hash")


def test_template_and_untrusted_label_safety():
    sample = {"photo": "</script><script>throw Error(1)</script>&"}
    raw = review.encode_data(sample)
    assert "<" not in raw and ">" not in raw and "&" not in raw
    assert json.loads(raw) == sample
    source = Path(review.__file__).with_suffix(".html").read_text("utf8")
    assert source.count("<!--DATA-->") == 1
    assert ".innerHTML" not in source and "fetch(" not in source


@pytest.mark.parametrize("prior", [True, False])
def test_reuse_is_not_counted_twice(prior):
    events = [dict(event="job.start"), dict(event="api.start", id=1, images=1, effort="high")]
    if prior:
        events.append(dict(event="api.recovered", id=1))
    events.extend([dict(event="api.end", id=1, label="survey", status="completed",
                        input_tokens=100, output_tokens=10, cached_tokens=20, model="example-model",
                        response_id="mock", result_sha256="sample"),
                   dict(event="candidate.start", revision="r001"),
                   dict(event="candidate.rejected", stage="geometry", categories={"MESH": 1}),
                   dict(event="rework.assigned", category="MESH", module="shelf")])
    for n, row in enumerate(events, 1):
        row.update(seq=n, elapsed_s=n)
    info = review.summarize_events(events)
    assert len(info["calls"]) == 1
    assert info["calls"][0][2] == ("Reused" if prior else "API")
    assert info["stages"][1]["decisions"] == ["geometry"]
    assert info["stages"][1]["changes"] == ["shelf · MESH"]


def test_refuse_incomplete_release(tmp_path):
    root = tmp_path/"job"
    d = root/"delivery"
    d.mkdir(parents=True)
    (root/"result.json").write_text('{"status":"HOLD"}', encoding="utf8")
    with pytest.raises(ValueError, match="completed releases"):
        review.build(d, tmp_path/"out.html")
    assert not (tmp_path/"out.html").exists()
