"""Constrain automated builds to the written grant recorded by the maintainer."""
import datetime
import os
import re
import sys

if __package__:
    from .upstream import version
else:
    from upstream import version


def decide(env, today):
    tag = env["TAG"]
    version(tag)
    if env.get("GITHUB_REF") != "refs/heads/main" or env.get("NEEDED") != "true":
        return "check"
    event = env.get("GITHUB_EVENT_NAME")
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
    if event == "workflow_dispatch" and env.get("REQUEST_PUBLISH") != "true":
        return "build"
    # The original proposal used an independent name. Distribution under the
    # upstream name needs to be covered explicitly by the maintainer's grant.
    if env.get("ENABLE_PUBLISH") != "true" or env.get("NAME_APPROVED") != "true":
        return "check" if event == "schedule" else "build"
    if not re.fullmatch(r"[A-Fa-f0-9]{64}", env.get("CERT", "")):
        raise ValueError("Missing signing certificate SHA-256")
    return "publish"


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
