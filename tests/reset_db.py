"""Reset the SkillBank database to a known state before a test run.

Drops + recreates the schema, then calls seed.php through the running app so the
demo accounts (admin / Ayesha / Rahim, password123) and demo offers exist again.
Run this first so every execution of selenium_suite.py starts from the same data.

Paths and credentials come from sb_config.py (override with SB_* environment
variables).
"""
import sys
import urllib.request

from sb_config import BASE, MYSQL, SCHEMA, mysql

SEED_URL = BASE + "/seed.php"


def main():
    try:
        with open(SCHEMA, "rb") as fh:
            proc = mysql([], stdin=fh, capture_output=True)
    except FileNotFoundError:
        print("mysql client not found at %s - set SB_MYSQL to its full path" % MYSQL)
        return 1
    if proc.returncode != 0:
        print("schema load failed:", proc.stderr.decode("utf-8", "replace"))
        return 1
    print("schema reloaded")

    body = urllib.request.urlopen(SEED_URL, timeout=20).read().decode("utf-8", "replace")
    print("seed:", body.strip()[:80])

    rows = mysql(["-N", "-B", "-e", "SELECT COUNT(*) FROM skillbank.users;"],
                 capture_output=True, text=True).stdout.strip()
    print("users in database:", rows)
    return 0 if rows and int(rows) > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
