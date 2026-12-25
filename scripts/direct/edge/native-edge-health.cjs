'use strict';

// Read-only native host inventory. Run under the already dedicated Edge
// account, not under the GitHub runner account. No image pull, mount, session
// file access, secret inspection, process start, write or provider call.
const {execFile} = require('node:child_process');
const {promisify} = require('node:util');
const fs = require('node:fs/promises');
const os = require('node:os');
const runFile = promisify(execFile);
function need(value) {
  if (!value) throw new Error('Native Edge read-only host inventory is unavailable.');
}
async function localPodman(args) {
  const r = await runFile('podman',['--remote=false',...args],{timeout:10000,maxBuffer:512*1024,
    env:{PATH:process.env.PATH,HOME:process.env.HOME,XDG_RUNTIME_DIR:process.env.XDG_RUNTIME_DIR},
    encoding:'utf8'});
  return r.stdout.trim();
}
async function inspectHost(stage, deps={}) {
  need(['TEST','PROD'].includes(stage));
  const local = deps.local || {platform:process.platform, arch:process.arch, uid:process.getuid?.(),
    freeMemory:os.freemem(),home:os.homedir()};
  need(local.platform==='linux' && local.arch==='x64' && Number.isInteger(local.uid) && local.uid>0);
  const podman = deps.podman || localPodman;
  const disk = deps.statfs || fs.statfs;
  const engine = await podman(['info','--format','{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}']);
  need(engine==='true linux amd64');
  const root = await podman(['info','--format','{{.Store.GraphRoot}}']);
  need(typeof root==='string' && root.startsWith('/') && root.length<4096 && !root.includes('\n'));
  // Observe the actual own Podman graph filesystem, never guess that home and
  // graph storage are colocated. Do not output a local path or account name.
  const storage = await disk(root,{bigint:true});
  const freeBytes = Number(storage.bavail*storage.bsize);
  need(Number.isSafeInteger(freeBytes) && freeBytes>=0 && Number.isSafeInteger(local.freeMemory) && local.freeMemory>=0);
  const names = new Set();
  let ownPods = 0;
  let runningPods = 0;
  let unknownPods = 0;
  let additionalPods = 0;
  const prefix='intelliman-edge-'+stage.toLowerCase();
  const pods=JSON.parse(await podman(['pod','ps','--format','json']));
  need(Array.isArray(pods) && pods.length<=200);
  for(const p of pods) {
    const name=p.Name ?? p.name;
    const state=p.Status ?? p.status;
    need(typeof name==='string' && !names.has(name) && typeof state==='string');
    names.add(name);
    // Fixed existing legacy pod or separately owned opaque profiles.
    // A different-stage or otherwise unknown pod is only an aggregate.
    if(name!==prefix && !new RegExp('^'+prefix+'-p-[a-f0-9]{64}$').test(name)) {
      additionalPods++;continue;
    }
    ownPods++;
    switch(state.toLowerCase()) {
      case 'running':runningPods++;break;
      case 'stopped':case 'created':case 'exited':break;
      default:unknownPods++;
    }
  }
  return {environment:stage,engineVerified:true,graphFreeBytes:freeBytes,memoryFreeBytes:local.freeMemory,
    observedOwnPods:ownPods,observedRunningPods:runningPods,unconfirmedOwnPods:unknownPods,additionalPodCount:additionalPods,
    readOnly:true,allOwnedPodsStopped:runningPods===0 && unknownPods===0,providerContact:false,mutations:0};
}
if(require.main===module) {
  inspectHost(process.argv[2]).then(value=>console.log(JSON.stringify(value))).catch(()=>{
    process.stderr.write('Native Edge health readback unconfirmed.\\n');process.exitCode=1;
  });
}
module.exports = {inspectHost};
