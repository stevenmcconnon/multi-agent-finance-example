"""The cloud policy schema (Amazon Verified Permissions, JSON) must name the same actions as the local Cedar schema.
A tool added to one and not the other is refused in exactly one environment, which only shows up after a deploy."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_cloud_and_local_schemas_declare_the_same_actions():
    local = (ROOT / "db/policies/schema.cedarschema").read_text()
    declared = {
        name
        for line in re.findall(r"^\s*action ([^;{]+?)(?: in | appliesTo|;)", local, re.M)
        for name in re.findall(r'"([^"]+)"', line)
    }
    cloud = json.loads((ROOT / "infra/terraform/modules/policy/schema.json").read_text())
    (namespace,) = cloud.values()
    assert declared == set(namespace["actions"])
    assert "tool:close_decide" in declared
