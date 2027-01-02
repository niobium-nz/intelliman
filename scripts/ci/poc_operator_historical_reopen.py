"""Reopen only the successful fixed native historical recovery receipt.

Ordinary installed-release readers never select the older image from live
tags or a new run's current catalog. This closed special operation retains
recovery-only kind, with independently fixed original sources.
"""
from dataclasses import dataclass
import json

import cancelled_window_origin as origin
import poc_operator_native_caller as native
import poc_operator_historical_prior as prior
from poc_operator_historical_reconcile import _current_publication

_FAILURE="Fixed historical TEST recovery receipt is unconfirmed."

# Exact reviewed operation source. Deliberately fail closed for an older,
# unreviewed or future changed recovery implementation rather than classify
# its title alone as the distinguished successful operation. This includes
# the conservative transitive repository import graph of the immutable
# entry, bootstrap and recovery writer, and the directly executed checked
# release shell script. The single reopener self-import is dormant during
# recovery (ordinary installed_release_metadata only) and cannot be
# self-pinned; this is the later trusted reader, not executed by recovery.
_PINS = {
    '.github/workflows/install-hosted-operator.yml': ('02193ecaaeaaa780ca2a3945c8200c719d24ead6',
        '711d2102c21b675111596f765d4dfcb10de253b93d5c45acfdf9f9d915b21702'),
    'scripts/ci/check_release.sh': ('d079b291ce2b5d14ec15a5f7f19707745e45192b',
        'bbe264c166a1a0ea80f74bfc338c3cdd1f14769c0b20d987f7a3daef13f3269d'),
    'scripts/ci/azure_activation.py': ('2e79d95e0e2cdf61c45968945dfbdf10c96f898e',
        '4252371c18ccfe9ed9a9ffbde6f0c2bb9488342d118330e54d8a37afad6ae5ac'),
    'scripts/ci/azure_broker.py': ('565dddaccc7a1625d53fe730a350d367e6509bd8',
        'ec8f24d3120bc96a727316fa415f6b851d8355540cf5b1b6caba05c9d40a4802'),
    'scripts/ci/azure_direct.py': ('c53422c227ac26aae846ce014771d00ed662a654',
        '2d022f83f8a253bc8e2ae42a4b21af728e14e038d7b266c26361d6366337aa10'),
    'scripts/ci/azure_direct_preview.py': ('f6b92dd3c8ddb9fd1619cca6a501a520c8e550d2',
        'e6b756840ee0fd1b2354cf69b74e7257595b22f6a59e8b0ce8aec6a5fde8c9a7'),
    'scripts/ci/azure_onboarding_window.py': ('4bda4c6b5e4e9bdb64b698c968d7ebf42e132e71',
        'f38c537a845c9e1f790c9006cb3011979d4326500ee6f74d304cc3cc487d9551'),
    'scripts/ci/azure_sender.py': ('53eaa70afa8b3ff45a7cd404a2e174f136c9d0af',
        '9132aad4e1866157f438b962a3d577b81b723de12755df90871b1720a7299bbe'),
    'scripts/ci/azure_state.py': ('4b6cd14d9ce78f7b6a9ab3427815be276c9899bc',
        'ebdfbc316e7f3784c0d44366b9df8e6b353a758c1b118eec990ef17ac7a89349'),
    'scripts/ci/azure_test.py': ('466f57be1aa8d90791c4fa18f8d5d1fe6fbc2ce4',
        '3f22fef86b5d8970cf0ff734ec006c8b2583bdfac6ac0cfcbcb34468be6d366f'),
    'scripts/ci/azure_test_source_admission.py': ('6b4c16e6f07535492a561c6af970c70c08b47da9',
        '01b0a15233d9765f1a3b954c987c992cb5b604ba2e7aba009668b1119f728b99'),
    'scripts/ci/cancelled_window_origin.py': ('68d4c858fc989c4c4211e9186ca44bde69968ecb',
        '862a1d751acdc9021a25329448a1abfd8bf12c87477af24d27e27b6342961f1a'),
    'scripts/ci/check_direct_model.py': ('d84a9590dc7aa8b5916ff0acb90d4e6c29942613',
        '9c200a1a3e98c4445c845901885abbe9f237ba6e678c47c9f04c409cba630117'),
    'scripts/ci/check_worker_parameters.py': ('f8b8698f1bd1d2e44276b17da89b7b971dc965c1',
        'c2006b573751ea0fe963cf6b043f94a67bc8c2a3cd3a50008a1453653e1bd7a9'),
    'scripts/ci/checked_release_pin.py': ('8418125af48740cc70586fc944acf582e3df0cd9',
        '99b16c2995b414c7434a6f03ac04996ffb11a613e3d4c175eb07814b5e92adff'),
    'scripts/ci/hosted_certificate_renewal.py': ('81069437918151f3757fe0834577825f3c508fcb',
        '7d3d6c7d8fbd1bae759a364121594d51df64b2ebd9cd6189153761a364d5fd4d'),
    'scripts/ci/hosted_certificate_status.py': ('b58d9f36b4db10fc1405b34d318bc594f58f5253',
        '85396de937dd0a0b141b02d037f3ef7f935ebcf873d7dad7136b44d7f68e60f5'),
    'scripts/ci/hosted_linked_acceptance.py': ('5bc59f841049b8344961e35e814293aa76b9e01d',
        '1b1bdb0e29bd88e256dd8b008c559d033a913231c4c8f8825512e3c15857ca43'),
    'scripts/ci/hosted_operator_policy.py': ('34b19b354443e6ae8cc03742bbf03dcdfa5ec338',
        '3ac7026886fe4f970796b5f994d3e6be3f8682a0d27c70bb97519ddaf346ec53'),
    'scripts/ci/hosted_release.py': ('b17100e3033dbba3e262b128ca978446115f6476',
        'ccd60e02ba506553022c8ed7a2b70e9ae64da29d8387009a12e590bfd65ef736'),
    'scripts/ci/independent_sender_evidence_contract.py': ('97ea30016abac9f6120f406d456c546b3b8b3c04',
        'cb6a81dbf6c52cbf25f017e8e0dce0fa12125cf316d9a8d67a85593cd09b8a9f'),
    'scripts/ci/independent_sender_native_caller.py': ('7538c85cb309949612b2a8bba43f908a874a27ef',
        '9d817c58d881ef347f03c38bf39307774d4d2bf046f15ccc7b00a705f69e1e68'),
    'scripts/ci/independent_sender_native_producer.py': ('4e1749b4f449ada61d80f23e34fdce12728aa1c1',
        '4f4c2008a27c41fb5cb49556dbcb764dff1957f7ad78c7a517860978ad73e675'),
    'scripts/ci/independent_sender_native_receipts.py': ('ef635d0ceff383ad3c8bc036f3368ca724098b87',
        'b0c843121ba2aea6b3d76ee4e01123fc14ca9545c3aecc6eae2d058fd5b923cd'),
    'scripts/ci/independent_sender_singleton_receipts.py': ('eefd6773842af886817d2671333d1fbbfa5e3a72',
        '0b85ef6d9daab114ec81db25c1a65d8993284d403391f2186e29c85bc5527a28'),
    'scripts/ci/onboarding_release_schema.py': ('855b361d3a2a5363f4625bc6c183ce92d3669525',
        '22f23ddae1c463669b858dcdb7e6e50af44b4edd4842a02ddc03cc6b9b1633a9'),
    'scripts/ci/onboarding_vendor_provenance.py': ('68b39d2caeb0eac3c664bb6ba7d0dae8c4d7f07f',
        '301f3541a8208619c607e4d1874d7f358a5c61b27975dcb772e7b8ef2f7b7e84'),
    'scripts/ci/onboarding_window.py': ('07bc5c723de8f9357f717c730d3fcd6ac7bd23fc',
        '0b2a188f87e7687b71597c71c3a1e74c8e3d702e3e19bd1a3985dc2eb70885bb'),
    'scripts/ci/poc_operator_checkout_status.py': ('e78fbd5dcd8124a0989f5c0f172416e8a6697d03',
        '2306b28639676392cdbb7132f997eed70216c6fd5464045a9f26b3700590e0e1'),
    'scripts/ci/poc_operator_historical_bootstrap.py': ('a441defd9b4e8650119897e327593da1e29b7e3b',
        'b831489e9b24d2785f88f7a5c5d14afed9dc7b2026daa6e18a158ea3cffbc403'),
    'scripts/ci/poc_operator_historical_entry.py': ('a3624762c68a5e75c8a36209a97e95e3a86295cf',
        '677b40c92e0754e8a90fb3791e58862cbad1f76461ffc78f28d868cfa976879c'),
    'scripts/ci/poc_operator_historical_prior.py': ('52cdf0669e4ebe0dfe6ddbede5fc2e7dad6e314a',
        '05a39806d4c5df1fb7b8adc10f205055889b86ad67abe202575dca082651da52'),
    'scripts/ci/poc_operator_historical_reconcile.py': ('983b1351dee04b84e9220b8a94156d9e6df1e9db',
        '490735a8e12717cfc48790801ae0fb210d86a70a7af80ba632d07da8b7de67b5'),
    'scripts/ci/poc_operator_native_caller.py': ('67dc8d4edaf3a3c67c2bdd76e5f76693aace77f9',
        'fd2214655e1f0f349556889d716a750b1396ffe9adfc54803260a0a09dbeb27c'),
    'scripts/ci/poc_operator_native_inventory.py': ('d3a9f8f96513c58a53cefa4de4761105e2e05119',
        '365ef52d0423a8317aaa028fc4c0d7ac8b8fa0f8a6142c7b8f8d44d68efbb2c1'),
    'scripts/ci/prod_package.py': ('a2dd93125d50c1e70ec9b8d141bbc88882006799',
        '641e20337340a6d19e2baa82c693115cd1bcec49c3c7307b7ac6351e014f4579'),
    'scripts/ci/prod_preview.py': ('2c3dfac4cb77da3e8fb91610521a7190f043bc61',
        '53062287060b35e9587cc2f264489a4519ff6b061e117d377de97f314f8b2a92'),
    'scripts/ci/release_freshness.py': ('79ff1dfe042b84a5de8e7cec006a4c1391ba4093',
        '8ddca18f06f04b3c6040dd91e1cc435707f3ccd558a356ca07f437c97e687b4d'),
    'scripts/ci/release_receipt.py': ('bc4b15670f92814762e6bdcb7f62cae554e129d4',
        '123fcedb03dca8dccb6da04dc65b0a02ad21a2685f099d9b670e6cb8f6a44832'),
    'scripts/ci/standby_candidate.py': ('824d6d8db4783e55dd3c01687f031f4c6a6fe9c9',
        '78b5d562059d90ccc453c385eb2662c393b6a65755aad3ffad8dd758a54df1c1'),
}


@dataclass(frozen=True, slots=True)
class _Coordinates:
    source_commit: str
    run_id: int
    vendor_sha256: str


def _need(ok):
    if not ok:
        raise ValueError(_FAILURE)


class _ReceiptPlan:
    historical=True

    def __init__(self,coords,current,fetch):
        self.fetcher=fetch
        r=f"/actions/runs/{coords.run_id}"
        p=f"/actions/runs/{current['run']}"
        self.allowed=(prior._routes(prior._PREDECESSOR)|prior._routes(native._HISTORY)|
           frozenset((r,r+"/attempts/1",r+"/attempts/1/jobs?per_page=100",
                      p,p+"/attempts/1",p+"/attempts/1/jobs?per_page=100",
                      "/contents/"+native._RELEASE+"?ref="+coords.source_commit,
                      "/contents/scripts/ci?ref="+current["source"],
                      "/contents/"+native.MARKER+"?ref="+current["source"]))|
           frozenset("/contents/"+path+"?ref="+coords.source_commit
             for path in (*_PINS,native.RECIPE,*(p for _,p in native.MODULES))))
        # Only these exact original recovery-source file routes are read
        # with the already established 256 KiB _blob limit and dual pins.
        # Do not extend the metadata exception to directory listings, run
        # metadata, other source refs, or original ARM observations.
        self.source_files={"/contents/"+path+"?ref="+coords.source_commit:path for path in _PINS}
        self.count=0

    def get(self,path):
        _need(type(path) is str and path in self.allowed and self.count<100)
        self.count+=1
        # Existing authenticated receipt fetch rejects duplicate decoded JSON
        # keys. Recheck the bounded interpreted shape, including case shadows;
        # do not treat normalized transport as an original ARM observation.
        value=self.fetcher(path[1:])
        raw=json.dumps(value,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        _need(0<len(raw)<=native._MAX_METADATA)
        if path not in self.source_files:
            return native._strict_json(raw)
        # Native contents responses can encode a source file larger than
        # the generic metadata lexical string limit. Validate the bounded
        # exact top-level file envelope, then apply the unchanged generic
        # strict parser to every field except its one base64 string.
        # The caller's _blob validates canonical original decoding, size
        # and Git digest, followed by independently pinned Git/SHA256.
        _need(type(value) is dict and value.get("type")=="file"
              and value.get("path")==self.source_files[path]
              and value.get("encoding")=="base64" and native._hex(value.get("sha"),40)
              and type(value.get("size")) is int and 0<value["size"]<=256*1024
              and type(value.get("content")) is str and len(value["content"])<=400*1024)
        content=value["content"]
        _need(len(content.replace("\n",""))==4*((value["size"]+2)//3))
        envelope=dict(value);envelope["content"]=""
        checked=native._strict_json(json.dumps(envelope,separators=(",",":"),ensure_ascii=True,
                                                allow_nan=False).encode("ascii"))
        checked["content"]=content
        return checked

    def fetch(self,path):
        _need(type(path) is str and not path.startswith("/"))
        return self.get("/"+path)


def _run(plan,c):
    path=f"/actions/runs/{c.run_id}"
    def exact(value):
        actor=origin.dispatch_actor(value,c.run_id,prior._PREDECESSOR.install_workflow_id,
                  native._RECONCILE_TITLE,c.source_commit,native._REPO_ID,workflow=native._INSTALL)
        _need(value.get("status")=="completed" and value.get("conclusion")=="success")
        return actor
    actor=exact(plan.get(path));_need(exact(plan.get(path+"/attempts/1"))==actor)
    jobs=native._jobs(plan.get(path+"/attempts/1/jobs?per_page=100"))
    _need(len(jobs)==1)
    job=jobs[0]
    _need(native._id(job.get("run_id")) and job["run_id"]==c.run_id
          and type(job.get("run_attempt")) is int and job["run_attempt"]==1
          and job.get("head_sha")==c.source_commit and job.get("head_branch")=="main"
          and job.get("name")==native._INSTALL_JOB and job.get("workflow_name")==native._RECONCILE_TITLE
          and job.get("status")=="completed" and job.get("conclusion")=="success")
    steps=native._steps(job);found=[native._one_step(steps,name) for name in native._INSTALL_STEPS]
    _need([s["number"] for s in found]==sorted(s["number"] for s in found)
          and all(s.get("status")=="completed" and s.get("conclusion")=="success" for s in found))
    return (actor,job["id"],tuple(s["number"] for s in found))


def reopen(source,run_id,vendor,current,fetch):
    """Exact successful recovery-only native run, never an install receipt."""
    try:
        _need(native._hex(source,40) and native._id(run_id) and native._hex(vendor,64)
              and type(current) is dict and len(_PINS)>0)
        c=_Coordinates(source,run_id,vendor);plan=_ReceiptPlan(c,current,fetch)
        run=_run(plan,c)
        for path,(blob,digest) in _PINS.items():
            raw=native._blob(plan,path,source,256*1024)
            _need(native.git_digest(raw)==blob and native._sha(raw)==digest)
        current_raw=native._blob(plan,native._RELEASE,source,native.MAX_RECORD)
        _need(native.publication(current_raw)==current
              and type(current["attempt"]) is int and current["attempt"]==1
              and native.verified_vendor_sha256(source,plan.fetch)==vendor)
        _current_publication(plan,current)
        h=native._HISTORY;p=prior._PREDECESSOR
        historical_raw=native._blob(plan,native._RELEASE,h.install_source,native.MAX_RECORD)
        predecessor_raw=native._blob(plan,native._RELEASE,p.install_source,native.MAX_RECORD)
        historical=prior._anchored_record(historical_raw,h);predecessor=prior._anchored_record(predecessor_raw,p)
        prior._distinct(c,current,historical,predecessor)
        # These are historical *source* anchors only. Do not manufacture the
        # predecessor live trio: the exact successful protected recovery code
        # above required that actual pre-write sample, a single native tag
        # Merge and complete original post-readback before success.
        native._historical_metadata(c,plan,historical_raw,historical)
        native._anchored_metadata(c,plan,predecessor_raw,predecessor,p,True)
        _need(_run(plan,c)==run)
        return historical
    except Exception:
        pass
    del source,run_id,vendor,current,fetch
    raise ValueError(_FAILURE) from None
