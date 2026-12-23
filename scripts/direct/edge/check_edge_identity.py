"""Verify one existing projected Edge workload identity without starting the source or sending data."""
from pathlib import Path
import importlib.util
import sys

SPEC = importlib.util.spec_from_file_location('stage_edge',Path(__file__).resolve().with_name('stage_edge.py'))
edge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(edge)


def check(stage, role):
    edge.bindings.require(stage in ('TEST','PROD') and role in ('storage','publisher'), 'Expected selected scope')
    pod = 'intelliman-edge-' + stage.lower()
    purpose = 'storage' if role == 'storage' else 'bus'
    image, image_id = edge.release(stage)
    edge.check_local_image(image,image_id)
    edge.bindings.require(edge.podman('image','inspect','--format',
        '{{index .Config.Labels "nz.co.niobium.intelliman.edge-identity-check"}}',image) == '1', 'Image does not implement the standalone identity command')
    edge.check_identities(pod)
    for suffix in ('tenant','client'):
        edge.podman('secret','exists',pod+'-'+purpose+'-'+suffix)
    # No account/route/credential contents appear on command line or stdout. This
    # standalone no-pod container performs exactly one workload token exchange.
    result = edge.podman('run','--rm','--name='+pod+'-'+role+'-identity-check',*edge.COMMON,
        '--network=pasta:-t,none,-u,none,-T,none,-U,none','--user=1654:1654','--tmpfs=/tmp:rw,size=16m',
        *edge.azure(pod,purpose),'-e','Intelliman__Environment='+stage,'-e','Intelliman__Role=Edge',
        '--entrypoint=dotnet',image,'/app/Intelliman.Server.dll','--edge-identity',stage,role)
    expected = f'{stage} {role} identity exchange verified. No data operation requested.'
    edge.bindings.require(result == expected, 'Unverified exchange')
    print(expected)


def main(args):
    try:
        if len(args) != 2: raise ValueError()
        check(*args)
        return 0
    except Exception:
        print('Edge identity exchange not verified. No source or queue operation requested.',file=sys.stderr)
        return 2

if __name__ == '__main__': sys.exit(main(sys.argv[1:]))
