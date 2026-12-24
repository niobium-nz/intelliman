"""Prepare private PROD catalog worker parameters and public route references offline."""
from pathlib import Path
import argparse
import json
import os
import sys

import check_worker_parameters as checks


def read(path):
    with Path(path).open('rb') as stream:
        data = stream.read(65537)
    checks.require(0 < len(data) <= 65536, 'input size')
    return json.loads(data, object_pairs_hook=checks.unique)


def binding(value, environment="PROD"):
    checks.require(isinstance(value, dict) and set(value) == {
        'environment', 'accountAlias', 'slot', 'accountFingerprint', 'destinationGroups'}, 'binding fields')
    checks.require(environment in ('TEST','PROD') and value['environment'] == environment and
        checks.matches(r'[a-z0-9][a-z0-9._-]{0,63}', value['accountAlias']) and
        checks.matches(r'im-[a-f0-9]{32}', value['slot']) and
        checks.matches(r'[a-f0-9]{64}', value['accountFingerprint']), 'catalog scope')
    aliases = checks.group_aliases(value['destinationGroups'])
    checks.require(all(checks.matches(r'[a-z0-9][a-z0-9._-]{0,63}', name) for name in aliases), 'catalog aliases')
    return value, sorted(aliases)


def references(value, revision, environment="PROD"):
    selected, aliases = binding(value, environment)
    return {'routingRevision': checks.check_revision(revision), 'destinationAliases': aliases,
            'senderAccountAlias': selected['accountAlias']}


def parameters(value, revision, digest, mode, keys, environment="PROD"):
    selected, _ = binding(value, environment)
    modes = ('standby', 'operator') if environment == "TEST" else ('standby', 'operator', 'worker')
    checks.require(mode in modes and checks.matches(r'[a-f0-9]{64}', digest), 'release or mode')
    checks.require(isinstance(keys, dict) and set(keys) == {'guardKey', 'operatorKey'} and
        checks.matches(r'[a-f0-9]{64}', keys['guardKey']) and
        checks.matches(r'[!-~]{32,128}', keys['operatorKey']) and keys['guardKey'] != keys['operatorKey'], 'operator keys')
    values = {**keys, 'binding': selected, 'configurationVersion': checks.check_revision(revision),
              'serverDigest': digest, 'mode': mode}
    return {'$schema': 'https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#',
            'contentVersion': '1.0.0.0', 'parameters': {key: {'value': value} for key, value in values.items()}}


def create(path, value):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binding', type=Path, help='Private file exported from your PROD sender operator')
    parser.add_argument('revision')
    parser.add_argument('--environment', choices=('PROD','TEST'), default='PROD', help='TEST supports only the isolated no-send smoke models')
    parser.add_argument('--references-only', action='store_true')
    parser.add_argument('--digest')
    parser.add_argument('--mode', choices=('standby', 'operator', 'worker'), default='standby')
    parser.add_argument('--keys', type=Path, help='Private guardKey/operatorKey file')
    parser.add_argument('--output', type=Path, help='New private ARM parameter file; never printed')
    args = parser.parse_args()
    try:
        selected = read(args.binding)
        if args.references_only:
            print(json.dumps(references(selected, args.revision, args.environment), separators=(',', ':')))
            return 0
        if args.keys is None or args.output is None:
            raise ValueError('Missing private inputs')
        create(args.output, parameters(selected, args.revision, args.digest, args.mode, read(args.keys), args.environment))
        print(f'Private {args.environment} parameters created. No deployment requested.')
        return 0
    except (ValueError, KeyError, TypeError, OSError):
        print('Invalid or unavailable private catalog configuration. No deployment requested.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
