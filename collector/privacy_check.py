#!/usr/bin/env python3
"""Fails (exit 1) if any file about to be committed contains secrets or personal data.

Runs in the workflow before every data commit, and can be run locally:
    python collector/privacy_check.py
Checks every git-tracked file plus site/data/*.json:
- the literal value of any secret passed in the environment (e.g. COINGECKO_API_KEY)
- common API key / token / private key formats
- email addresses (GitHub no-reply addresses are allowed)
"""
import glob
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = ('site/vendor/', 'site/fonts/', 'site/assets/logo_')
SECRET_ENV = ['COINGECKO_API_KEY', 'GITHUB_TOKEN', 'ALCHEMY_API_KEY', 'BLOCKSCOUT_API_KEY']
PATTERNS = {
    'CoinGecko key': r'CG-[A-Za-z0-9]{16,}',
    'GitHub token': r'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}',
    'OpenAI/Anthropic-style key': r'sk-[A-Za-z0-9_-]{20,}',
    'AWS key': r'AKIA[0-9A-Z]{16}',
    'Private key': r'-----BEGIN [A-Z ]*PRIVATE KEY-----',
    'Key assignment': r'(?i)(api[_-]?key|secret|token|password)["\']?\s*[:=]\s*["\'][A-Za-z0-9_\-]{16,}["\']',
    'Email address': r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}',
}
ALLOWED_EMAIL = re.compile(r'@users\.noreply\.github\.com$')
# Public, non-secret IDs that are meant to sit in the page source.
ALLOWED_VALUES = {
    '91ac111f5d6b4836a746a7597059395a',   # Cloudflare Web Analytics site token (public beacon ID)
}


def files():
    out = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True).stdout.split()
    out += [os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, 'site', 'data', '*.json'))]
    return sorted({f for f in out if not f.startswith(SKIP)})


def main():
    secrets = [os.environ.get(k, '').strip() for k in SECRET_ENV]
    secrets = [s for s in secrets if len(s) >= 8]
    problems = []
    for f in files():
        path = os.path.join(ROOT, f)
        try:
            text = open(path, encoding='utf-8').read()
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for s in secrets:
            if s in text:
                problems.append(f'{f}: contains the value of a secret from the environment')
        for name, pat in PATTERNS.items():
            for m in re.finditer(pat, text):
                if name == 'Email address' and ALLOWED_EMAIL.search(m.group(0)):
                    continue
                if any(v in m.group(0) for v in ALLOWED_VALUES):
                    continue
                line = text.count('\n', 0, m.start()) + 1
                problems.append(f'{f}:{line}: looks like {name.lower()}')
    if problems:
        print('PRIVACY CHECK FAILED; nothing will be committed:')
        for p in problems:
            print('  ' + p)
        sys.exit(1)
    print(f'Privacy check passed ({len(files())} files).')


if __name__ == '__main__':
    main()
