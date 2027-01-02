"""Private historical checkout status verification; never normalize dirty bytes."""
import os
from pathlib import Path
import re
import stat

from onboarding_vendor_provenance import git_digest

_FAILURE = "Historical checkout status is unconfirmed."
_MAX_PATHS = 128
_MAX_FILE = 128 * 1024
_MAX_TOTAL = 8 * 1024 * 1024
_STATUS = ("-c", "core.fsmonitor=false", "status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored=matching")


class CheckoutStatusError(ValueError):
    pass


def _require(value):
    if not value:
        raise CheckoutStatusError(_FAILURE)


def _directory(info):
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o022)
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode)


def _epoch(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _path(value):
    _require(type(value) is str and 0 < len(value) <= 512)
    parts = value.split("/")
    _require(len(parts) >= 2 and parts[0] in ("src", "tests") and parts[-1].endswith(".cs")
             and all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) and part not in (".", "..") for part in parts))
    return parts


def _source_bytes(root, name):
    """Hold an ordinary, owner-controlled directory chain and exact file epoch."""
    parts = _path(name)
    root = Path(root)
    _require(root.is_absolute() and root.resolve(strict=True) == root)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directories = []
    try:
        fd = os.open(root, flags)
        try:
            identity = _directory(os.fstat(fd))
        except Exception:
            os.close(fd);raise
        directories.append((fd, None, identity))
        _require(directories[0][2] == _directory(root.lstat()))
        for part in parts[:-1]:
            parent = fd
            fd = os.open(part, flags, dir_fd=parent)
            try:
                identity = _directory(os.fstat(fd))
            except Exception:
                os.close(fd);raise
            directories.append((fd, part, identity))
            _require(directories[-1][2] == _directory(os.stat(part, dir_fd=parent, follow_symlinks=False)))
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        try:
            before = os.fstat(file_fd)
            _require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid() and before.st_nlink == 1
                     and stat.S_IMODE(before.st_mode) in (0o644,0o600) and 0 < before.st_size <= _MAX_FILE)
            raw = bytearray()
            while len(raw) < before.st_size:
                block = os.read(file_fd, min(65536, before.st_size - len(raw)))
                _require(bool(block)); raw.extend(block)
            _require(os.read(file_fd, 1) == b"" and _epoch(before) == _epoch(os.fstat(file_fd))
                     == _epoch(os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)))
        finally:
            os.close(file_fd)
        for index, (held, part, identity) in enumerate(directories):
            _require(_directory(os.fstat(held)) == identity)
            observed = root.lstat() if index == 0 else os.stat(part, dir_fd=directories[index-1][0], follow_symlinks=False)
            _require(_directory(observed) == identity)
        return bytes(raw)
    finally:
        for held, _, _ in reversed(directories):
            os.close(held)


def _rows(data, pattern, paths):
    fields = data.split(b"\0")
    _require(fields[-1] == b"" and len(fields) == len(paths) + 1)
    result = {}
    for field in fields[:-1]:
        match = re.fullmatch(pattern, field)
        _require(match is not None)
        name = match[2].decode("ascii")
        _require(name in paths and name not in result)
        result[name] = match[1].decode("ascii")
    return result


def _verify(root, source, run):
    _require(type(source) is str and re.fullmatch(r"[a-f0-9]{40}", source) and callable(run))
    # The full ordinary status inventory remains authoritative for all other paths.
    # Index flags cannot conceal files; nonempty results must consist solely of
    # exact working-tree-only false positives, not staged or untracked rows.
    def local_configuration_unoverridden():
        # A disabled filemode check can make an actual tracked executable-bit
        # change disappear from the ordinary status, including its empty branch.
        # Require one exact native Linux value at every local configuration fence.
        _require(run("config","--local","--no-includes","--get-all","core.filemode") == b"true\n")
        _require(not os.path.lexists(Path(root)/".git/info/attributes"))
        names = run("config","--local","--no-includes","--null","--name-only","--list").decode("ascii").split("\0")
        _require(names[-1] == "" and all(name and len(name) <= 512 and not name.casefold().startswith(("include","filter.","diff.","url."))
                 and name.casefold() not in ("core.attributesfile","core.ignorestat","core.worktree","core.fsmonitor",
                   "extensions.partialclone","extensions.worktreeconfig","core.sparsecheckoutcone")
                 and not name.casefold().endswith((".promisor",".partialclonefilter",".extraheader")) for name in names[:-1]))
    def index_flags():
        rows = run("ls-files", "-v", "-z").split(b"\0")
        _require(rows[-1] == b"" and bool(rows[:-1]) and all(row.startswith(b"H ") for row in rows[:-1]))
        return rows
    local_configuration_unoverridden()
    flags = index_flags()
    current = run(*_STATUS)
    if current == b"":
        local_configuration_unoverridden()
        _require(run(*_STATUS) == current and index_flags() == flags)
        return
    fields = current.split(b"\0")
    _require(fields[-1] == b"" and 0 < len(fields)-1 <= _MAX_PATHS)
    paths = []
    for row in fields[:-1]:
        _require(row.startswith(b" M "))
        name = row[3:].decode("ascii")
        _path(name)
        _require(name not in paths)
        paths.append(name)
    # No local attribute overrides. Only attributes in the original index are
    # considered, with an exact ordinary index and immutable HEAD blob per path.
    tree_args = ("ls-tree", "-r", "-z", source, "--", *paths)
    index_args = ("ls-files", "--stage", "-z", "--", *paths)
    attributes = ("check-attr", "--cached", "-z", "text", "eol", "--", *paths)
    tree = _rows(run(*tree_args), rb"100644 blob ([0-9a-f]{40})\t(.+)", paths)
    index = _rows(run(*index_args), rb"100644 ([0-9a-f]{40}) 0\t(.+)", paths)
    _require(tree == index)
    want = b"".join(name.encode("ascii")+b"\0text\0set\0"+name.encode("ascii")+b"\0eol\0crlf\0" for name in paths)
    _require(run(*attributes) == want)
    original_bytes, originals = 0, {}
    for name in paths:
        original = run("show", source+":"+name)
        current_bytes = _source_bytes(root, name)
        original_bytes += len(original)
        # A tracked original with only CRLF lines can appear modified in Git's
        # normalized index comparison even when the actual checkout bytes are
        # identical to that original. Never compare transformed bytes or allow
        # arbitrary changed .cs content, mode, path or index. Only exact equality.
        _require(0 < len(original) <= _MAX_FILE and original_bytes <= _MAX_TOTAL
                 and b"\r\n" in original and b"\r" not in original.replace(b"\r\n", b"")
                 and b"\n" not in original.replace(b"\r\n", b"")
                 and git_digest(original) == tree[name] and current_bytes == original)
        originals[name] = original
    _require(run(*_STATUS) == current and index_flags() == flags
             and _rows(run(*tree_args), rb"100644 blob ([0-9a-f]{40})\t(.+)", paths) == tree
             and _rows(run(*index_args), rb"100644 ([0-9a-f]{40}) 0\t(.+)", paths) == index
             and run(*attributes) == want)
    local_configuration_unoverridden()
    _require(all(_source_bytes(root,name) == originals[name] for name in paths))


def verify_historical_checkout_status(root, source, run):
    try:
        _verify(root, source, run)
        return
    except Exception:
        pass
    del root, source, run
    raise CheckoutStatusError(_FAILURE) from None
