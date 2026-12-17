#!/usr/bin/env python3
"""Google Chrome tabs & history workflow plugin for OmniBar."""

import base64
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unicodedata
from urllib.parse import quote

CHROME_DIR = os.path.expanduser("~/Library/Application Support/Google/Chrome")
CHROME_APP = "/Applications/Google Chrome.app"
CHROME_BIN = os.path.join(CHROME_APP, "Contents", "MacOS", "Google Chrome")
CHROME_EPOCH_OFFSET = 11644473600.0


def clean_title(raw: str) -> str:
    if not raw:
        return ""
    stripped = "".join(ch for ch in raw if unicodedata.category(ch) != "Cf")
    return " ".join(stripped.split()).strip()


def fuzzy_score(query: str, target: str):
    q = (query or "").strip().lower()
    t = (target or "").strip().lower()
    if not q:
        return 0
    if not t:
        return None
    if t == q:
        return 1000
    if t.startswith(q):
        return 850 - min(len(t) - len(q), 50)

    words = [w for w in re.split(r"[^a-z0-9\u4e00-\u9fff]+", t) if w]
    if any(w.startswith(q) for w in words):
        return 720 - min(len(t), 50)

    acronym = "".join(w[0] for w in words if w)
    if acronym.startswith(q):
        return 680 - min(len(t), 50)

    idx = t.find(q)
    if idx != -1:
        return 600 - min(idx * 4, 150)

    qi = 0
    q_len = len(q)
    consecutive = 0
    max_consecutive = 0
    last_offset = -2
    for offset, ch in enumerate(t):
        if ch == q[qi]:
            consecutive = consecutive + 1 if offset == last_offset + 1 else 1
            if consecutive > max_consecutive:
                max_consecutive = consecutive
            last_offset = offset
            qi += 1
            if qi == q_len:
                return 300 + max_consecutive * 20 - min(len(t), 80)
    return None


def is_chrome_running() -> bool:
    proc = subprocess.run(
        ["pgrep", "-x", "Google Chrome"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return proc.returncode == 0


def run_osascript(script: str):
    return subprocess.run(
        ["/usr/bin/osascript", "-e", script],
        capture_output=True,
        text=True,
    )


def format_relative(unix_ts: float, now_ts: float) -> str:
    diff = max(0, int(now_ts - unix_ts))
    if diff < 15:
        return "just now"
    if diff < 60:
        return f"{diff}s ago"
    if diff < 3600:
        return f"{diff // 60}m ago"
    if diff < 86400:
        return f"{diff // 3600}h ago"
    return f"{diff // 86400}d ago"


def cmd_tabs(query: str):
    if not is_chrome_running():
        print(json.dumps({
            "items": [{
                "title": "Google Chrome is not running",
                "subtitle": "Open Google Chrome to search active tabs",
                "arg": "",
                "action": "copy",
                "icon": "globe"
            }]
        }))
        return

    script = '''
tell application "Google Chrome"
    set out to ""
    repeat with w in windows
        set wid to (id of w) as text
        set tIdx to 0
        repeat with t in tabs of w
            set tIdx to tIdx + 1
            set out to out & wid & "\t" & tIdx & "\t" & (title of t) & "\t" & (URL of t) & linefeed
        end repeat
    end repeat
    return out
end tell
'''
    res = run_osascript(script)
    if res.returncode != 0:
        err = (res.stderr or "").strip() or f"osascript exited {res.returncode}"
        if "-1743" in err or "not authorized" in err.lower():
            msg = "Enable Automation for OmniBar -> Google Chrome in System Settings -> Privacy & Security -> Automation"
        else:
            msg = err
        print(json.dumps({
            "items": [{
                "title": "Cannot list Google Chrome tabs",
                "subtitle": msg,
                "arg": msg,
                "action": "copy",
                "icon": "exclamationmark.triangle.fill"
            }]
        }))
        return

    tabs = []
    for line in res.stdout.splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue
        wid = parts[0].strip()
        try:
            tab_idx = int(parts[1].strip())
        except ValueError:
            continue
        title = clean_title(parts[2])
        url = parts[3].strip()
        if not title and not url:
            continue
        tabs.append({"wid": wid, "tab_idx": tab_idx, "title": title, "url": url})

    trimmed = (query or "").strip()
    if trimmed:
        tokens = trimmed.split()
        scored = []
        for tab in tabs:
            token_sum = 0
            ok = True
            for tok in tokens:
                ts = fuzzy_score(tok, tab["title"])
                if ts is not None:
                    token_sum += ts + 200
                elif tok.lower() in tab["url"].lower():
                    token_sum += 250
                else:
                    ok = False
                    break
            if not ok:
                continue
            full_bonus = fuzzy_score(trimmed, tab["title"])
            score = token_sum + ((full_bonus + 300) if full_bonus is not None else 0)
            scored.append((score, tab))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["title"].lower()))
        matched = [pair[1] for pair in scored[:20]]
    else:
        matched = tabs[:20]

    if not matched:
        print(json.dumps({
            "items": [{
                "title": f'No open tabs matching "{trimmed}"' if trimmed else "No open Google Chrome tabs",
                "subtitle": f"Searched {len(tabs)} open tab(s)",
                "arg": trimmed,
                "action": "copy",
                "icon": "rectangle.stack"
            }]
        }))
        return

    items = []
    for tab in matched:
        items.append({
            "title": tab["title"] or tab["url"],
            "subtitle": tab["url"],
            "arg": tab["url"],
            "action": "run",
            "dismissImmediately": True,
            "runCommand": f'python3 ./chrome.py activate {tab["wid"]} {tab["tab_idx"]}',
            "icon": "rectangle.stack",
            "mods": {
                "cmd": {
                    "arg": tab["url"],
                    "subtitle": "Copy URL",
                    "action": "copy"
                }
            }
        })
    print(json.dumps({"items": items}, ensure_ascii=False))


def cmd_activate(wid: str, tab_idx_str: str):
    try:
        tab_idx = int(tab_idx_str)
    except ValueError:
        return

    # Step 1: Select tab inside the matching Chrome window and read its bounds & title.
    chrome_script = f'''
tell application "Google Chrome"
    repeat with w in windows
        if ((id of w) as text) is "{wid}" then
            if minimized of w is true then
                set minimized of w to false
            end if
            set active tab index of w to {tab_idx}
            set index of w to 1
            set b to bounds of w
            set tName to ""
            try
                set tName to title of active tab of w
            end try
            return "OK\t" & (item 1 of b) & "," & (item 2 of b) & "," & (item 3 of b) & "," & (item 4 of b) & "\t" & tName
        end if
    end repeat
    return "NOT_FOUND"
end tell
'''
    res = run_osascript(chrome_script)
    out = (res.stdout or "").strip()
    parts = out.split("\t", 2)
    expected_bounds = None
    expected_title = ""
    if len(parts) >= 2 and parts[0] == "OK":
        try:
            nums = [int(float(x.strip())) for x in parts[1].split(",")]
            if len(nums) == 4:
                expected_bounds = (nums[0], nums[1], nums[2] - nums[0], nums[3] - nums[1])
        except ValueError:
            pass
        if len(parts) >= 3:
            expected_title = clean_title(parts[2]).lower()

    # Tiny pause so Chrome updates AXTitle / window frame after switching active tab.
    time.sleep(0.03)

    # Step 2: Inspect System Events windows and pick exact index to raise + focus.
    list_script = '''
tell application "System Events"
    tell process "Google Chrome"
        set out to ""
        set idx to 0
        repeat with w in windows
            set idx to idx + 1
            try
                set p to position of w
                set s to size of w
                set nm to ""
                try
                    set nm to name of w
                end try
                set out to out & idx & "\t" & (item 1 of p) & "\t" & (item 2 of p) & "\t" & (item 1 of s) & "\t" & (item 2 of s) & "\t" & nm & linefeed
            end try
        end repeat
        return out
    end tell
end tell
'''
    sys_res = run_osascript(list_script)
    best_sys_idx = 1
    best_score = -1

    for line in (sys_res.stdout or "").splitlines():
        cols = line.split("\t", 5)
        if len(cols) < 6:
            continue
        try:
            idx = int(cols[0])
            x, y, w, h = int(float(cols[1])), int(float(cols[2])), int(float(cols[3])), int(float(cols[4]))
        except ValueError:
            continue
        win_title = clean_title(cols[5]).lower()

        bounds_match = False
        if expected_bounds:
            ex, ey, ew, eh = expected_bounds
            bounds_match = (
                abs(x - ex) <= 6
                and abs(y - ey) <= 6
                and abs(w - ew) <= 6
                and abs(h - eh) <= 6
            )

        title_match = bool(expected_title) and (
            win_title == expected_title
            or win_title.startswith(expected_title)
            or expected_title in win_title
        )

        score = (300 if (bounds_match and title_match) else (200 if bounds_match else (100 if title_match else 0)))
        if score > best_score:
            best_score = score
            best_sys_idx = idx

    # Step 3: Bring Chrome frontmost FIRST, then set AXMain + AXRaise LAST on the exact window.
    focus_script = f'''
tell application "System Events"
    tell process "Google Chrome"
        set frontmost to true
        if (count of windows) >= {best_sys_idx} then
            set targetWin to window {best_sys_idx}
            try
                if (value of attribute "AXMinimized" of targetWin) is true then
                    set value of attribute "AXMinimized" of targetWin to false
                end if
            end try
            try
                set value of attribute "AXMain" of targetWin to true
            end try
            try
                perform action "AXRaise" of targetWin
            end try
        end if
    end tell
end tell
'''
    run_osascript(focus_script)


def discover_profiles():
    profiles = []
    local_state = os.path.join(CHROME_DIR, "Local State")
    if os.path.exists(local_state):
        try:
            with open(local_state, "r", encoding="utf-8") as f:
                data = json.load(f)
            info_cache = data.get("profile", {}).get("info_cache", {})
            for dir_name, meta in info_cache.items():
                if not isinstance(meta, dict):
                    continue
                name = (meta.get("name") or dir_name).strip() or dir_name
                hist_path = os.path.join(CHROME_DIR, dir_name, "History")
                if os.path.exists(hist_path):
                    profiles.append((dir_name, name, hist_path))
        except Exception:
            profiles = []

    if not profiles and os.path.isdir(CHROME_DIR):
        for entry in sorted(os.listdir(CHROME_DIR)):
            hist_path = os.path.join(CHROME_DIR, entry, "History")
            if os.path.isfile(hist_path):
                profiles.append((entry, entry, hist_path))
    return profiles


def query_history_db(hist_path: str, profile_dir: str, profile_name: str, limit: int = 2500):
    rows = []
    sql = (
        "SELECT url, title, visit_count, last_visit_time "
        "FROM urls WHERE last_visit_time > 0 "
        "ORDER BY last_visit_time DESC LIMIT ?"
    )
    try:
        uri = f"file:{quote(hist_path)}?immutable=1"
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        try:
            rows = conn.execute(sql, (limit,)).fetchall()
        finally:
            conn.close()
    except Exception:
        tmp_dir = tempfile.mkdtemp(prefix="omnibar-chrome-hist-")
        try:
            tmp_hist = os.path.join(tmp_dir, "History")
            shutil.copy2(hist_path, tmp_hist)
            wal_path = hist_path + "-wal"
            if os.path.exists(wal_path):
                shutil.copy2(wal_path, tmp_hist + "-wal")
            conn = sqlite3.connect(tmp_hist, timeout=2.0)
            try:
                rows = conn.execute(sql, (limit,)).fetchall()
            finally:
                conn.close()
        except Exception:
            rows = []
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    entries = []
    for url, raw_title, visit_count, raw_time in rows:
        if not url:
            continue
        unix_ts = (float(raw_time) / 1_000_000.0) - CHROME_EPOCH_OFFSET
        title = clean_title(raw_title or "")
        entries.append({
            "url": url,
            "title": title,
            "visit_count": int(visit_count or 0),
            "unix_ts": unix_ts,
            "profile_dir": profile_dir,
            "profile_name": profile_name,
        })
    return entries


def cmd_history(query: str):
    all_rows = []
    for profile_dir, profile_name, hist_path in discover_profiles():
        all_rows.extend(query_history_db(hist_path, profile_dir, profile_name))

    all_rows.sort(key=lambda r: (r["unix_ts"], r["visit_count"]), reverse=True)

    seen_urls = set()
    deduped = []
    for row in all_rows:
        if row["url"] not in seen_urls:
            seen_urls.add(row["url"])
            deduped.append(row)

    trimmed = (query or "").strip()
    if trimmed:
        tokens = trimmed.split()
        matches = []
        for entry in deduped:
            ok = all(
                (entry["title"] and fuzzy_score(tok, entry["title"]) is not None)
                or (tok.lower() in entry["url"].lower())
                for tok in tokens
            )
            if ok:
                matches.append(entry)
                if len(matches) >= 20:
                    break
    else:
        matches = deduped[:20]

    if not matches:
        print(json.dumps({
            "items": [{
                "title": f'No Chrome history matching "{trimmed}"' if trimmed else "No Chrome history found",
                "subtitle": f"Searched {len(deduped)} history entries across Chrome profiles",
                "arg": trimmed,
                "action": "copy",
                "icon": "clock.arrow.circlepath"
            }]
        }))
        return

    now_ts = time.time()
    items = []
    for entry in matches:
        rel = format_relative(entry["unix_ts"], now_ts)
        p_b64 = base64.urlsafe_b64encode(entry["profile_dir"].encode("utf-8")).decode("ascii")
        u_b64 = base64.urlsafe_b64encode(entry["url"].encode("utf-8")).decode("ascii")
        items.append({
            "title": entry["title"] or entry["url"],
            "subtitle": f'{rel} • [{entry["profile_name"]}] {entry["url"]}',
            "arg": entry["url"],
            "action": "run",
            "dismissImmediately": True,
            "runCommand": f"python3 ./chrome.py open {p_b64} {u_b64}",
            "icon": "clock.arrow.circlepath",
            "mods": {
                "cmd": {
                    "arg": entry["url"],
                    "subtitle": "Copy URL",
                    "action": "copy"
                }
            }
        })
    print(json.dumps({"items": items}, ensure_ascii=False))


def cmd_open(profile_b64: str, url_b64: str):
    profile_dir = base64.urlsafe_b64decode(profile_b64.encode("ascii")).decode("utf-8")
    url = base64.urlsafe_b64decode(url_b64.encode("ascii")).decode("utf-8")

    if os.path.exists(CHROME_BIN):
        args = []
        if profile_dir:
            args.append(f"--profile-directory={profile_dir}")
        args.append(url)
        if is_chrome_running():
            subprocess.Popen(
                [CHROME_BIN] + args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            run_osascript('tell application "Google Chrome" to activate')
        else:
            subprocess.Popen(
                ["open", "-a", CHROME_APP, "--args"] + args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    else:
        subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "tabs"
    query = os.environ.get("OMNIBAR_QUERY", "")

    if action == "tabs":
        cmd_tabs(query)
    elif action == "history":
        cmd_history(query)
    elif action == "activate" and len(sys.argv) >= 4:
        cmd_activate(sys.argv[2], sys.argv[3])
    elif action == "open" and len(sys.argv) >= 4:
        cmd_open(sys.argv[2], sys.argv[3])
    else:
        print(json.dumps({"items": []}))


if __name__ == "__main__":
    main()
