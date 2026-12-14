"""Fake credentials below are assembled at run time so secret scanners do not flag this file."""
import random
import string

import pytest

from savant_oracle.redact import is_secret_file, redact

rnd = random.Random(7)
AN = string.ascii_letters + string.digits


def tok(n, alphabet=AN):
    return "".join(rnd.choice(alphabet) for _ in range(n))


B64 = AN + "+/"
SECRETS = {
    "aws-access-key": "AKIA" + tok(16, string.ascii_uppercase + string.digits),
    "github-token": "gh" + "p_" + tok(36),
    "slack-token": "xo" + "xb-" + tok(12, string.digits) + "-" + tok(24),
    "google-api-key": "AI" + "za" + tok(35),
    "api-key": "sk" + "-ant-api03-" + tok(40),
    "gitlab-token": "gl" + "pat-" + tok(20),
    "huggingface-token": "h" + "f_" + tok(34),
    "jwt": "ey" + "J" + tok(20) + ".ey" + "J" + tok(40) + "." + tok(43),
}


@pytest.mark.parametrize("kind", SECRETS)
def test_known_token_formats_are_masked_anywhere(kind):
    s = SECRETS[kind]
    for line in (f'x = "{s}"', f"curl -H 'X-Key: {s}' https://example.com", f"# {s}", f"export A={s}"):
        out, found = redact(line)
        assert s not in out
        assert found and found[0].line == 1


def test_private_key_block_is_masked_and_keeps_line_count():
    body = "\n".join(tok(64, B64) for _ in range(12))
    key = f"-----BEGIN RSA PRIVATE KEY-----\n{body}\n-----END RSA PRIVATE KEY-----"
    text = f"a = 1\nKEY = '''{key}'''\nb = 2\n"
    out, found = redact(text)
    assert out.count("\n") == text.count("\n")
    assert out.split("\n")[0] == "a = 1" and out.split("\n")[15] == "b = 2"
    assert not any(ln in out for ln in body.split("\n"))
    assert [(r.kind, r.line) for r in found] == [("private-key", 2)]


def test_private_key_on_one_line_and_unterminated():
    body = r"\n".join(tok(64, B64) for _ in range(5))
    out, _ = redact(f'{{"private_key": "-----BEGIN PRIVATE KEY-----\\n{body}\\n-----END PRIVATE KEY-----\\n"}}')
    assert tok and not any(p in out for p in body.split(r"\n"))
    cut = tok(64, B64)
    out, _ = redact(f"-----BEGIN PRIVATE KEY-----\n{cut}\n\ndef f():\n    return 1\n")
    assert cut not in out and "def f():\n    return 1" in out


def test_code_that_mentions_a_key_header_is_left_alone():
    code = 'if line == "-----BEGIN PRIVATE KEY-----":\n    body = read(line)\n    total = compute_everything(body)\n'
    assert redact(code)[0] == code


def test_assignments():
    pw = "k8" + tok(14) + "Z1"
    for line in (f'password = "{pw}"', f"DB_PASSWORD={pw}", f"  secret_key: {pw}", f'"clientSecret": "{pw}"', f"api-key => '{pw}'"):
        out, found = redact(line)
        assert pw not in out, line
    out, _ = redact(f"postgres://admin:{pw}@db.internal:5432/app")
    assert pw not in out and "admin" in out and "db.internal" in out


@pytest.mark.parametrize("line", [
    "token = self.access_token", "password = os.environ['DB_PASSWORD']", 'password: "{{ env_var(\'PW\') }}"', "secret = get_secret(name)",
    "api_key: ${API_KEY}", 'token_uri = "https://oauth2.googleapis.com/token"', 'private_key_path = "/home/ci/keys/rsa_key.p8"',
    'sha256 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"', "class TokenRefreshCredentialsProvider2(Base):",
    'password = "correct-horse-battery"', "def get_incremental_strategy_macro(self, context, strategy): pass",
])
def test_ordinary_code_is_not_masked(line):
    assert redact(line) == (line, [])


def test_line_numbers_never_shift():
    lines = [rnd.choice([f"x{i} = {i}", f'password = "{tok(20)}"', SECRETS["github-token"], "", "\tfoo()\r"]) for i in range(400)]
    text = "\n".join(lines)
    out, found = redact(text)
    new = out.split("\n")
    assert len(new) == len(lines)
    hit = {r.line for r in found}
    assert hit and all(a == b for i, (a, b) in enumerate(zip(lines, new), 1) if i not in hit)
    assert all(a.endswith("\r") == b.endswith("\r") for a, b in zip(lines, new))


def test_secret_files():
    for n in (".env", ".env.local", "server.pem", "id_rsa", ".npmrc", "prod.tfvars", "credentials.json", ".ENV"):
        assert is_secret_file(n), n
    for n in (".env.example", "environment.py", "credentials.py", "keys.md", "secrets.yml.template"):
        assert not is_secret_file(n), n
