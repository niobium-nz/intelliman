// IM-110 #16. Run privately on the operator Mac. The plaintext destination goes only to the TEST secret over stdin.
'use strict';
const {spawnSync} = require('node:child_process');
const fs = require('node:fs');
const {createInterface} = require('node:readline/promises');
const {operator} = require('./selection.cjs');

const alias = 'original-test';
const phrase = 'CONFIRM ORIGINAL TEST GROUP';
const unavailable = () => Error('Private TEST destination transfer not confirmed.');

function parse(value) {
    if (typeof value !== 'string' || Buffer.byteLength(value) > 2048) throw unavailable();
    const parsed = JSON.parse(value);
    if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') throw unavailable();
    return parsed;
}

function selectionFile(file) {
    const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
    try {
        const info = fs.fstatSync(fd);
        if (!info.isFile() || info.uid !== process.getuid() || info.nlink !== 1
            || ![0o400, 0o600].includes(info.mode & 0o7777) || info.size < 1 || info.size > 82) throw unavailable();
        const body = Buffer.alloc(83);
        const count = fs.readSync(fd, body);
        if (count !== info.size) throw unavailable();
        return body.subarray(0, count);
    } finally {
        fs.closeSync(fd);
    }
}

function store(value, run = spawnSync) {
    const result = run('gh', ['secret','set','DIRECT_DESTINATION_GROUPS','--repo','niobium-nz/intelliman','--env','test'], {
        input:value, encoding:'utf8', timeout:30000, stdio:['pipe','pipe','pipe'],
        env:{PATH:process.env.PATH, HOME:process.env.HOME, GH_HOST:'github.com',
            GH_PROMPT_DISABLED:'1', GH_NO_UPDATE_NOTIFIER:'1'}
    });
    return result.status === 0 && !result.error && !result.signal;
}

async function transfer({file, show, ask, save}) {
    const session = operator(file, alias, save);
    show('Request for the signed-in TEST operator page', session.request);
    const summary = session.compare(parse(await ask('Paste the preview response')));
    show('Private comparison', summary);
    const confirmed = await ask('On the original TEST phone, check all members, Sender A posting rights, and two controlled admins. Type ' + phrase);
    const decision = session.decide(confirmed === phrase);
    show('One-time decision for the signed-in TEST operator page', decision);
    const envelope = parse(await ask('Paste the sealed response'));
    if (Object.keys(envelope).length !== 1 || typeof envelope.sealedValue !== 'string') throw unavailable();
    await session.consume(envelope.sealedValue);
    show('The verified destination was stored in GitHub TEST. No messages were sent.');
}

async function main(args) {
    if (args.length !== 2 || args[0] !== '--store-test' || process.platform !== 'darwin' ||
        !process.stdin.isTTY || !process.stdout.isTTY) throw unavailable();
    const file = selectionFile(args[1]);
    const cli = createInterface({input:process.stdin, output:process.stdout, terminal:true, historySize:0});
    try {
        await transfer({
            file,
            show:(label, value) => console.log(value === undefined ? label : label + ':\n' + JSON.stringify(value)),
            ask:label => cli.question(label + ': '),
            save:store
        });
    } finally {
        cli.close();
    }
}

if (require.main === module) main(process.argv.slice(2)).catch(() => {
    console.error('Private TEST destination transfer not confirmed. Do not replay an uncertain secret write.');
    process.exitCode = 1;
});

module.exports = {transfer, store, selectionFile};
