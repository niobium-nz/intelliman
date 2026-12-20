// IM-110 (#16), IM-111 (#17). Synthetic only. Never open a file, log a group or install a secret.
'use strict';
const {spawnSync} = require('node:child_process');
const {randomBytes} = require('node:crypto');
const inventory = require('../poc/sender-destinations.cjs');
const {operator, sender} = require('./selection.cjs');

async function fixture() {
    const key = randomBytes(32);
    const grant = randomBytes(32).toString('hex');
    const group = {id:'123-456@g.us', subject:'Synthetic TEST', creation:1711111111, announce:false, participants:[
        {id:'900@lid', phoneNumber:'100@s.whatsapp.net', admin:null},
        {id:'201@lid', admin:'admin'}, {id:'202@lid', admin:'superadmin'}, {id:'203@lid'}
    ]};
    const data = {
        '/api/sessions/default': {name:'default', status:'WORKING'},
        '/api/sessions/default/me': {id:'100@c.us', lid:'900@lid'},
        '/api/default/groups': [group],
        '/api/default/groups/count': {count:1}
    };
    const read = async path => {
        if (!Object.hasOwn(data, path)) throw Error('Unexpected inventory operation.');
        return data[path];
    };
    const [entry] = await inventory.observe(read, key);
    const file = Buffer.from('test-sender-v1.' + entry.binding + '\n');
    const host = {inventory, key, read, authorized:value => value === grant, owned:() => true};
    return {file, group, data, grant, host};
}

async function rehearse(run = spawnSync) {
    const {file, group, grant, host} = await fixture();
    const service = sender(host);
    const {signal} = new AbortController();
    const mac = operator(file, 'test-group', value => {
        if (value !== JSON.stringify({'test-group':group.id})) return false;
        // The environment public key is public metadata. The CLI prints the sealed value into a private pipe.
        const result = run('gh', ['secret', 'set', 'DIRECT_DESTINATION_GROUPS', '--repo', 'niobium-nz/intelliman',
            '--env', 'test', '--no-store'], {
            input:value, encoding:'utf8', timeout:30000, stdio:['pipe','pipe','pipe'],
            env:{...process.env, GH_HOST:'github.com', GH_PROMPT_DISABLED:'1', GH_NO_UPDATE_NOTIFIER:'1'}
        });
        if (result.status !== 0 || result.error || result.signal || !result.stdout) return false;
        const sealed = result.stdout.trim();
        const bytes = Buffer.from(sealed, 'base64');
        return bytes.toString('base64') === sealed && bytes.length === Buffer.byteLength(value) + 48;
    });
    const view = mac.compare(await service.preview(grant, mac.request, signal));
    if (view.name !== group.subject || view.size !== group.participants.length || view.created !== group.creation)
        throw Error('Unexpected synthetic preview.');
    await mac.consume(await service.release(grant, mac.decide(true), signal));
}

if (require.main === module) {
    if (process.argv.length !== 3 || process.argv[2] !== '--github-no-store') {
        console.error('Expected --github-no-store only.');
        process.exitCode = 1;
    } else {
        rehearse().then(() => console.log('Synthetic TEST selection encrypted. No secret stored.'),
            () => { console.error('Synthetic TEST selection rehearsal failed.'); process.exitCode = 1; });
    }
}

module.exports = {fixture, rehearse};
