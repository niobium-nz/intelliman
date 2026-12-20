// IM-108. Real Linux locks and disposable folders only.
'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {spawnSync} = require('node:child_process');
const fs = require('node:fs/promises');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {claim} = require('./prepare-reader.cjs');

async function fixture(t) {
    const root = await fs.mkdtemp(join(tmpdir(), 'reader-claim-'));
    t.after(() => fs.rm(root, {recursive: true, force: true}));
    return {root, owner: join(root, '.owner')};
}

test('the original descriptor excludes the staged reader until the work ends', async t => {
    const {root, owner} = await fixture(t);
    const probe = () => spawnSync('flock', ['--nonblock', '--conflict-exit-code', '73', owner, 'true']).status;
    await claim(root, async fresh => {
        assert.equal(probe(), 73);
        await fresh();
        assert.equal(probe(), 73);
    });
    assert.equal(probe(), 0);
    let repeated = false;
    await assert.rejects(claim(root, async () => { repeated = true; }));
    assert.equal(repeated, false);
});

test('an externally replaced regular lock cannot authorize another write', async t => {
    const {root, owner} = await fixture(t);
    await assert.rejects(claim(root, async fresh => {
        await fs.unlink(owner);
        await fs.writeFile(owner, 'replacement', {flag: 'wx'});
        await fresh();
        await fs.mkdir(join(root, 'noweb'));
    }), assert.AssertionError);
    assert.deepEqual(await fs.readdir(root), ['.owner']);
    assert.equal(await fs.readFile(owner, 'utf8'), 'replacement');
});

test('partial session state stays untouched before and during the claim', async t => {
    const {root} = await fixture(t);
    const entry = join(root, 'noweb');
    await assert.rejects(claim(root, async fresh => {
        await fs.mkdir(entry);
        await fresh();
    }), assert.AssertionError);
    const credentials = join(entry, 'creds.json');
    await fs.writeFile(credentials, 'synthetic');
    await assert.rejects(claim(root, async () => fs.unlink(credentials)));
    assert.equal(await fs.readFile(credentials, 'utf8'), 'synthetic');
});
