"""Fixed prospective catalog checkout admission; no caller or network operation.

Only the future independently qualified protected TEST sender role can use
this source seam. A local source match is not native authority.
"""
import os
import re
from pathlib import Path
import stat
import time

import independent_sender_native_caller as native
from checked_release_pin import MAX_RECORD, sender_record
from onboarding_vendor_provenance import git_digest
from poc_operator_checkout_status import verify_historical_checkout_status
from release_freshness import INPUTS

_FAILURE = "Independent protected TEST sender catalog checkout is unconfirmed."
_RELEASE = "scripts/ci/sender-release-test.json"
_MAX_TRACKED_ROWS = 2048
_MAX_TRACKED_FILE = 4*1024*1024
_MAX_TRACKED_BYTES = 64*1024*1024
_STATUS=("-c","core.fsmonitor=false","status","--porcelain=v1","-z","--untracked-files=all","--ignored=matching")
_GIT_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1",
            "GIT_ALLOW_PROTOCOL": "", "GIT_ATTR_NOSYSTEM": "1",
            "GIT_NO_REPLACE_OBJECTS": "1"}


def _require(value):
    if not value:
        raise ValueError(_FAILURE)


def _directory(path):
    value = path.lstat()
    _require(path.is_absolute() and path.resolve(strict=True) == path
             and stat.S_ISDIR(value.st_mode) and value.st_uid == os.geteuid()
             and not value.st_mode & 0o022)
    return value.st_dev, value.st_ino, value.st_uid, value.st_mode


def _file_epoch(path):
    value = path.lstat()
    _require(stat.S_ISREG(value.st_mode) and value.st_uid == os.geteuid()
             and value.st_nlink == 1 and not value.st_mode & 0o022)
    return (value.st_dev, value.st_ino, value.st_uid, value.st_mode, value.st_nlink,
            value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def _raw_tracked(root,path,maximum,mode):
    # The names come only from the exact immutable ordinary tree inventory
    # (or the two fixed selected file paths), never arbitrary caller paths.
    parts=path.split("/")
    _require(type(path) is str and 0<len(path)<=512 and mode in ("100644","100755")
             and all(re.fullmatch(r"[A-Za-z0-9_.-]+",p) and p not in (".","..") for p in parts))
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
    directories=[]
    def identity(value):
        _require(stat.S_ISDIR(value.st_mode) and value.st_uid==os.geteuid() and not value.st_mode&0o022)
        return value.st_dev,value.st_ino,value.st_uid,value.st_mode
    def epoch(value):
        return (value.st_dev,value.st_ino,value.st_uid,value.st_mode,value.st_nlink,value.st_size,value.st_mtime_ns,value.st_ctime_ns)
    try:
        fd=os.open(root,flags)
        try:current=identity(os.fstat(fd))
        except Exception:os.close(fd);raise
        directories.append((fd,None,current));_require(identity(root.lstat())==current)
        for part in parts[:-1]:
            parent=fd;fd=os.open(part,flags,dir_fd=parent)
            try:current=identity(os.fstat(fd))
            except Exception:os.close(fd);raise
            directories.append((fd,part,current))
            _require(identity(os.stat(part,dir_fd=parent,follow_symlinks=False))==current)
        leaf=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
        try:
            before=os.fstat(leaf)
            _require(stat.S_ISREG(before.st_mode) and before.st_uid==os.geteuid() and before.st_nlink==1
                     and stat.S_IMODE(before.st_mode) in ((0o644,0o600) if mode=="100644" else (0o755,0o700))
                     and 0<=before.st_size<=maximum)
            result=bytearray()
            while len(result)<before.st_size:
                piece=os.read(leaf,min(65536,before.st_size-len(result)));_require(bool(piece));result.extend(piece)
            _require(os.read(leaf,1)==b"" and epoch(before)==epoch(os.fstat(leaf))==epoch(os.stat(parts[-1],dir_fd=fd,follow_symlinks=False)))
        finally:os.close(leaf)
        for index,(held,part,current) in enumerate(directories):
            _require(identity(os.fstat(held))==current and identity(root.lstat() if index==0 else os.stat(part,dir_fd=directories[index-1][0],follow_symlinks=False))==current)
        return bytes(result)
    finally:
        for fd,_,_ in reversed(directories):os.close(fd)


def _raw_inventory(root,source,run,check_time):
    # Independently hash every ordinary tracked current file against its
    # immutable original Git blob and exact stage-0 index. A cached clean
    # status can be misleading even after unsafe stat overrides disappear.
    # Bound the complete inventory and reads, only batch Git metadata calls.
    tree=run("ls-tree","-r","-z","--full-tree",source);index=run("ls-files","--stage","-z")
    def parse(value,pattern):
        _require(type(value) is bytes and 0<len(value)<=native._MAX_COMMAND)
        fields=value.split(b"\0");_require(fields[-1]==b"" and 0<len(fields)-1<=_MAX_TRACKED_ROWS)
        rows={}
        for row in fields[:-1]:
            match=re.fullmatch(pattern,row);_require(match is not None)
            mode,blob,name=(p.decode("ascii") for p in match.groups());parts=name.split("/")
            _require(0<len(name)<=512 and name not in rows and all(re.fullmatch(r"[A-Za-z0-9_.-]+",p) and p not in (".","..") for p in parts))
            rows[name]=(mode,blob)
        return rows
    files=parse(tree,rb"(100644|100755) blob ([a-f0-9]{40})\t(.+)")
    _require(files==parse(index,rb"(100644|100755) ([a-f0-9]{40}) 0\t(.+)"))
    status=run(*_STATUS);fields=status.split(b"\0");_require(fields[-1]==b"" and all(row.startswith(b" M ") for row in fields[:-1]))
    changed={row[3:].decode("ascii") for row in fields[:-1]};_require(len(changed)==len(fields)-1 and changed<=set(files))
    csharp=tuple(name for name in files if name.endswith(".cs"))
    _require(changed<=set(csharp) and sum(len(name)+1 for name in csharp)<=native._MAX_COMMAND)
    attributes=b""
    if csharp:
        attributes=run("check-attr","--cached","-z","text","eol","--",*csharp)
        wanted=b"".join(name.encode("ascii")+b"\0text\0set\0"+name.encode("ascii")+b"\0eol\0crlf\0" for name in csharp)
        _require(attributes==wanted)
    total=0;observations=[]
    for name,(mode,original) in files.items():
        check_time();data=_raw_tracked(root,name,_MAX_TRACKED_FILE,mode);total+=len(data);_require(total<=_MAX_TRACKED_BYTES)
        digest=git_digest(data)
        if digest!=original:
            # This is only the exact deterministic normal checkout form of
            # an independently pinned normalized LF C# blob, with original
            # indexed attributes. NO normalization for a reported M path or
            # an original raw CRLF blob; any such working file must be exact.
            _require(name in csharp and name not in changed and b"\r\n" in data
                     and b"\r" not in data.replace(b"\r\n",b"") and b"\n" not in data.replace(b"\r\n",b"")
                     and git_digest(data.replace(b"\r\n",b"\n"))==original)
        observations.append((name,mode,len(data),digest))
    _require(run("ls-tree","-r","-z","--full-tree",source)==tree and run("ls-files","--stage","-z")==index
             and run(*_STATUS)==status and (not csharp or run("check-attr","--cached","-z","text","eol","--",*csharp)==attributes))
    return tuple(observations)


def _local_checkout(root, home, source, workflow_blob_sha, release_bytes, run, check_time=lambda:None):
    """Source-only internal reader contract using one fixed ordinary Git checkout.

    The actual future wrapper must supply its own non-ambient bounded local
    executable. Tests provide a new disposable invented Git checkout only.
    """
    _require(type(root) is type(Path('/')) and type(home) is type(Path('/'))
             and native._hex(source, 40) and native._hex(workflow_blob_sha, 40)
             and type(release_bytes) is bytes and 0 < len(release_bytes) <= MAX_RECORD
             and callable(run) and callable(check_time))
    # Explicit per-command option, even when local config is absent: a
    # pre-existing index untracked-cache extension must not continue to hide
    # untracked/ignored paths. The historical raw-status helper receives this
    # same fixed reader, not a distinct ordinary-status command.
    native_run=run
    def run(*args):
        return native_run("-c","core.untrackedCache=false",*args)
    gitdir = root / ".git"
    dirs = (root, gitdir, gitdir/"objects", gitdir/"objects/info", gitdir/"objects/pack")
    def layout():
        identities = tuple(_directory(path) for path in dirs)
        _require(all(not os.path.lexists(gitdir/path) for path in (
            "shallow", "info/sparse-checkout", "info/grafts", "info/attributes",
            "objects/info/alternates", "objects/info/http-alternates"))
            and not any((gitdir/"objects/pack").glob("*.promisor"))
            and not os.path.lexists(home/".config/git/attributes"))
        return identities, _file_epoch(gitdir/"config"), native._directory(str(home))
    initial = layout()
    def configuration():
        # Closed ordinary Linux checkout keys only, not a denylist. An
        # otherwise harmless-looking stat/cache override (trustctime=false,
        # checkStat=minimal, untrackedCache or feature.manyFiles) can conceal
        # actual modified files from ordinary Git status. The existing
        # normalized C# exception must never conceal other dirty paths.
        required={"core.repositoryformatversion":b"0\n","core.filemode":b"true\n","core.bare":b"false\n"}
        optional={"core.logallrefupdates":b"true\n","core.sparsecheckout":b"false\n",
                  "core.ignorecase":b"false\n","gc.auto":b"0\n"}
        inert={"remote.origin.url","remote.origin.fetch","remote.origin.tagopt","branch.main.remote","branch.main.merge",
               "user.name","user.email"}
        names=run("config","--local","--no-includes","--null","--name-only","--list").decode("ascii").split("\0")
        _require(names[-1]=="" and all(name and len(name)<=512 for name in names[:-1]))
        keys=[name.casefold() for name in names[:-1]]
        _require(len(keys)==len(set(keys)) and set(required)<=set(keys)<=set(required)|set(optional)|inert)
        for key,wanted in (required|optional).items():
            if key in keys:_require(run("config","--local","--no-includes","--get-all",key)==wanted)
        return names
    def root_fence():
        _require(layout() == initial
                 and run("rev-parse", "--show-toplevel") == os.fsencode(root)+b"\n"
                 and run("rev-parse", "--absolute-git-dir") == os.fsencode(gitdir)+b"\n"
                 and run("rev-parse", "HEAD") == source.encode("ascii")+b"\n"
                 and run("rev-parse", "--is-shallow-repository") == b"false\n"
                 and run("for-each-ref", "--format=%(refname)", "refs/replace") == b"")
    names = configuration()
    root_fence()
    verify_historical_checkout_status(root, source, run)
    originals=_raw_inventory(root,source,run,check_time)
    def blob(path, maximum):
        body = run("show",source+":"+path)
        _require(type(body) is bytes and 0 < len(body) <= maximum
                 and run("rev-parse", source+":"+path) == (git_digest(body)+"\n").encode("ascii"))
        return body
    workflow = blob(native._WORKFLOW,65536)
    _require(git_digest(workflow) == workflow_blob_sha and blob(_RELEASE,MAX_RECORD) == release_bytes)
    def selected_raw():
        _require(_raw_tracked(root,native._WORKFLOW,65536,"100644")==workflow and _raw_tracked(root,_RELEASE,MAX_RECORD,"100644")==release_bytes)
    selected_raw()
    record = sender_record(release_bytes,"sender-test")
    _require(record["source"] != source and record["image"].split("@")[1] != "sha256:"+"0"*64
             and record["image_id"] != "sha256:"+"0"*64)
    for ref in (record["source"], source):
        _require(run("cat-file", "-t", ref) == b"commit\n")
    _require(run("merge-base", "--is-ancestor", record["source"], source) == b""
             and run("diff", "--quiet", "--no-ext-diff", "--no-textconv", record["source"], source, "--", *INPUTS) == b"")
    # Recheck the same actual owned layout/config/source and raw ordinary
    # status instead of treating a successful initial Git read as continuity.
    _require(configuration() == names)
    root_fence()
    verify_historical_checkout_status(root, source, run)
    _require(_raw_inventory(root,source,run,check_time)==originals and configuration() == names)
    root_fence()
    selected_raw()
    return record["source"]


def _verify_checkout(source, workflow_blob_sha, release_bytes, isolated_home, deadline):
    """Fixed caller-only local source seam, not a public executable entrypoint."""
    try:
        home=Path(isolated_home)
        env=native._basic_env(isolated_home) | _GIT_ENV
        git=native._trusted_executable(native._GIT)
        def run(*args):
            return native._bounded_command((git,"--no-replace-objects",*args),env,min(deadline,time.monotonic()+30))
        result=_local_checkout(native._ROOT,home,source,workflow_blob_sha,release_bytes,run,lambda:native._remaining(deadline))
        native._remaining(deadline)
        return result
    except Exception:
        pass
    del source, workflow_blob_sha, release_bytes, isolated_home, deadline
    raise ValueError(_FAILURE) from None
