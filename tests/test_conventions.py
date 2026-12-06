"""The Federal Data Stories conventions (topic_mail.checks), as in boards-weekly: every reader-facing word in
text.yaml and used; the methods page and README hard-code nothing that can drift; the workflow sends through the
pinned topic-mail send-mode action, notifies on failure, and is started only by the newsletter-cron Worker."""
from pathlib import Path

import yaml
from topic_mail import checks

from govsite_weekly.text import TEXT, YAML

ROOT = Path(__file__).resolve().parents[1]
CODE = sorted((ROOT / "src").rglob("*.py"))
PIN = "15335284bae4b61bf3212f8d4fb349de39259eed"
SHA = "15335284bae4b61bf3212f8d4fb349de39259eed"
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "weekly.yml").read_text())
CHECK = (ROOT / ".github" / "workflows" / "check.yml").read_text()


def test_no_text_typed_into_code():
    assert not checks.text_in_code_problems({**TEXT, "topic": YAML["topic"], "repo_url": YAML["repo_url"]}, CODE,
                                            min_len=12)


def test_every_text_key_is_used():
    assert not checks.unused_text_keys(TEXT, CODE, depth=1)


def test_methods_hard_codes_nothing():
    rules = [ROOT / "src/govsite_weekly" / f for f in ("week.py", "digest.py", "certs.py", "registry.py", "run.py", "github.py", "casing.py", "sites.py")]
    assert not checks.methods_problems(ROOT / "methods/govsite.md", forbidden=checks.rule_strings(rules))


def test_readme():
    assert not checks.readme_problems(ROOT / "README.md", must_link=[
        "https://data-stories.abigailhaddad.com/govsite/", "https://data-stories.abigailhaddad.com/govsite/#how"],
        allowed_numbers=("2026-11-23",))


def test_send_step_uses_send_mode():
    step = next(s for s in WF["jobs"]["week"]["steps"] if s.get("name") == "Build, then draft or send")
    assert step["uses"] == f"abigailhaddad/topic-mail/.github/actions/send-mode@{SHA}"
    w = step["with"]
    assert w["example"] == "${{ inputs.example }}" and w["mode"] == "${{ inputs.mode }}"
    assert w["send-enabled"] == "${{ vars.SEND_ENABLED }}" and w["preview-to"] == "${{ secrets.PREVIEW_TO }}"
    assert w["scheduled"] == "${{ inputs.scheduled }}"
    assert "${{" not in w["run"]   # inputs reach the command through env
    assert step["env"] == {"WEEK": "${{ inputs.week }}"}


def test_notify_job_on_failure():
    job = WF["jobs"]["notify"]
    assert job["needs"] == "week" and job["if"] == "always()"
    assert job["uses"] == f"abigailhaddad/topic-mail/.github/workflows/notify.yml@{SHA}"
    assert job["permissions"] == {"issues": "write"}
    assert job["with"]["scheduled"] == "${{ inputs.scheduled == true }}"
    assert WF["permissions"] == {"contents": "write", "actions": "read"}


def test_topic_mail_pinned():
    assert f"topic-mail@{PIN}" in (ROOT / "pyproject.toml").read_text()


def test_only_the_worker_schedules_the_email():
    assert set(WF[True]) == {"workflow_dispatch"}
    assert WF[True]["workflow_dispatch"]["inputs"]["scheduled"] == {
        "description": "Act as the scheduled run (used by the newsletter-cron Worker)", "type": "boolean",
        "default": False}
    assert "event_name" not in (ROOT / ".github" / "workflows" / "weekly.yml").read_text()


def test_daily_check_alerts_through_notify_only():
    wf = yaml.safe_load(CHECK)
    assert "github-script" not in CHECK and "gh issue" not in CHECK      # no issue per change, no hand-rolled issue step
    job = wf["jobs"]["notify"]
    assert job["needs"] == "check" and job["if"] == "always()" and job["permissions"] == {"issues": "write"}
    assert job["uses"] == f"abigailhaddad/topic-mail/.github/workflows/notify.yml@{SHA}"
    assert job["with"]["result"] == "${{ needs.check.result }}"
    commit = next(s for s in wf["jobs"]["check"]["steps"] if s.get("name") == "Commit new snapshots")
    assert commit["if"] == "${{ !cancelled() }}"      # a red check still saves what it collected
    assert wf["jobs"]["check"]["timeout-minutes"]
    assert "dotgov_snapshot.py" in CHECK and "ct_snapshot.py" in CHECK
