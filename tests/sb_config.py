"""Where the test tools find the app and the database.

Every value can be overridden with an environment variable, so the suite runs on
any machine (XAMPP on Windows, Homebrew MySQL on macOS, a CI container) without
editing code. The database variables are the same ones the application reads in
application/app/Core/Database.php.

| Variable       | Default                                          |
|----------------|--------------------------------------------------|
| SB_BASE_URL    | http://localhost:8003                            |
| SB_MYSQL       | mysql/mariadb on PATH, else XAMPP's mysql.exe    |
| SB_DB_HOST     | localhost                                        |
| SB_DB_PORT     | 3306                                             |
| SB_DB_USER     | root                                             |
| SB_DB_PASS     | empty                                            |
"""
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(ROOT, "application", "schema.sql")

BASE = os.environ.get("SB_BASE_URL", "http://localhost:8003").rstrip("/")

XAMPP_MYSQL = r"C:\xampp\mysql\bin\mysql.exe"
MYSQL = (os.environ.get("SB_MYSQL")
         or shutil.which("mysql")
         or shutil.which("mariadb")
         or XAMPP_MYSQL)

DB_HOST = os.environ.get("SB_DB_HOST") or "localhost"
DB_PORT = os.environ.get("SB_DB_PORT") or "3306"
DB_USER = os.environ.get("SB_DB_USER") or "root"
DB_PASS = os.environ.get("SB_DB_PASS") or ""


def mysql(args, **kwargs):
    """Run the mysql command-line client with the configured connection.

    The password goes through MYSQL_PWD rather than -p so it never appears in
    the process list and the client does not print its insecure-password warning.
    """
    env = dict(os.environ)
    if DB_PASS:
        env["MYSQL_PWD"] = DB_PASS
    cmd = [MYSQL, "-h", DB_HOST, "-P", DB_PORT, "-u", DB_USER] + list(args)
    return subprocess.run(cmd, env=env, **kwargs)
