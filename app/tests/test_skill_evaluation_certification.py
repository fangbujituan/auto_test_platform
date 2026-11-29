"""Synthetic manifest integrity checks; these fixtures do not certify a runtime."""
from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from app.services.skill_evaluation_certification import REQUIRED_SCENARIOS, verify_runtime_certification


def write_certificate(tmp_path):
    now = datetime.now(timezone.utc)
    certificate = {"schemaVersion": 1, "runtimeDigest": "a" * 64,
        "executedBy": "test-operator", "reviewer": "test-reviewer",
        "issuedAt": now.isoformat(), "expiresAt": (now + timedelta(days=7)).isoformat(),
        "capabilities": {"explicit": True}, "evidence": []}
    for scenario, outcome in REQUIRED_SCENARIOS.items():
        content = f"Synthetic unit test for {scenario}; not a real Agent run.\n".encode()
        filename = scenario + ".jsonl"
        (tmp_path / filename).write_bytes(content)
        certificate["evidence"].append({"scenario": scenario, "expectedOutcome": outcome,
            "actualOutcome": outcome, "runtimeKind": "real_agent", "cleanupComplete": True,
            "tracePath": filename, "traceSha256": hashlib.sha256(content).hexdigest()})
    return certificate


@pytest.mark.parametrize("mutation", ["none", "expired", "self_review", "missing", "digest", "tampered", "symlink", "fixture", "capability"])
def test_certificate_enforces_scope_independent_review_and_evidence(tmp_path, mutation):
    certificate = write_certificate(tmp_path)
    if mutation == "expired":
        certificate["expiresAt"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    elif mutation == "self_review":
        certificate["reviewer"] = certificate["executedBy"]
    elif mutation == "missing":
        certificate["evidence"].pop()
    elif mutation == "digest":
        certificate["runtimeDigest"] = "b" * 64
    elif mutation == "tampered":
        (tmp_path / certificate["evidence"][0]["tracePath"]).write_text("changed")
    elif mutation == "symlink":
        original = tmp_path / certificate["evidence"][0]["tracePath"]
        (tmp_path / "alias.jsonl").symlink_to(original)
        certificate["evidence"][0]["tracePath"] = "alias.jsonl"
    elif mutation == "fixture":
        certificate["evidence"][0]["runtimeKind"] = "test_fixture"
    elif mutation == "capability":
        certificate["capabilities"]["tamperResistantTrace"] = True
    path = tmp_path / "certificate.json"
    path.write_text(json.dumps(certificate))
    result = verify_runtime_certification({"certificationFile": str(path)}, "a" * 64)
    assert result["certified"] is (mutation == "none")
    assert bool(result["reasons"]) is (mutation != "none")


def test_no_certificate_is_not_implicitly_trusted():
    assert not verify_runtime_certification({"releaseCertified": True}, "a" * 64)["certified"]
