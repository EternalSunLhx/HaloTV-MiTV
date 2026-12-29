"""Verify HOME on a disposable Android TV 9 AVD in GitHub Actions."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import time

if __package__:
    from .verify_apk import ACTIVITY, PACKAGE
else:
    from verify_apk import ACTIVITY, PACKAGE


TV = os.environ.get("SMOKE_PROFILE", "tv") == "tv"
AVD = "mitv-pie-check" if TV else "android-pie-control"
PROFILE = "Android TV 9" if TV else "Android 9 (control)"
PORT = "5580"
HOME = f"{PACKAGE}/{ACTIVITY}"
TV_IMAGE = "system-images;android-28;android-tv;x86"
IMAGE = TV_IMAGE if TV else "system-images;android-28;google_apis;x86_64"
# Android SDK Preview License, June 2014. The project owner's consent is
# limited to this exact text, this TV image and this repository, not forks.
PREVIEW_LICENSE = "340b45ef25a625e98eb9efee13ecbc45fcb39447d0b82f1833b6bceb2120713f"


def approved_prompt(output, env):
    if (env.get("GITHUB_REPOSITORY_ID") != "1514801982"
            or env.get("GITHUB_REPOSITORY_OWNER_ID") != "20007843"
            or env.get("GITHUB_REF") != "refs/heads/main"
            or output.count("Accept? (y/N)") != 1):
        return False
    start = output.find("To get started with the Android SDK Preview")
    if start < 0:
        return False
    text = output[start:].split("Accept? (y/N)", 1)[0].strip().rstrip("-").strip()
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest() == PREVIEW_LICENSE


def adb_binary():
    return Path(os.environ["ANDROID_HOME"]) / "platform-tools/adb"


def adb(*args, check=True):
    result = subprocess.run([adb_binary(), "-s", "emulator-" + PORT, *args],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=70, text=True, check=check)
    return result.stdout.strip()


def shell(*args):
    return adb("shell", *args)


def resolve():
    return shell("cmd", "package", "resolve-activity", "--brief", "-a",
                 "android.intent.action.MAIN", "-c", "android.intent.category.HOME").splitlines()[-1]


def set_home(component):
    if not re.fullmatch(r"[A-Za-z0-9_.]+/[A-Za-z0-9_.]+", component):
        raise ValueError("Unexpected component: " + component)
    result = shell("cmd", "package", "set-home-activity", "--user", "0", component)
    for _ in range(6):
        time.sleep(0.6)
        resolved = resolve()
        if resolved == component:
            break
    print(f"HOME selection: {result}, resolved to {resolved}", flush=True)
    if "Success" not in result:
        raise RuntimeError("Android rejected the HOME selection")
    return resolved


def launch_candidate():
    # A package-scoped intent tests the filter, not the system default.
    shell("am", "start", "-W", "-a", "android.intent.action.MAIN", "-c",
          "android.intent.category.HOME", "-p", PACKAGE)
    await_home(HOME)


def summary(message):
    print(message, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print(f"\n**{PROFILE}** · {message}", file=out)


def foreground():
    state = shell("dumpsys", "activity", "activities")
    return next((line.strip() for line in state.splitlines() if "mResumedActivity:" in line), "")


def await_home(component):
    for _ in range(30):
        activity = foreground()
        if component in activity:
            time.sleep(2)
            if component in foreground():
                return
        time.sleep(1)
    raise RuntimeError(f"Expected {component}, got {foreground()} (resolved HOME: {resolve()})")


def exercise(apk, emulator):
    until = time.monotonic() + 300
    while adb("shell", "getprop", "sys.boot_completed", check=False) != "1":
        if emulator.poll() is not None:
            raise RuntimeError("The emulator exited during startup")
        if time.monotonic() >= until:
            raise RuntimeError("Android 9 boot timed out")
        time.sleep(3)
    name = adb("emu", "avd", "name").splitlines()[0]
    emulator_flag = shell("getprop", "ro.kernel.qemu")
    api = shell("getprop", "ro.build.version.sdk")
    tv = "android.software.leanback" in shell("pm", "list", "features")
    print(f"Emulator: {name}, qemu={emulator_flag}, API={api}, TV={tv}", flush=True)
    if (name, emulator_flag, api, tv) != (AVD, "1", "28", TV):
        raise RuntimeError("Unexpected emulator or Android version")
    shell("input", "keyevent", "KEYCODE_WAKEUP")
    shell("wm", "dismiss-keyguard")
    shell("input", "keyevent", "KEYCODE_HOME")
    time.sleep(5)
    stock = resolve()
    print(f"{PROFILE} original HOME: {stock}", flush=True)
    if stock.startswith(("android/", PACKAGE + "/")) or "/" not in stock:
        raise RuntimeError("Expected a preinstalled launcher")
    if apk is None:
        print(f"{PROFILE} preflight passed", flush=True)
        return
    result = adb("install", "-r", str(apk), check=False)
    if "Success" not in result:
        raise RuntimeError("APK installation failed: " + result[-450:])
    candidates = shell("cmd", "package", "query-activities", "--brief", "-a",
                       "android.intent.action.MAIN", "-c", "android.intent.category.HOME")
    print("Available HOME activities:\n" + candidates, flush=True)
    if HOME not in candidates:
        raise RuntimeError("Installed launcher is missing from HOME candidates")
    launch_candidate()
    selected = set_home(HOME)
    if selected != HOME and (not TV or selected != stock):
        raise RuntimeError(f"{PROFILE}: system HOME remained {selected}")
    shell("am", "start", "-W", "-a", "android.settings.SETTINGS")
    shell("input", "keyevent", "KEYCODE_HOME")
    if selected == stock:
        await_home(stock.split("/")[0] + "/")
        print(f"::warning::TV firmware kept {stock}. Testing the HOME filter separately.")
        launch_candidate()
    else:
        await_home(HOME)
    old_pid = shell("pidof", PACKAGE)
    print(f"Initial HOME launched, PID {old_pid}", flush=True)
    shell("am", "start", "-W", "-a", "android.settings.SETTINGS")
    shell("am", "force-stop", PACKAGE)
    if adb("shell", "pidof", PACKAGE, check=False):
        raise RuntimeError("Launcher did not stop")
    if selected == stock:
        launch_candidate()
    else:
        shell("input", "keyevent", "KEYCODE_HOME")
        await_home(HOME)
    new_pid = shell("pidof", PACKAGE)
    if not new_pid or old_pid == new_pid or resolve() != selected:
        raise RuntimeError("HOME did not start a new launcher process")
    print(f"Restarted process: {HOME}, PID {new_pid}", flush=True)
    if set_home(stock) != stock:
        raise RuntimeError("Could not restore the original launcher")
    shell("input", "keyevent", "KEYCODE_HOME")
    await_home(stock.split("/")[0] + "/")
    if selected == HOME:
        summary(f"Default HOME and Home key after force-stop verified. Restored {stock}.")
    else:
        summary(f"Default HOME remained {stock}. Only package-scoped HOME launch and restart passed.")
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print("needs_control=true", file=out)


def prepare(sdk):
    # Do not accept other licenses, including requirements for SDK tools.
    tools = sdk / "cmdline-tools/latest/bin"
    image = IMAGE
    subprocess.run(["java", "-version"], check=True)
    subprocess.run([tools / "sdkmanager", "--version"], check=True)
    packages = []
    if not (sdk / "emulator/emulator").exists():
        packages.append("emulator")
    if not adb_binary().exists():
        packages.append("platform-tools")
    if packages:
        subprocess.run([tools / "sdkmanager", *packages], stdout=subprocess.DEVNULL,
                       check=True, stdin=subprocess.DEVNULL)
    install = [tools / "sdkmanager", image]
    run = subprocess.run(install, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if image == TV_IMAGE and approved_prompt(run.stdout, os.environ):
        print("Accepting only the approved June 2014 Android SDK Preview License for the TV image")
        run = subprocess.run(install, capture_output=True, text=True, input="y\n")
    if run.returncode or not sdk.joinpath(*image.split(";")).is_dir():
        print(run.stdout[:280], run.stdout[-460:], run.stderr[-350:])
        raise RuntimeError("Android TV 9 system image installation failed")
    avd_home = Path(os.environ["ANDROID_AVD_HOME"])
    profile = avd_home / f"{AVD}.avd"
    manager = tools / "avdmanager"
    profiles = subprocess.check_output([manager, "list", "device", "-c"], text=True).splitlines()
    options = ("tv_720p", "tv_1080p", "tv_4k") if TV else ("pixel_2", "pixel")
    device = next((name for name in options if name in profiles), None)
    command = [manager, "create", "avd", "-n", AVD, "-k", image, "-p", profile]
    if device:
        command.extend(["--device", device])
    subprocess.run(command, text=True, input="no\n", check=True)
    if not (profile / "config.ini").is_file():
        subprocess.run([manager, "list", "avd"], check=False)
        raise RuntimeError("AVD manager did not create the TV profile")
    # Some command-line tools register the descriptor in a different home
    # from the emulator. Point at the exact AVD created above in that case.
    descriptor = avd_home / f"{AVD}.ini"
    if not descriptor.exists():
        descriptor.write_text(f"avd.ini.encoding=UTF-8\npath={profile}\ntarget=android-28\n")
    names = subprocess.check_output([sdk / "emulator/emulator", "-list-avds"], text=True)
    if AVD not in names.splitlines():
        raise RuntimeError("Emulator cannot see the generated AVD")
    subprocess.run([sdk / "emulator/emulator", "-accel-check"], check=True)


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_OS") != "Linux":
        raise SystemExit("CI-only test")
    root = Path(os.environ["RUNNER_TEMP"])
    sdk = Path(os.environ["ANDROID_HOME"])
    config = root / AVD
    (config / "avd").mkdir(parents=True, exist_ok=True)
    os.environ.update(ANDROID_USER_HOME=str(config), ANDROID_EMULATOR_HOME=str(config),
                      ANDROID_AVD_HOME=str(config / "avd"))
    if sys.argv[1:] == ["--prepare"]:
        prepare(sdk)
        apk = None
    else:
        apk = Path(sys.argv[1]).resolve(strict=True)
        if not apk.is_relative_to((root / "rehearsal/dist").resolve()):
            raise SystemExit("Only a disposable CI test build can be installed")
        if not TV:
            prepare(sdk)
    subprocess.run([adb_binary(), "start-server"], check=True)
    with (root / "emulator.log").open("w") as log:
        emulator = subprocess.Popen([sdk / "emulator/emulator", "-avd", AVD, "-port", PORT,
                                     "-no-window", "-no-snapshot", "-no-boot-anim", "-no-audio",
                                     "-gpu", "swiftshader_indirect", "-cores", "2", "-memory", "2048",
                                     "-skin", "1280x720"],
                                    stdout=log, stderr=subprocess.STDOUT)
        try:
            exercise(apk, emulator)
        except Exception:
            for line in (root / "emulator.log").read_text(errors="replace").splitlines()[-15:]:
                print(line[:200])
            raise
        finally:
            emulator.terminate()
            try:
                emulator.wait(timeout=15)
            except subprocess.TimeoutExpired:
                emulator.kill()
                emulator.wait()


if __name__ == "__main__":
    main()
