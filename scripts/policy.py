"""Keep disposable checks separate from authorized publication."""
import datetime
import os
import re
import sys

if __package__:
    from .upstream import version
else:
    from upstream import version


def public_or_test(env, today):
    tag = env["TAG"]
    version(tag)
    if env.get("GITHUB_REF") != "refs/heads/main":
        return "check"
    event = env.get("GITHUB_EVENT_NAME")
    if event == "workflow_dispatch" and env.get("REQUEST_PUBLISH") != "true":
        return "build"
    if env.get("NEEDED") != "true":
        return "check"
    if event not in {"schedule", "workflow_dispatch"}:
        return "check"
    scope = env.get("APPROVED_TAGS", "").split()
    link = env.get("AUTHORIZATION_URL", "")
    if not link or not scope:
        return "check"
    if not re.fullmatch(r"https://github\.com/Null9797/halo-tv/issues/242#issuecomment-[0-9]+", link):
        raise ValueError("Supply the URL of the specific authorization comment in issue 242")
    if scope != ["*"]:
        for item in scope:
            version(item)
        if tag not in scope:
            return "check"
    end = env.get("APPROVED_UNTIL", "")
    if not end:
        return "check"
    if end != "unlimited" and datetime.date.fromisoformat(end) < today:
        raise ValueError("Written authorization has expired")
    if any(env.get(key) != "true" for key in ("ENABLE_PUBLISH", "NAME_APPROVED", "ICON_APPROVED")):
        return "check"
    if not re.fullmatch(r"[A-Fa-f0-9]{64}", env.get("CERT", "")):
        raise ValueError("Missing signing certificate SHA-256")
    return "publish"


def decide(env, today):
    # A personal draft never doubles as the public release. The two paths
    # have different tags, approval conditions and idempotence checks.
    event = env.get("GITHUB_EVENT_NAME")
    requested = event == "workflow_dispatch" and env.get("REQUEST_PERSONAL") == "true"
    if requested and env.get("REQUEST_PUBLISH") == "true":
        raise ValueError("Choose a personal draft or a public release, not both")
    mode = public_or_test(env, today)
    if mode == "publish" or not (event == "schedule" or requested):
        return mode
    if (env.get("GITHUB_REPOSITORY_ID") == "1514801982"
            and env.get("GITHUB_REPOSITORY") == "EternalSunLhx/HaloTV-MiTV"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("PERSONAL_ENABLED") == "true"
            and re.fullmatch(r"[a-f0-9]{64}", env.get("CERT", ""))):
        return "personal"
    return "check"


if __name__ == "__main__":
    try:
        mode = decide(os.environ, datetime.datetime.now(datetime.timezone.utc).date())
    except ValueError as exc:
        sys.exit(str(exc))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        print(f"mode={mode}", file=out)
    print(f"Mode: {mode}")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print(f"**{os.environ['TAG']}** · {mode}", file=out)
        if mode == "check":
            print("\nMetadata and offline tests only. No APK build or distribution.", file=out)
