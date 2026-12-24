"""Freeze one independently audited, fresh official NuGet package graph.

Input is a disposable source-build proof root with app/framework clean public
Git refs and isolated packages. This is a local preparation tool, not a job
runtime step. Output contains only fixture lock receipts and hashes, no binaries.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from xml.etree import ElementTree

APP_COMMIT="bd8734a3bf7c4b86c67367bb426a2930d9749986"
APP_TREE="7fdd07129a2046e0a50f7c70ea5fd9dd8fa94ea2"
FRAMEWORK_COMMIT="97a5384e5ebee254d0b79418cc7a8bad0aa54234"
FRAMEWORK_TREE="d88e992e1f1c9898330d5f7f718196e9b58668cb"
OFFICIAL="https://api.nuget.org/v3/index.json"


def require(condition,message):
    if not condition:
        raise ValueError(message)


def sha(path,algorithm="sha256"):
    with path.open("rb") as source:
        return hashlib.file_digest(source,algorithm).digest()


def git_id(path, rev):
    return subprocess.check_output(["git","-C",str(path),"rev-parse",rev],text=True).strip()


def freeze(root,fixture,locked_root):
    require(git_id(root/"app","HEAD")==APP_COMMIT and git_id(root/"app","HEAD^{tree}")==APP_TREE,"App source differs.")
    require(git_id(root/"framework","HEAD")==FRAMEWORK_COMMIT and git_id(root/"framework","HEAD^{tree}")==FRAMEWORK_TREE,"Framework source differs.")
    require(not (fixture/"locks").exists(),"Refuse to overwrite an existing fixture lock graph.")
    packages=root/"packages"
    raw_files=sorted(packages.rglob("*.nupkg"))
    require(len(raw_files)>0,"Fresh package root required.")
    installed={}
    raw_receipts={}
    for raw in raw_files:
        relative="./"+raw.relative_to(packages).as_posix()
        require(re.fullmatch(r"\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg",relative),"Unsafe package path.")
        package,version=raw.relative_to(packages).parts[:2]
        require(raw.name==f"{package}.{version}.nupkg","Raw package filename differs.")
        metadata=json.loads((raw.parent/".nupkg.metadata").read_text())
        require(metadata["source"]==OFFICIAL,"Package not fetched from official source.")
        sidecar=Path(str(raw)+".sha512").read_text().strip()
        require(base64.b64encode(sha(raw,"sha512")).decode()==sidecar,"Raw package SHA-512 sidecar differs.")
        require((package,version) not in installed,"Duplicate package version.")
        installed[(package,version)]=metadata["contentHash"]
        raw_receipts[(package,version)]=(sha(raw).hex(),relative,raw.stat().st_size)
    lock_lines=[]
    seen_packages=set()
    for repo in ("app","framework"):
        for asset in sorted((root/repo).rglob("project.assets.json")):
            require(asset.parent.name=="obj","Unexpected assets path.")
            lock=asset.parent.parent/"packages.lock.json"
            require(lock.is_file(),"Project restore lock missing.")
            data=json.loads(lock.read_text())
            for framework_set in data["dependencies"].values():
                for name,info in framework_set.items():
                    if info.get("type")=="Project": continue
                    if "contentHash" not in info: continue
                    pair=(name.lower(),info["resolved"].lower())
                    require(installed.get(pair)==info["contentHash"],f"NuGet lock content hash differs: {pair}.")
                    seen_packages.add(pair)
            relative=Path("locks")/repo/lock.relative_to(root/repo)
            destination=fixture/relative
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(lock,destination)
            lock_lines.append(f"{sha(destination).hex()}  {relative.as_posix()}\n")
    require(len(lock_lines)>0 and seen_packages,"No evaluated graph locks.")
    # Force evaluation may retrieve versions the resolved lock graph never
    # uses. Include only the exact lock node union plus its explicit test MSBuild
    # SDK resolver, rather than incidental version candidates from evaluation.
    project=ElementTree.parse(root/"app/tests/Intelliman.Server.Tests/Intelliman.Server.Tests.csproj")
    sdk=project.getroot().attrib["Sdk"].split("/")
    require(sdk==["MSTest.Sdk","4.5.3"],"Unexpected package SDK resolver.")
    resolved=seen_packages|{(sdk[0].lower(),sdk[1].lower())}
    require(resolved <= set(installed),"Missing resolved package raw bytes.")
    require(git_id(locked_root/"app","HEAD")==APP_COMMIT and git_id(locked_root/"framework","HEAD")==FRAMEWORK_COMMIT,
            "Independent locked proof source differs.")
    actual={}
    for raw in (locked_root/"packages").rglob("*.nupkg"):
        name,version=raw.relative_to(locked_root/"packages").parts[:2]
        actual[(name,version)]=sha(raw).hex()
    require(set(actual)==resolved,"Independent locked unpacked package set differs from exact lock+SDK union.")
    require(all(actual[pair]==raw_receipts[pair][0] for pair in resolved),"Independent locked raw bytes differ.")
    for line in lock_lines:
        digest,relative=line.strip().split("  ",1)
        require(sha(locked_root/relative.removeprefix("locks/")).hex()==digest,"Independent lock bytes differ.")
    raw_lines=[f"{digest}  {relative}\n" for digest,relative,size in sorted((raw_receipts[pair] for pair in resolved),key=lambda row:row[1])]
    raw_bytes=sum(raw_receipts[pair][2] for pair in resolved)
    (fixture/"packages.sha256").write_text("".join(raw_lines))
    (fixture/"locks.sha256").write_text("".join(sorted(lock_lines)))
    receipt={"sdk":"10.0.405","applicationCommit":APP_COMMIT,"applicationTree":APP_TREE,
             "frameworkCommit":FRAMEWORK_COMMIT,"frameworkTree":FRAMEWORK_TREE,
             "packageCount":len(resolved),"packageBytes":raw_bytes,"lockCount":len(lock_lines),
             "evaluatedCandidateCount":len(raw_files),"unusedEvaluationCandidates":len(raw_files)-len(resolved),
             "packagesSha256":sha(fixture/"packages.sha256").hex(),"locksSha256":sha(fixture/"locks.sha256").hex(),
             "restoreBuildSha256":sha(fixture/"restore-build.sh").hex(),
             "downloaderSha256":sha(fixture/"downloader.sha256").hex()}
    (fixture/"runner-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    return receipt


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("fixture",type=Path)
    parser.add_argument("--locked-root",type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(freeze(args.root.resolve(),args.fixture.resolve(),args.locked_root.resolve()),indent=2))
