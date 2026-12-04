"""Check permissions for this Container App deployment, not unused agent-management operations."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    reference = Path(__file__).resolve().parents[2] / ".agents" / "skills" / "agentic-loop" / "references" / "check_rbac_preflight.py"
    if not reference.is_file():
        print("RBAC pre-flight: ERROR - install the project agentic-loop skill before provisioning.", file=sys.stderr)
        return 1
    spec = importlib.util.spec_from_file_location("agentic_preflight", reference)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # This deployment references an existing model; it does not create projects,
    # deployments, connections, agents, skills or toolboxes. Only control-plane
    # resource creation and runtime role assignments are part of its write set.
    module.REQUIREMENTS = [
        requirement for requirement in module.REQUIREMENTS
        if requirement[0] in {module.SUBSCRIPTION, module.RESOURCE_GROUP}
    ]

    def azure(args):
        executable = shutil.which("az")
        if executable is None:
            raise module.PreflightError("Azure CLI is not installed.")
        result = subprocess.run([executable, *args, "-o", "json"], capture_output=True, text=True)
        if result.returncode:
            raise module.PreflightError("Azure CLI could not inspect effective permissions. Sign in and retry.")
        return json.loads(result.stdout or "null")

    module._az = azure
    subscription = os.environ.get("AZURE_SUBSCRIPTION_ID")
    if not subscription:
        print("RBAC pre-flight: ERROR - set AZURE_SUBSCRIPTION_ID in the audiogram azd environment.", file=sys.stderr)
        return 1
    shared_group = "rg-policy-qa-dev-swc"
    account = f"/subscriptions/{subscription}/resourceGroups/{shared_group}/providers/Microsoft.CognitiveServices/accounts/cog-fq5u2qvfbjlc6"
    return module.main([
        "--subscription", subscription, "--resource-group", shared_group,
        "--ai-account", account, "--ai-project", account + "/projects/policy-qa-dev-swc",
    ])


if __name__ == "__main__":
    sys.exit(main())
