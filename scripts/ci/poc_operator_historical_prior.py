"""Fixed supplied historical predecessor qualification; no executing caller.

This is a pure candidate check over original public native metadata and the
separately supplied live tag projection. It cannot produce native evidence,
prove currentness, or independently authenticate the source of that evidence.
A future distinctly admitted recovery-only caller must separately enforce
current protected source, role, stopped original inventory and each fence.
"""
from dataclasses import dataclass, field
import os

from independent_sender_native_receipts import _preflight
import poc_operator_native_caller as native

_MAX_TOTAL = 12 * 1024 * 1024
_MAX_NODES = 400000
_FAILURE = "Fixed historical TEST stopped predecessor is unconfirmed."

# The last independently retained successful ordinary TEST stopped installer.
# Not chosen from live tags, the observed image, or caller input.
_PREDECESSOR = native._HistoricalAnchor(
    52251896118, "296d1e2b87e57981e0f180eb8383cacb0a5a2e92", 467796122, 161584885737,
    "3ffe0c7544b2aba415c35d8b078af4fa1d653e9d",
    "e8c7800866ee2c1f8f2340f3ae0231877a2d7f90",
    "2aa471f43356fb30ec02e8f9bcf74df14b9fffd295acfd4598f0d9c13a90b290",
    52234627412, "5e5c2ea5c10cd0ec010f00c2188dc6df7ac516c3", 454829223,
    (161530031090, 161530944234),
    ((native.RECIPE, "b03c86424f285b04dde49cc9e5910d588b2b4020"),
     (native.MODULES[0][1], "3050aa47d42d677ab444c7c5892a13353ab5d048"),
     (native.MODULES[1][1], "78ac1a8f5acc35c535bc4fea6e90c39eb1c98271"),
     (native.MODULES[2][1], "d3d2fc07d53b320af53cb6ca0e73d33b7cb0f435")),
)


@dataclass(frozen=True, slots=True)
class _SuppliedPriorCandidate:
    predecessor: tuple = field(repr=False)
    historical: tuple = field(repr=False)
    current: tuple = field(repr=False)
    vendor_sha256: str = field(repr=False)
    predecessor_evidence: tuple = field(repr=False)
    historical_evidence: tuple = field(repr=False)

    @property
    def actual_prior_tags_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_stopped_release_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(value):
    if not value:
        raise ValueError(_FAILURE)


def _record_tuple(record):
    return tuple(record[k] for k in ("source","run","attempt","image","image_id"))


def _anchored_record(raw,anchor):
    _require(type(raw) is bytes and 0<len(raw)<=native.MAX_RECORD
             and native._sha(raw)==anchor.release_sha256 and native.git_digest(raw)==anchor.release_blob)
    record = native.publication(raw)
    _require(record["source"]==anchor.publication_source and record["run"]==anchor.publication_run
             and type(record["attempt"]) is int and record["attempt"]==1)
    return record


def _distinct(expected,current,historical,prior):
    failed = native._HISTORY
    predecessor = _PREDECESSOR
    _require(failed.install_workflow_id==predecessor.install_workflow_id
             and failed.publication_workflow_id==predecessor.publication_workflow_id
             and failed.vendor_blobs==predecessor.vendor_blobs)
    ids = (expected.run_id,current["run"],failed.install_run,failed.publication_run,
           predecessor.install_run,predecessor.publication_run)
    sources = (expected.source_commit,current["source"],failed.install_source,failed.publication_source,
               predecessor.install_source,predecessor.publication_source)
    _require(len(set(ids))==len(ids) and len(set(sources))==len(sources)
             and predecessor.install_job!=failed.install_job
             and len(set((*failed.publication_jobs,*predecessor.publication_jobs)))==4)
    for field_name in ("source","run","image","image_id"):
        _require(len({r[field_name] for r in (current,historical,prior)})==3)


def _routes(anchor):
    paths = set()
    for run_id in (anchor.install_run,anchor.publication_run):
        run = f"/actions/runs/{run_id}"
        paths.update((run,run+"/attempts/1",run+"/attempts/1/jobs?per_page=100"))
    paths.update("/contents/"+path+"?ref="+anchor.install_source
                 for path in (native._RELEASE,native._INSTALL,*(path for path,_ in anchor.vendor_blobs)))
    paths.update(("/contents/scripts/ci?ref="+anchor.publication_source,
                  "/contents/"+native.MARKER+"?ref="+anchor.publication_source))
    return frozenset(paths)


class _SuppliedMetadata:
    """Exact finite original metadata map, never a live transport."""
    historical = True

    def __init__(self,raw):
        paths = _routes(_PREDECESSOR)|_routes(native._HISTORY)
        _require(type(raw) is dict and len(paths)==28 and set(raw)==paths
                 and all(type(body) is bytes and 0<len(body)<=native._MAX_METADATA for body in raw.values())
                 and sum(map(len,raw.values()))<=_MAX_TOTAL)
        _require(sum(_preflight(body) for body in raw.values())<=_MAX_NODES)
        self.values = {path:native._strict_json(body) for path,body in raw.items()}
        self.used = set()

    def get(self,path):
        _require(type(path) is str and path in self.values)
        self.used.add(path)
        return self.values[path]


def _prior_tags(tags,vendor):
    _require(type(tags) is dict and len(tags)<=50
             and all(type(k) is str and 0<len(k)<=512 and type(v) is str and len(v)<=256
                     for k,v in tags.items())
             and len({k.casefold() for k in tags})==len(tags))
    found = {key for key in tags if key.lower().startswith("intelliman-hosted-")}
    _require(found==set(native.KEYS)
             and tuple(tags[k] for k in native.KEYS)==(
                 _PREDECESSOR.install_source,str(_PREDECESSOR.install_run)+"/1",vendor))


def _qualify(expected,current_raw,historical_raw,prior_raw,metadata,tags):
    """Only supplied exact native originals; no independent actual authority.

    The live tag projection must later come from the fixed original-body
    replay, not caller-provided or constructed tags. No native write, source
    selection, lease, currentness or installed-status claim is made here.
    """
    try:
        current = native._check_expected(expected,current_raw)
        historical = _anchored_record(historical_raw,native._HISTORY)
        prior = _anchored_record(prior_raw,_PREDECESSOR)
        _distinct(expected,current,historical,prior)
        _prior_tags(tags,expected.vendor_sha256)
        supplied = _SuppliedMetadata(metadata)
        historical_evidence = native._historical_metadata(expected,supplied,historical_raw,historical)
        prior_evidence = native._anchored_metadata(expected,supplied,prior_raw,prior,_PREDECESSOR,True)
        _require(supplied.used==set(supplied.values))
        return _SuppliedPriorCandidate(_record_tuple(prior),_record_tuple(historical),_record_tuple(current),
                                       expected.vendor_sha256,prior_evidence,historical_evidence)
    except Exception:
        pass
    del expected,current_raw,historical_raw,prior_raw,metadata,tags
    raise ValueError(_FAILURE) from None


def _checkout_prior(expected,current,historical,deadline):
    """Private local immutable checkout prerequisite for a future caller."""
    raw,prior = native._anchored_checkout(expected,current,deadline,_PREDECESSOR)
    _distinct(expected,current,historical,prior)
    env = native._basic_env(expected.isolated_home)|{"GIT_CONFIG_NOSYSTEM":"1",
          "GIT_CONFIG_GLOBAL":os.devnull,"GIT_OPTIONAL_LOCKS":"0",
          "GIT_NO_LAZY_FETCH":"1","GIT_ALLOW_PROTOCOL":""}
    git = native._trusted_executable(native._GIT)
    _require(native._bounded_command((git,"--no-replace-objects","merge-base","--is-ancestor",
         _PREDECESSOR.install_source,native._HISTORY.install_source),env,deadline)==b"")
    return raw,prior
