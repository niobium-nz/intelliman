// IM-102 F03/F04. Only the disposable local volume or the dedicated synthetic TEST share.
// No account, session startup, sockets, service credentials or real auth material.
const assert = require('node:assert/strict');
const {randomUUID} = require('node:crypto');
const fs = require('node:fs');
const {join} = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');

const root = '/tmp/intelliman-auth-lab';
const volume = join(root, 'noweb');
const directory = join(volume, 'default');
const file = join(directory, 'creds.json');
const shared = process.env.INTELLIMAN_FILES_PHASE;
const phase = shared || process.argv[2];
const run = process.env.INTELLIMAN_STORAGE_FIXTURE;
const share = '/mnt/synthetic';
const factoryPath = '/app/dist/core/engines/noweb/NowebAuthFactoryCore';
const record = revision => ({registered: false, fixture: run, revision});
const value = revision => Buffer.from('synthetic-' + revision);
const read = path => JSON.parse(fs.readFileSync(path, 'utf8'));

// Azure Files experiment only. A crash leaves a claim. Never steal or expire one.
function claim(path) {
    try {
        fs.mkdirSync(path);
    } catch (error) {
        if (error.code === 'EEXIST') return null;
        throw error;
    }
    const token = randomUUID();
    const witness = join(path, token);
    fs.writeFileSync(witness, token, {flag: 'wx'});
    return () => {
        assert.equal(fs.readFileSync(witness, 'utf8'), token);
        fs.unlinkSync(witness);
        fs.rmdirSync(path);
    };
}

async function waitFor(check) {
    const end = Date.now() + 180000;
    while (!check()) {
        assert.ok(Date.now() < end);
        await delay(500);
    }
}

// Independent jobs must observe each other on the same share.
async function contend() {
    const marker = name => join(share, run + '.' + name);
    const signal = name => fs.writeFileSync(marker(name), run, {flag: 'wx'});
    const wait = name => waitFor(() => {
        try {
            return fs.readFileSync(marker(name), 'utf8') === run;
        } catch (error) {
            if (error.code !== 'ENOENT') throw error;
            return false;
        }
    });
    const path = marker('claim');
    if (phase === 'owner') {
        const release = claim(path);
        assert.ok(release);
        signal('held');
        await wait('refused');
        release();
        signal('released');
        await wait('acquired');
    } else {
        await wait('held');
        assert.equal(claim(path), null);
        signal('refused');
        await wait('released');
        const release = claim(path);
        assert.ok(release);
        release();
        signal('acquired');
    }
    return 'OK';
}

async function exercise(auth, revision) {
    assert.deepEqual(auth.state.creds, record(revision));
    if (phase !== 'seed') {
        const keys = await auth.state.keys.get('session', ['fixture', 'retired']);
        assert.deepEqual(keys.fixture, value(revision));
        assert.deepEqual(keys.retired, revision === 1 ? value(0) : null);
    }

    if (phase === 'readonly') {
        auth.state.creds.revision = 99;
        await assert.rejects(auth.saveCreds(), {code: 'EROFS'});
        await assert.rejects(auth.state.keys.set({session: {fixture: value(99)}}), {code: 'EROFS'});
        assert.deepEqual(read(file), record(1));
        // Some storage implementations acknowledge a failed removal. Verify the readback.
        let acknowledged = true;
        try {
            await auth.state.keys.set({session: {retired: null}});
        } catch (error) {
            assert.equal(error.code, 'EROFS');
            acknowledged = false;
        }
        assert.deepEqual((await auth.state.keys.get('session', ['retired'])).retired, value(0));
        return acknowledged ? 'REMOVAL_UNCONFIRMED' : 'OK';
    }
    if (phase === 'verify') return 'OK';

    // The extra open-handle stress test is specific to the offline POSIX experiment.
    const old = shared ? null : fs.openSync(file, 'r');
    try {
        auth.state.creds.revision = revision + 1;
        await auth.saveCreds();
        if (old !== null) assert.deepEqual(read(old), record(revision));
        assert.deepEqual(read(file), record(revision + 1));
    } finally {
        if (old !== null) fs.closeSync(old);
    }
    await auth.state.keys.set({session: {fixture: value(revision + 1), retired: revision ? null : value(0)}});
    return 'OK';
}

async function checkRepair(factory, store) {
    // Keep the test entirely separate from the file used in the positive checks.
    const marker = randomUUID();
    const path = store.getSessionDirectory('synthetic-repair');
    fs.mkdirSync(path);
    fs.writeFileSync(join(path, 'creds.json'), JSON.stringify({fixture: marker}) + 'trailing', {flag: 'wx'});
    const original = console.error;
    let included = false;
    console.error = (...args) => { included ||= args.some(arg => typeof arg === 'string' && arg.includes(marker)); };
    try {
        const repaired = await factory.buildAuth(store, 'synthetic-repair');
        assert.equal(repaired.state.creds.fixture, marker);
        await repaired.close();
    } finally {
        console.error = original;
    }
    return included;
}

async function main() {
    const stages = {seed: 0, readonly: 1, update: 1, verify: 2};
    assert.match(run, /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/);
    assert.equal(process.version, 'v24.22.3');
    if (shared) {
        assert.ok(['seed', 'update', 'verify', 'owner', 'peer'].includes(phase));
        fs.mkdirSync(root);
        assert.notEqual(fs.statSync(root).dev, fs.statSync(share).dev);
        if (phase === 'owner' || phase === 'peer') return contend();
        // Seed exits with this separate synthetic claim still present. Fresh processes must refuse it.
        const orphan = join(share, run + '.abandoned');
        if (phase === 'seed') assert.ok(claim(orphan));
        else assert.equal(claim(orphan), null);
        const isolated = join(share, run);
        if (phase === 'seed') fs.mkdirSync(isolated);
        assert.ok(fs.lstatSync(isolated).isDirectory());
        fs.symlinkSync(isolated, volume);
    }
    assert.ok(Object.hasOwn(stages, phase));
    assert.ok(!fs.existsSync(join(root, 'metadata')));
    if (phase === 'seed') {
        assert.deepEqual(fs.readdirSync(volume), []);
        fs.mkdirSync(directory);
        fs.writeFileSync(file, JSON.stringify(record(0)), {flag: 'wx'});
    }
    assert.deepEqual(read(file), record(stages[phase]));

    process.env.WAHA_LOCAL_STORE_BASE_DIR = root;
    await require('/app/dist/vendor/esm').loadESMModules();
    const {LocalStoreCore} = require('/app/dist/core/storage/LocalStoreCore');
    const {NowebAuthFactoryCore} = require(factoryPath);
    const factory = new NowebAuthFactoryCore();
    const store = new LocalStoreCore('metadata', 'noweb');
    assert.equal(store.getSessionDirectory('default'), directory);
    const {LocalSessionConfigRepository} = require('/app/dist/core/storage/LocalSessionConfigRepository');
    const configs = new LocalSessionConfigRepository(store);
    const config = revision => ({metadata: {run, revision}, noweb: {store: {enabled: false}}});
    const revision = stages[phase];
    assert.deepEqual(await configs.getConfig('default'), revision ? config(revision) : null);
    const auth = await factory.buildAuth(store, 'default');
    try {
        // Opening an idle SQLite database alone need not create its WAL and shared-memory files.
        await store.getWAHADatabase().raw('CREATE TABLE intelliman_storage_fixture (id INTEGER PRIMARY KEY)');
        for (const suffix of ['', '-shm', '-wal']) {
            assert.ok(fs.existsSync(join(root, 'metadata', 'waha.sqlite3' + suffix)));
        }
        const result = await exercise(auth, revision);
        if (phase === 'seed' || phase === 'update') {
            await configs.saveConfig('default', config(revision + 1));
            assert.deepEqual(await configs.getConfig('default'), config(revision + 1));
        }
        const expected = ['.waha.session.config.json', 'creds.json', 'session-fixture.json'];
        if (phase === 'seed' || phase === 'readonly') expected.push('session-retired.json');
        assert.deepEqual(fs.readdirSync(directory).sort(), expected);
        const logged = !shared && phase === 'update' && await checkRepair(factory, store);
        assert.ok(!fs.readdirSync(volume, {recursive: true}).some(path => /sqlite|-(wal|shm)$/i.test(path)));
        return logged ? 'REPAIR_INCLUDES_CONTENT' : result;
    } finally {
        await auth.close();
        await store.close();
    }
}

// Report only a fixed outcome. Assertion details or vendor exceptions can contain file contents.
main().then(result => console.log(result)).catch(() => process.exit(1));
