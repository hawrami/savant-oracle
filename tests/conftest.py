import subprocess

import pytest


def git(root, *a):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    files = {
        "src/app.py": "import db\n\n\ndef load(retries=3):\n    return db.read('orders', retries=retries)\n",
        "src/db.py": "TIMEOUT = 5\n\n\ndef read(table, retries):\n    return f'select customer_id from {table}'\n",
        "sql/orders.sql": "select customer_id,\n       total\nfrom orders\n",
        "tests/test_app.py": "from src.app import load\n\n\ndef test_load():\n    assert load()\n",
        "README.md": "# Orders\n\nLoads orders.\n",
        ".gitignore": "build/\n*.log\n",
        "build/out.py": "ignored = True\n",
        "debug.log": "ignored\n",
    }
    for p, t in files.items():
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text(t)
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "x")
    return root
