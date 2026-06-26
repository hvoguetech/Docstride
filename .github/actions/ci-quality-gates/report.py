#!/usr/bin/env python3
"""Parse JUnit XML → JSON and POST it (HMAC-signed) to the platform CI ingest.

Runs inside the reusable ``ci-quality-gates`` GitHub Action (c6g.9). Stdlib only —
no pip install — so it works on any runner. The same JUnit XML this reads is also
fed to Allure by the action's later step (plan §8.2): one parse, two consumers.

Inputs come from environment variables (see action.yml):
  GPM_API_URL         base URL, e.g. https://api-production-...up.railway.app
  GPM_REPOSITORY      "owner/repo" slug
  GPM_CI_SECRET       per-repo HMAC secret (cis_...)
  GPM_SCOPE           "issue" | "release"
  GPM_ISSUE_NUMBER    required when scope=issue
  GPM_RELEASE_NAME    required when scope=release
  GPM_STAGES          JSON list: [{"name":"UNIT_TEST","status":"passed"}, ...]
  GPM_JUNIT_GLOB      glob for JUnit XML files (default "**/junit*.xml")
  GPM_COMMIT_SHA, GPM_BRANCH, GPM_PR_NUMBER
  GPM_GITHUB_RUN_ID, GPM_GITHUB_RUN_URL, GPM_WORKFLOW, GPM_JOB
  GPM_COVERAGE_PCT    optional float
  GPM_EXTERNAL_REF    optional idempotency hook
"""

import glob
import hashlib
import hmac
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

_PARAM_RE = re.compile(r"^(?P<base>.*?)(?P<params>\[.*\])$")
_STACK_MAX = 10_000


def _env(name: str, default=None, required=False):
    val = os.environ.get(name, default)
    if required and not val:
        sys.exit(f"::error::missing required input {name}")
    return val


def _split_params(name: str):
    """pytest encodes params in the name as ``test_foo[a-b]`` → (test_foo, "a-b")."""
    m = _PARAM_RE.match(name or "")
    if m:
        return m.group("base"), m.group("params")[1:-1]
    return name, None


def _file_path(testcase, classname: str) -> str:
    """Prefer the JUnit ``file`` attr; else derive a path-ish value from classname."""
    f = testcase.get("file")
    if f:
        return f
    return (classname or "unknown").replace(".", "/")


def parse_junit(paths) -> list[dict]:
    tests: list[dict] = []
    for path in paths:
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as e:
            print(f"::warning::skipping unparseable {path}: {e}")
            continue
        # Root may be <testsuites> or a single <testsuite>.
        suites = root.iter("testsuite")
        for suite in suites:
            for tc in suite.iter("testcase"):
                classname = tc.get("classname") or tc.get("class") or ""
                raw_name = tc.get("name") or ""
                test_name, params = _split_params(raw_name)
                status = "passed"
                failure_type = failure_message = stack_trace = None
                fail = tc.find("failure")
                err = tc.find("error")
                skip = tc.find("skipped")
                node = None
                if fail is not None:
                    status, node = "failed", fail
                elif err is not None:
                    status, node = "error", err
                elif skip is not None:
                    status, node = "skipped", skip
                if node is not None:
                    failure_type = node.get("type")
                    failure_message = node.get("message")
                    stack_trace = (node.text or "")[:_STACK_MAX] or None
                time_attr = tc.get("time")
                duration_ms = int(float(time_attr) * 1000) if time_attr else None
                tests.append({
                    "file_path": _file_path(tc, classname),
                    "class_name": classname or None,
                    "test_name": test_name,
                    "params": params,
                    "status": status,
                    "duration_ms": duration_ms,
                    "retries": int(tc.get("retries", 0) or 0),
                    "failure_type": failure_type,
                    "failure_message": failure_message,
                    "stack_trace": stack_trace,
                })
    return tests


def build_payload(tests) -> dict:
    scope = _env("GPM_SCOPE", "issue")
    stages_raw = _env("GPM_STAGES", required=True)
    try:
        stages = json.loads(stages_raw)
    except json.JSONDecodeError:
        sys.exit("::error::GPM_STAGES must be valid JSON")

    payload = {
        "scope": scope,
        "repository": _env("GPM_REPOSITORY", required=True),
        "commit_sha": _env("GPM_COMMIT_SHA"),
        "branch": _env("GPM_BRANCH"),
        "workflow": _env("GPM_WORKFLOW"),
        "job": _env("GPM_JOB"),
        "github_run_id": _env("GPM_GITHUB_RUN_ID"),
        "github_run_url": _env("GPM_GITHUB_RUN_URL"),
        "external_ref": _env("GPM_EXTERNAL_REF"),
        "stages": stages,
        "tests": tests,
    }
    if scope == "issue":
        num = _env("GPM_ISSUE_NUMBER", required=True)
        payload["issue_number"] = int(num)
    else:
        payload["release_name"] = _env("GPM_RELEASE_NAME", required=True)

    pr = _env("GPM_PR_NUMBER")
    if pr:
        payload["pr_number"] = int(pr)
    cov = _env("GPM_COVERAGE_PCT")
    if cov:
        payload["coverage"] = {"lines_pct": float(cov)}
    return payload


def post(payload: dict) -> None:
    api_url = _env("GPM_API_URL", required=True).rstrip("/")
    secret = _env("GPM_CI_SECRET", required=True)
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    req = urllib.request.Request(
        f"{api_url}/api/v1/ci/runs",
        data=raw,
        headers={"Content-Type": "application/json", "X-CI-Signature": sig},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            body = resp.read().decode()
            print(f"ci ingest ok ({resp.status}): {body}")
    except urllib.error.HTTPError as e:
        sys.exit(f"::error::ci ingest failed ({e.code}): {e.read().decode()}")
    except urllib.error.URLError as e:
        sys.exit(f"::error::ci ingest unreachable: {e}")


def main() -> None:
    junit_glob = _env("GPM_JUNIT_GLOB", "**/junit*.xml")
    paths = sorted(glob.glob(junit_glob, recursive=True))
    print(f"found {len(paths)} JUnit file(s) for glob {junit_glob!r}")
    tests = parse_junit(paths)
    print(f"parsed {len(tests)} test case(s)")
    payload = build_payload(tests)
    post(payload)


if __name__ == "__main__":
    main()
