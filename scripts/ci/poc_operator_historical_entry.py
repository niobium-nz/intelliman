"""Fixed historical-only runner entry, loaded from the exact protected Git blob.

Verify the complete flat local import directory before importing any project
module. No path choice, remote Git resolution or alternate operation. This
is not the admission itself: the existing bootstrap independently rechecks
native event, source, role and policy before its one historical observation.
"""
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

_FAILURE = "Protected TEST historical operator entry is unconfirmed."
_OPERATION = "inspect-historical-native-inventory"
_RECONCILE = "reconcile-historical-stopped"
_ENTRY = "poc_operator_historical_entry.py"
_MAX_FILES = 1024
_MAX_FILE = 1024 * 1024
_MAX_TOTAL = 16 * 1024 * 1024
_GIT = "/usr/bin/git"
_BOOTSTRAP_FAILURE_STAGES = frozenset({"bootstrap-context", "bootstrap-event", "bootstrap-checkout",
    "bootstrap-checkout-status", "bootstrap-native", "bootstrap-recheck", "bootstrap-observation", "bootstrap-reconciliation", "bootstrap-categorical"})
_GIT_ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C", "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}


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
    reconciliation=env.get("OPERATION")==_RECONCILE
    workflow=".github/workflows/install-hosted-operator.yml" if reconciliation else ".github/workflows/onboarding-operator-window.yml"
    fixed = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "niobium-nz/intelliman",
             "GITHUB_REF": "refs/heads/main", "GITHUB_REF_PROTECTED": "true", "GITHUB_RUN_ATTEMPT": "1",
             "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_JOB": ("install" if reconciliation else "window"), "GITHUB_WORKFLOW_SHA": source,
             "GITHUB_WORKFLOW_REF": "niobium-nz/intelliman/"+workflow+"@refs/heads/main",
             "STAGE": "TEST", "SELECTED_ENVIRONMENT": "test", "OPERATION": (_RECONCILE if reconciliation else _OPERATION),
             "EXPECTED_PARENT_SOURCE": source}
    if reconciliation:
        fixed["RECONCILE_FAILED_INSTALL_RUN"]=""
    else:
        fixed.update(WINDOW_MINUTES="30",ORIGINATING_RUN_ID="")
    _need(all(env.get(k) == v for k, v in fixed.items()))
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
    proc = subprocess.run((_GIT, "--no-replace-objects", "--no-pager", "-C", str(root), *args),
                          env=_GIT_ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=20, check=True)
    _need(len(proc.stdout) <= 1024 * 1024)
    return proc.stdout


def _inventory(root, source):
    _trusted_git()
    git = root / ".git"
    for path in (git, git / "objects", git / "objects/info", git / "objects/pack"):
        _directory(path)
    _regular((git / "config").lstat(), 65536)
    keys = _git(root, "config", "--local", "--no-includes", "--null", "--name-only", "--list").decode("ascii").split("\0")
    _need(keys[-1] == "" and all(k and len(k) <= 512 for k in keys[:-1]))
    for key in keys[:-1]:
        key = key.casefold()
        _need(not key.startswith(("include", "filter.", "diff.", "url.")) and
              key not in ("core.worktree", "core.fsmonitor", "core.ignorestat", "core.sparsecheckoutcone",
                          "extensions.partialclone", "extensions.worktreeconfig") and
              not key.endswith((".promisor", ".partialclonefilter", ".extraheader")))
        if key == "core.sparsecheckout":
            _need(_git(root, "config", "--local", "--get-all", key) == b"false\n")
    _need(_git(root, "rev-parse", "--show-toplevel") == str(root).encode() + b"\n" and
          _git(root, "rev-parse", "--absolute-git-dir") == str(git).encode() + b"\n" and
          _git(root, "rev-parse", "HEAD") == source.encode() + b"\n" and
          _git(root, "rev-parse", "--is-shallow-repository") == b"false\n" and
          _git(root, "for-each-ref", "--format=%(refname)", "refs/replace") == b"")
    _need(all(not os.path.lexists(git / p) for p in ("shallow", "info/sparse-checkout", "objects/info/alternates",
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
    _need(_ENTRY in result and "poc_operator_historical_bootstrap.py" in result)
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


def _new_home(env, temp, run):
    private = temp / ("intelliman-operator-historical-" + run + "-" + uuid.uuid4().hex)
    # Fresh exclusive owner-only directories, never select/reuse an old cache.
    private.mkdir(mode=0o700)
    azure = private / "azure"
    azure.mkdir(mode=0o700)
    _directory(private, True); _directory(azure, True)
    return dict(env, HOME=str(private), AZURE_CONFIG_DIR=str(azure))


def _propagate(env, temp):
    # Only the runner's original current step command file. Do not append to
    # an arbitrary path, an existing command, or an alias to another file.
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
            _need(b"\r" not in data and data.count(b"\n") == 2 and len(data) <= 4096 and os.write(fd, data) == len(data))
            after = os.fstat(fd)
            _need(_epoch(after) == _epoch(os.stat(path.name, dir_fd=directory, follow_symlinks=False)) and
                  _epoch(after)[:5] == _epoch(before)[:5] and after.st_size == len(data))
        finally:
            os.close(fd)
        _need(_directory(parent) == identity)
    finally:
        os.close(directory)


class _EntryFailure(ValueError):
    def __init__(self, stage):
        super().__init__(_FAILURE)
        self.stage = stage


def _failure_category(category,bootstrap,failure):
    if (category == "entry-bootstrap" and bootstrap is not None
            and type(failure) is bootstrap._StageFailure and type(failure.stage) is str
            and failure.stage in _BOOTSTRAP_FAILURE_STAGES):
        return failure.stage
    return category


def _main(stage, env):
    category = "entry-context"
    bootstrap = None
    try:
        reconciliation=env.get("OPERATION")==_RECONCILE
        _need(stage in ("preflight", "reconcile" if reconciliation else "observe")
              and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
        root, temp, source, run = _root_context(env)
        ci = root / "scripts/ci"
        category = "entry-inventory";expected = _inventory(root, source)
        category = "entry-closure";originals = _closure(ci, expected)
        # Never add a checkout directory to sys.path. Only the frozen original
        # checked module bytes are available for project imports.
        category = "entry-import"
        _need(str(ci) not in sys.path)
        loader = _ExactLoader(ci, originals)
        sys.meta_path.insert(0, loader)
        try:
            import poc_operator_historical_bootstrap as bootstrap
            _need(Path(bootstrap.__file__) == ci / "poc_operator_historical_bootstrap.py")
            if stage == "preflight":
                category = "entry-private-home";scoped = _new_home(env, temp, run)
                category = "entry-bootstrap";_need((bootstrap._preflight(scoped,True) if reconciliation else bootstrap._preflight(scoped)) is True)
                category = "entry-command-file";_propagate(scoped, temp)
            else:
                category = "entry-bootstrap";result = bootstrap._run(dict(env),True) if reconciliation else bootstrap._run(dict(env))
                category = "entry-output";print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        finally:
            sys.meta_path.remove(loader)
        return
    except Exception as failure:
        # Only an exact trusted private bootstrap exception may supply a
        # category; never include raw exception text or environment values.
        category = _failure_category(category,bootstrap,failure)
    del env
    raise _EntryFailure(category) from None


if __name__ == "__main__":
    try:
        _need(len(sys.argv) == 2)
        _main(sys.argv[1], dict(os.environ))
    except _EntryFailure as refused:
        sys.exit(_FAILURE + " Stage: " + refused.stage + ".")
    except Exception:
        sys.exit(_FAILURE + " Stage: entry-context.")
