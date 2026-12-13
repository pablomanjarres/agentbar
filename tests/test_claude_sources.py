#!/usr/bin/env python3
"""Claude spend counts every Claude profile on this Mac. Run: python3 tests/test_claude_sources.py

`cswap run` sessions, and every claude-pool worker that runs through them, keep
their own Claude profile under ~/.claude-swap-backup/sessions/<n>-<email>/ with
its own projects/ folder. ccusage reads only ~/.config/claude and ~/.claude
unless CLAUDE_CONFIG_DIR names more, so that spend never reached the menu.
Everything here runs in a temp dir; the last check runs the real ccusage when it
is installed, over fixture transcripts only.
"""
import datetime
import importlib.util
import json
import os
import shutil
import tempfile

PLUGIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentbar.1m.py")


def load(tmp):
    spec = importlib.util.spec_from_file_location("agentbar_sources_" + str(id(tmp)), PLUGIN)
    ab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ab)
    ab.CLAUDE_DEFAULT_DIRS = [os.path.join(tmp, ".config", "claude"), os.path.join(tmp, ".claude")]
    ab.CSWAP_ROOT = os.path.join(tmp, ".claude-swap-backup")
    ab.ENV = {"PATH": ab.ENV["PATH"]}
    return ab


def profile(path, projects=True):
    os.makedirs(path, exist_ok=True)
    if projects:
        os.makedirs(os.path.join(path, "projects"), exist_ok=True)
    return path


def transcript(config_dir, name, msg_id, tokens):
    folder = os.path.join(config_dir, "projects", "-Users-someone-repo")
    os.makedirs(folder, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    line = {
        "parentUuid": None, "isSidechain": False, "userType": "external",
        "type": "assistant", "uuid": "uuid-" + msg_id, "timestamp": now, "sessionId": name,
        "requestId": "req_" + msg_id, "cwd": "/Users/someone/repo", "version": "2.1.0",
        "message": {
            "id": msg_id, "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": "ok"}],
            "usage": {"input_tokens": tokens, "output_tokens": 0,
                      "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
        },
    }
    with open(os.path.join(folder, name + ".jsonl"), "w") as f:
        # compact, as Claude Code writes it: ccusage skips lines spaced otherwise
        f.write(json.dumps(line, separators=(",", ":")) + "\n")


def test_every_profile_with_transcripts_is_a_source():
    with tempfile.TemporaryDirectory() as tmp:
        ab = load(tmp)
        main = profile(os.path.join(tmp, ".claude"))
        profile(os.path.join(tmp, ".config", "claude"), projects=False)  # never used
        sessions = os.path.join(ab.CSWAP_ROOT, "sessions")
        pool_a = profile(os.path.join(sessions, "4-a_example.com"))
        pool_b = profile(os.path.join(sessions, "5-b_example.com"))
        profile(os.path.join(sessions, "6-c_example.com"), projects=False)  # never launched
        shared = profile(os.path.join(sessions, "7-d_example.com"), projects=False)
        # --share-history links the profile's projects/ to ~/.claude's
        os.symlink(os.path.join(main, "projects"), os.path.join(shared, "projects"))
        # a stray file where a profile would be
        open(os.path.join(sessions, "notes.txt"), "w").close()

        dirs = ab.claude_config_dirs()
        assert dirs == [main, pool_a, pool_b], dirs
    print("ok   every Claude profile with transcripts is a source, each once")


def test_default_folders_stay_for_their_price_config():
    """ccusage looks for ccusage.json (the price overrides) only in the folders it
    is handed. A default folder with no transcripts must stay in the list, or
    every model priced only there counts at $0."""
    with tempfile.TemporaryDirectory() as tmp:
        ab = load(tmp)
        main = profile(os.path.join(tmp, ".claude"), projects=False)
        open(os.path.join(main, "ccusage.json"), "w").close()
        pool = profile(os.path.join(ab.CSWAP_ROOT, "sessions", "4-a_example.com"))
        assert ab.claude_config_dirs() == [main, pool], ab.claude_config_dirs()
    print("ok   ~/.claude stays a source without transcripts, so its prices are found")


def test_no_cswap_means_defaults_only():
    with tempfile.TemporaryDirectory() as tmp:
        ab = load(tmp)
        assert ab.claude_config_dirs() == [], "no profiles at all must leave ccusage on its defaults"
        main = profile(os.path.join(tmp, ".claude"))
        assert ab.claude_config_dirs() == [main]
    print("ok   a Mac without claude-swap reads ~/.claude alone")


def test_ccusage_reads_every_profile():
    with tempfile.TemporaryDirectory() as tmp:
        ab = load(tmp)
        main = profile(os.path.join(tmp, ".claude"))
        pool = profile(os.path.join(ab.CSWAP_ROOT, "sessions", "4-a_example.com"))
        seen = {}

        def fake_run(cmd, timeout=30, env=None):
            seen["cmd"], seen["env"] = cmd, env
            return '{"daily": []}'

        ab.run = fake_run
        assert ab.ccusage_claude(["daily"]) == {"daily": []}
        assert seen["cmd"][:3] == ["ccusage", "claude", "daily"], seen["cmd"]
        assert seen["env"]["CLAUDE_CONFIG_DIR"] == f"{main},{pool}", seen["env"]
        assert seen["env"]["PATH"] == ab.ENV["PATH"], "ccusage lost the plugin's PATH"
    print("ok   ccusage is handed every profile through CLAUDE_CONFIG_DIR")


def test_real_ccusage_counts_pool_tokens():
    if not shutil.which("ccusage"):
        print("skip real ccusage: not installed")
        return
    with tempfile.TemporaryDirectory() as tmp:
        ab = load(tmp)
        ab.ENV["HOME"] = tmp  # keep ccusage away from the real ~/.claude
        main = profile(os.path.join(tmp, ".claude"))
        pool = profile(os.path.join(ab.CSWAP_ROOT, "sessions", "4-a_example.com"))
        transcript(main, "main", "msg_main", 1000)
        transcript(pool, "pool", "msg_pool", 2000)

        out = ab.ccusage_claude(["daily"])
        rows = (out or {}).get("daily") or []
        assert sum(r.get("totalTokens") or 0 for r in rows) == 3000, rows
    print("ok   real ccusage counts the pool's tokens with the main profile's")


if __name__ == "__main__":
    test_every_profile_with_transcripts_is_a_source()
    test_default_folders_stay_for_their_price_config()
    test_no_cswap_means_defaults_only()
    test_ccusage_reads_every_profile()
    test_real_ccusage_counts_pool_tokens()
    print("\nall checks passed")
