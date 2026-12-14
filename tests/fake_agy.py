"""A fake `agy` program for tests: behaviour comes from behaviour.json next to it."""
import sys

FAKE_AGY = f"""#!{sys.executable}
import json, os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
spec = json.load(open(os.path.join(here, "behaviour.json")))
if "sequence" in spec and sys.argv[1:] != ["--version"]:
    counter = os.path.join(here, "call-count")
    n = int(open(counter).read()) if os.path.exists(counter) else 0
    open(counter, "w").write(str(n + 1))
    spec = {{**{{k: v for k, v in spec.items() if k != "sequence"}}, **spec["sequence"][min(n, len(spec["sequence"]) - 1)]}}
if sys.argv[1:] == ["--version"]:
    open(os.path.join(here, "version-updater"), "w").write(os.environ.get("AGY_CLI_DISABLE_AUTO_UPDATE", ""))
    print(spec.get("version_out", "1.5.25"))
    sys.exit(spec.get("version_exit", 0))
stdin_text = sys.stdin.read()
record = {{"argv": sys.argv[1:], "cwd": os.getcwd(), "env_keys": sorted(os.environ), "stdin": stdin_text,
          "updater": os.environ.get("AGY_CLI_DISABLE_AUTO_UPDATE")}}
if spec.get("spawn_child"):
    child = subprocess.Popen(["sleep", "30"])
    record["child_pid"] = child.pid
json.dump(record, open(os.path.join(here, "last-call.json"), "w"))
for line in spec.get("hook_lines", []):
    with open(os.path.join(os.getcwd(), ".agents", "hook.log"), "a") as handle:
        handle.write(line)
if spec.get("sleep"):
    time.sleep(spec["sleep"])
sys.stdout.write(spec.get("stdout", ""))
sys.stderr.write(spec.get("stderr", ""))
sys.exit(spec.get("exit", 0))
"""

