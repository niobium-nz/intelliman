"""Owner-only initial local issuer setup for one explicitly selected environment.
Creates two private signers and their public pins. No network, trust, or Azure writes.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SPEC = importlib.util.spec_from_file_location('local_issuer', Path(__file__).resolve().with_name('local_issuer.py'))
issuer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(issuer)
require = issuer.require


def initialize(stage, origin):
    with issuer.scope(stage):
        pod = issuer.POD
        require(re.fullmatch(r'https://(?:[a-z0-9][a-z0-9-]*[.])+[a-z0-9]+/(?:[a-z0-9_-]+/)*' + pod + '/', origin),
                'Expected the dedicated environment issuer root.')
        root = issuer.projection.edge.identity_dir(pod, 'storage').parent
        parent = root.parent
        keys = Path.home() / ('.intelliman-' + stage.lower() + '-issuer')
        issuer.private_directory(parent)
        require(not root.exists() and not root.is_symlink() and not keys.exists() and not keys.is_symlink(),
                'Existing issuer or projection; inspect rather than replace it.')
        pair = {role: {'issuer': origin + role + '/', 'subject': pod + '/' + role} for role in issuer.ROLES}
        require(issuer.bindings.expected_trust(json.dumps(pair)) == pair, 'Invalid binding pair.')
        # Deliberately fail on a partial setup; never overwrite a signing key or token.
        keys.mkdir(mode=0o700)
        root.mkdir(mode=0o700)
        for role, directory in [('storage','storage'), ('publisher','bus')]:
            target = root / directory
            target.mkdir(mode=0o700)
            target.chmod(0o711)
            key = keys / (role + '.key')
            with key.open('xb') as file:
                subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048'],
                               stdout=file, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                               check=True, timeout=60)
            key.chmod(0o600)
            public = root / (role + '.pem')
            with public.open('xb') as file:
                subprocess.run(['openssl','pkey','-in',str(key),'-pubout'], stdout=file, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL, check=True, timeout=30)
            public.chmod(0o400)
        with (root / 'bindings.json').open('x') as file:
            json.dump(pair, file, indent=2)
        (root / 'bindings.json').chmod(0o400)
        inputs = issuer.load()
        require(inputs[0] == root and inputs[1] == pair, 'Cannot confirm initial issuer.')
        for role in issuer.ROLES:
            issuer.assertion(inputs, role)


def main(args):
    os.umask(0o077)
    try:
        require(len(args) == 2 and args[0] in ('TEST','PROD') and os.getuid() != 0, 'Expected non-root operator.')
        initialize(*args)
        print(f'Created and verified distinct {args[0]} local signers. No metadata published or trust installed.')
        return 0
    except Exception:
        print('Issuer initialization not confirmed. Preserve any existing files and inspect the selected private directory.', file=sys.stderr)
        return 2

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
