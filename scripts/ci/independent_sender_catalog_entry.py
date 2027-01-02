"""Fixed sender-catalog-only runner entry, loaded from the exact protected Git blob.

Verify the complete flat local import directory before importing any project
module. No path choice, remote Git resolution or alternate operation. This
is not the admission itself: the catalog bootstrap independently rechecks
native event, source, role and policy before its one private catalog observation.
"""
from contextlib import contextmanager
import hashlib
import importlib.abc
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import uuid

_FAILURE = "Protected TEST sender catalog entry is unconfirmed."
_OPERATION = "collect-sender-catalog"
_ENTRY = "independent_sender_catalog_entry.py"
_BOOTSTRAP = "independent_sender_catalog_bootstrap.py"
_MAX_FILES = 1024
_MAX_FILE = 1024 * 1024
_MAX_TOTAL = 16 * 1024 * 1024
_GIT = "/usr/bin/git"
_GIT_ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C", "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_ATTR_NOSYSTEM": "1", "GIT_NO_REPLACE_OBJECTS": "1"}


def _need(v):
    if not v:
        raise ValueError(_FAILURE)


def _directory(path, private=False):
    _need(path.is_absolute() and path.resolve(strict=True) == path)
    s = path.lstat()
    _need(stat.S_ISDIR(s.st_mode) and s.st_uid == os.geteuid() and not s.st_mode & 0o022
          and (not private or stat.S_IMODE(s.st_mode) == 0o700))
    return (s.st_dev, s.st_ino, s.st_uid, s.st_mode)


def _epoch(s):
    return (s.st_dev, s.st_ino, s.st_uid, s.st_mode, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _regular(s, maximum):
    _need(stat.S_ISREG(s.st_mode) and s.st_uid == os.geteuid() and s.st_nlink == 1
          and not s.st_mode & 0o022 and 0 <= s.st_size <= maximum)


def _raw(directory, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
    try:
        before = os.fstat(fd)
        _regular(before, _MAX_FILE)
        data = bytearray()
        while len(data) < before.st_size:
            part = os.read(fd, min(65536, before.st_size - len(data)))
            _need(bool(part)); data.extend(part)
        _need(os.read(fd, 1) == b"" and _epoch(before) == _epoch(os.fstat(fd)) ==
              _epoch(os.stat(name, dir_fd=directory, follow_symlinks=False)))
        return bytes(data)
    finally:
        os.close(fd)


def _root_context(env):
    source, run = env.get("GITHUB_SHA"), env.get("GITHUB_RUN_ID")
    _need(type(source) is str and re.fullmatch(r"[0-9a-f]{40}", source) and
          type(run) is str and re.fullmatch(r"[1-9][0-9]{0,17}", run))
    intent=env.get("INTELLIMAN_SENDER_CATALOG_INTENT_SHA256")
    _need(source!="0"*40 and type(intent) is str and re.fullmatch(r"[0-9a-f]{64}",intent) and intent!="0"*64)
    fixed = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REPOSITORY_ID":"1495945697",
             "GITHUB_REF": "refs/heads/main", "GITHUB_REF_TYPE":"branch", "GITHUB_REF_PROTECTED": "true", "GITHUB_RUN_ATTEMPT": "1",
             "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_JOB": "sender-native-readback", "GITHUB_WORKFLOW_SHA": source,
             "GITHUB_WORKFLOW_REF": "niobium-nz/intelliman/.github/workflows/independent-sender-native-readback.yml@refs/heads/main",
             "GITHUB_SERVER_URL":"https://github.com", "GITHUB_API_URL":"https://api.github.com", "STAGE": "TEST",
             "RESOURCE_GROUP":"rg-intelliman-test","LOCATION":"westus2","AZURE_RESOURCE_PREFIX":"intelliman",
             "INTELLIMAN_SENDER_NATIVE_OPERATION":_OPERATION}
    _need(all(env.get(k) == v for k, v in fixed.items()) and not env.get("TEST_CANDIDATE_SHA"))
    root = Path(env["GITHUB_WORKSPACE"])
    _need(root == Path.cwd() and root.name == root.parent.name == "intelliman")
    temp = root.parents[1] / "_temp"
    _need(env.get("RUNNER_TEMP") == str(temp))
    for path in (root, root / "scripts", root / "scripts/ci", temp):
        _directory(path)
    return root, temp, source, run


def _trusted_git():
    path = Path(_GIT)
    # Fixed system executable; no PATH, repository or user replacement.
    _need(path.resolve(strict=True) == path)
    for p in (path, *path.parents):
        s = p.lstat()
        _need(s.st_uid == 0 and not s.st_mode & 0o022 and
              (stat.S_ISREG(s.st_mode) and s.st_mode & 0o111 if p == path else stat.S_ISDIR(s.st_mode)))


def _git(root, *args):
    proc = subprocess.run((_GIT, "--no-replace-objects", "--no-pager", "-c", "core.untrackedCache=false", "-C", str(root), *args),
                          env=_GIT_ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=20, check=True)
    _need(len(proc.stdout) <= 1024 * 1024)
    return proc.stdout


def _inventory(root, source):
    _trusted_git()
    git = root / ".git"
    for path in (git, git / "objects", git / "objects/info", git / "objects/pack"):
        _directory(path)
    config=git/"config";initial=_epoch(config.lstat());_regular(config.lstat(),65536)
    # Same closed ordinary local Git keys as the complete catalog checkout
    # guard, before any repository module is imported.
    keys = _git(root, "config", "--local", "--no-includes", "--null", "--name-only", "--list").decode("ascii").split("\0")
    _need(keys[-1] == "" and all(k and len(k) <= 512 for k in keys[:-1]))
    names=[k.casefold() for k in keys[:-1]]
    required={"core.repositoryformatversion":b"0\n","core.filemode":b"true\n","core.bare":b"false\n"}
    optional={"core.logallrefupdates":b"true\n","core.sparsecheckout":b"false\n","core.ignorecase":b"false\n","gc.auto":b"0\n"}
    inert={"remote.origin.url","remote.origin.fetch","remote.origin.tagopt","branch.main.remote","branch.main.merge","user.name","user.email"}
    _need(len(names)==len(set(names)) and set(required)<=set(names)<=set(required)|set(optional)|inert)
    for key,wanted in (required|optional).items():
        if key in names:_need(_git(root,"config","--local","--no-includes","--get-all",key)==wanted)
    _need(_git(root, "rev-parse", "--show-toplevel") == str(root).encode() + b"\n" and
          _git(root, "rev-parse", "--absolute-git-dir") == str(git).encode() + b"\n" and
          _git(root, "rev-parse", "HEAD") == source.encode() + b"\n" and
          _git(root, "rev-parse", "--is-shallow-repository") == b"false\n" and
          _git(root, "for-each-ref", "--format=%(refname)", "refs/replace") == b"")
    _need(all(not os.path.lexists(git / p) for p in ("shallow", "info/sparse-checkout", "info/grafts", "info/attributes", "objects/info/alternates",
                                                    "objects/info/http-alternates")) and
          not any((git / "objects/pack").glob("*.promisor")))
    # The approved ci directory is flat, tracked ordinary files only. No
    # local package/namespace, pycache, extension or untracked import shadow.
    rows = _git(root, "ls-tree", "-r", "-z", "--full-tree", source, "scripts/ci").split(b"\0")
    _need(rows[-1] == b"" and 0 < len(rows) - 1 <= _MAX_FILES)
    result = {}
    for row in rows[:-1]:
        match = re.fullmatch(rb"(100644|100755) blob ([0-9a-f]{40})\tscripts/ci/([A-Za-z0-9_.-]+)", row)
        _need(match is not None)
        name = match[3].decode("ascii")
        _need(name not in result and name not in (".", "..") and not name.endswith((".pyc", ".pyo", ".so")))
        result[name] = match[2].decode("ascii")
    _need(_ENTRY in result and _BOOTSTRAP in result and _epoch(config.lstat())==initial
          and _git(root,"rev-parse","HEAD")==source.encode()+b"\n")
    return result


def _closure(path, expected):
    identity = _directory(path)
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    originals = {}
    try:
        s = os.fstat(directory)
        _need((s.st_dev, s.st_ino, s.st_uid, s.st_mode) == identity and set(os.listdir(directory)) == set(expected))
        total = 0
        for name, blob in expected.items():
            raw = _raw(directory, name)
            total += len(raw)
            _need(total <= _MAX_TOTAL and hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() == blob)
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.py", name):
                originals[name[:-3]] = raw
        _need(set(os.listdir(directory)) == set(expected) and _directory(path) == identity)
    finally:
        os.close(directory)
    return originals


class _ExactLoader(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Execute only the already checked original bytes, never a reread or pyc."""
    def __init__(self, path, originals):
        _need(not set(originals) & (set(sys.stdlib_module_names) | set(sys.modules)))
        self.path = path
        self.originals = dict(originals)

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in self.originals or path is not None or target is not None:
            return None
        return importlib.util.spec_from_file_location(fullname, self.path / (fullname + ".py"), loader=self)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        name = module.__spec__.name
        filename = str(self.path / (name + ".py"))
        _need(module.__file__ == filename and module.__spec__.origin == filename)
        exec(compile(self.originals[name], filename, "exec", dont_inherit=True), module.__dict__)


@contextmanager
def _new_home(env, temp, run):
    private = temp / ("intelliman-sender-catalog-" + run + "-" + uuid.uuid4().hex)
    # Fresh exclusive creation through the exact held runner directory;
    # retain all original descriptors until prelogin and command propagation
    # finish. A same-owner/name replacement is never the original cache.
    temp_identity=_directory(temp);descriptor=os.open(temp,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    def identity(s):return (s.st_dev,s.st_ino,s.st_uid,s.st_mode)
    def opened(fd):return identity(os.fstat(fd))
    try:
        _need(opened(descriptor)==temp_identity)
        os.mkdir(private.name,mode=0o700,dir_fd=descriptor)
        owned=os.open(private.name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=descriptor)
        try:
            home_identity=_directory(private,True);_need(opened(owned)==home_identity)
            os.mkdir("azure",mode=0o700,dir_fd=owned)
            azure=private/"azure";cfg=os.open("azure",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=owned)
            try:
                config_identity=_directory(azure,True)
                def fence():
                    _need(opened(cfg)==_directory(azure,True)==config_identity==identity(os.stat("azure",dir_fd=owned,follow_symlinks=False))
                          and opened(owned)==_directory(private,True)==home_identity==identity(os.stat(private.name,dir_fd=descriptor,follow_symlinks=False))
                          and opened(descriptor)==_directory(temp)==temp_identity
                          and set(os.listdir(owned))=={"azure"} and os.listdir(cfg)==[])
                fence()
                yield dict(env, HOME=str(private), AZURE_CONFIG_DIR=str(azure)),fence
                fence()
            finally:os.close(cfg)
        finally:os.close(owned)
    finally:os.close(descriptor)


def _propagate(env, temp, home_fence):
    # Only the runner's original current step command file. Do not append to
    # an arbitrary path, an existing command, or an alias to another file.
    home_fence()
    path = Path(env["GITHUB_ENV"])
    parent = temp / "_runner_file_commands"
    _need(path.parent == parent and re.fullmatch(r"set_env_[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", path.name))
    identity = _directory(parent)
    directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        d = os.fstat(directory)
        _need((d.st_dev, d.st_ino, d.st_uid, d.st_mode) == identity)
        fd = os.open(path.name, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
        try:
            before = os.fstat(fd)
            _regular(before, 0)
            _need(_epoch(before) == _epoch(os.stat(path.name, dir_fd=directory, follow_symlinks=False)))
            data = ("HOME=" + env["HOME"] + "\nAZURE_CONFIG_DIR=" + env["AZURE_CONFIG_DIR"] + "\n").encode("ascii")
            home_fence()
            _need(b"\r" not in data and data.count(b"\n") == 2 and len(data) <= 4096 and os.write(fd, data) == len(data))
            after = os.fstat(fd)
            _need(_epoch(after) == _epoch(os.stat(path.name, dir_fd=directory, follow_symlinks=False)) and
                  _epoch(after)[:5] == _epoch(before)[:5] and after.st_size == len(data))
            home_fence()
        finally:
            os.close(fd)
        _need(_directory(parent) == identity)
    finally:
        os.close(directory)


class _EntryFailure(ValueError):
    def __init__(self, stage):
        super().__init__(_FAILURE)
        self.stage = stage


def _main(stage, env):
    category = "entry-context"
    try:
        _need(stage in ("preflight", "observe") and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
        root, temp, source, run = _root_context(env)
        ci = root / "scripts/ci"
        category = "entry-inventory";expected = _inventory(root, source)
        category = "entry-closure";originals = _closure(ci, expected)
        _need(_inventory(root,source)==expected)
        # Never add a checkout directory to sys.path. Only the frozen original
        # checked module bytes are available for project imports.
        category = "entry-import"
        _need(all(type(v) is str and Path(v).is_absolute() and not Path(v).resolve().is_relative_to(root) for v in sys.path))
        loader = _ExactLoader(ci, originals)
        sys.meta_path.insert(0, loader)
        try:
            import independent_sender_catalog_bootstrap as bootstrap
            _need(Path(bootstrap.__file__) == ci / _BOOTSTRAP)
            if stage == "preflight":
                category = "entry-private-home"
                with _new_home(env,temp,run) as (scoped,home_fence):
                    category = "entry-bootstrap";prepared=bootstrap._preflight(scoped)
                    _need(type(prepared) is dict and set(prepared)=={"stage","authority_verified"} and prepared["stage"]=="protected-source-preflight-complete" and prepared["authority_verified"] is False)
                    category = "entry-command-file";_propagate(scoped,temp,home_fence)
            else:
                category = "entry-bootstrap";result = bootstrap._run(dict(env))
                category = "entry-output";categorical=bootstrap._categorical(result)
                flags=("actual_provenance_verified","actual_completeness_verified","actual_currentness_verified","actual_continuity_verified",
                    "actual_permission_verified","actual_approval_verified","actual_custody_verified","actual_provider_membership_verified","authority_verified")
                _need(type(categorical) is dict and set(categorical)=={"stage",*flags} and categorical["stage"]=="private-catalog-candidate-derived"
                      and all(categorical[flag] is False for flag in flags))
                print(json.dumps(categorical,sort_keys=True,separators=(",", ":")))
        finally:
            sys.meta_path.remove(loader)
        return
    except Exception:
        pass
    del env
    raise _EntryFailure(category) from None


if __name__ == "__main__":
    try:
        _need(len(sys.argv) == 2 and sys.argv[0]=="-")
        _main(sys.argv[1], dict(os.environ))
    except _EntryFailure as refused:
        sys.exit(_FAILURE + " Stage: " + refused.stage + ".")
    except Exception:
        sys.exit(_FAILURE + " Stage: entry-context.")
