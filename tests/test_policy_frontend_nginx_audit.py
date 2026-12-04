import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/policy_frontend_nginx_audit.sh"

MOCK_AZ = r"""
import json
import os
import sys

args = sys.argv[1:]
with open(os.environ["AZ_CALLS"], "a") as log:
    log.write(json.dumps(args) + "\n")
query = args[args.index("--query") + 1] if "--query" in args else ""
if args[:2] == ["account", "show"]:
    pass
elif args[:3] == ["containerapp", "revision", "list"]:
    if args[-1] == "tsv":
        if os.environ.get("FAIL_LIST"):
            sys.exit("revision listing failed")
        assert query == "[?properties.active].name", query
        print(os.environ["REVISIONS"])
elif args[:3] == ["containerapp", "revision", "show"]:
    revision = args[args.index("--revision") + 1]
    print("example.azurecr.io/frontend:" + revision)
elif args[:3] == ["acr", "repository", "show-manifests"]:
    print("sha256:example")
elif args[:2] == ["containerapp", "show"]:
    if query.endswith(".transport"):
        print("auto")
    elif query.endswith(".targetPort"):
        print("80")
    else:
        assert query == "{latestRevisionName:properties.latestRevisionName,traffic:properties.configuration.ingress.traffic}", query
        print(os.environ["TRAFFIC"])
elif args[:2] == ["containerapp", "exec"]:
    sys.stdin.read()
    revision = args[args.index("--revision") + 1]
    if revision == os.environ.get("FAIL_REVISION"):
        sys.exit("runtime inspection failed")
    print("runtime evidence: " + revision)
else:
    sys.exit("unexpected az arguments: " + repr(args))
"""


class PolicyFrontendNginxAuditTests(unittest.TestCase):
    def run_audit(self, revisions, **overrides):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            az = root / "az"
            az.write_text(f"#!{sys.executable}\n" + MOCK_AZ)
            az.chmod(0o755)
            traffic = {
                "latestRevisionName": "new",
                "traffic": [
                    {"revisionName": "old", "weight": 40},
                    {"latestRevision": True, "weight": 60},
                    {"revisionName": "idle", "weight": 0, "label": "preview"},
                ],
            }
            env = dict(
                os.environ,
                PATH=f"{root}:{os.environ['PATH']}",
                AZ_CALLS=str(root / "calls"),
                REVISIONS="\n".join(revisions),
                TRAFFIC=json.dumps(traffic),
                **overrides,
            )
            result = subprocess.run(
                ["bash", str(SCRIPT), "--resource-group", "test", "--app", "test"],
                env=env, input="", text=True, capture_output=True,
            )
            calls = [json.loads(line) for line in (root / "calls").read_text().splitlines()]
            return result, calls, traffic

    def test_audits_each_active_revision_including_zero_weight(self):
        for revisions in (["new"], ["old", "new", "idle"]):
            with self.subTest(revisions=revisions):
                result, calls, traffic = self.run_audit(revisions)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(json.dumps(traffic), result.stdout)
                for revision in revisions:
                    self.assertIn(f"=== Active revision: {revision} ===", result.stdout)
                    self.assertIn(f"example.azurecr.io/frontend:{revision}", result.stdout)
                    commands = [
                        call[call.index("--command") + 1] for call in calls
                        if call[:2] == ["containerapp", "exec"]
                        and call[call.index("--revision") + 1] == revision
                    ]
                    self.assertEqual(len(commands), 2)
                    self.assertIn("nginx -V", commands[0])
                    self.assertIn("nginx -T", commands[1])
                    self.assertTrue(any(
                        f"[?contains(tags, '{revision}')].digest | [0]" in call
                        for call in calls
                    ))

    def test_rejects_empty_active_revision_list(self):
        result, calls, _ = self.run_audit([])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No active revisions found", result.stderr)
        self.assertFalse(any(call[:2] == ["containerapp", "exec"] for call in calls))

    def test_revision_listing_failure_is_not_hidden(self):
        result, _, _ = self.run_audit(["new"], FAIL_LIST="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("revision listing failed", result.stderr)

    def test_runtime_failure_on_later_revision_is_not_hidden(self):
        result, _, _ = self.run_audit(["old", "new"], FAIL_REVISION="new")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("runtime evidence: old", result.stdout)
        self.assertIn("runtime inspection failed", result.stderr)
        self.assertNotIn("=== Expected interpretation ===", result.stdout)


if __name__ == "__main__":
    unittest.main()
