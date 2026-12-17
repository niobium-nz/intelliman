// IM-102 #8 and IM-103 #9. AppHost supplies the mode by including only the required modules.
'use strict';
module.exports = function createQueueAccess(run, directApproval, directConsent, queueConsumer = null) {
    if (!directApproval.guid(run)) throw Error('Expected a queue run.');
    const direct = queueConsumer !== null;
    async function linked(root) {
        try {
            const file = await require('node:fs/promises').lstat(root+'/noweb/default/creds.json');
            return file.isFile() && file.size > 0;
        } catch {
            return false;
        }
    }
    async function permitted(root) {
        if (!await linked(root)) return false;
        if (direct) {
            try {
                // Presence, completed write and age only. The sender checks both HMACs
                // against a fresh group inventory after WAHA reports WORKING.
                await directConsent.readConsent(root,run);
            } catch {
                return false;
            }
        }
        return true;
    }
    function connect(settings) {
        if (!direct) {
            const issue = directConsent.createConsent({...settings,run});
            return (operation, body, signal) => routes.includes('/api/intelliman/'+operation)
                ? issue(operation.slice('queue-'.length),body,signal) : false;
        }
        return (operation,body,signal) => queueConsumer(settings,run,operation,body,signal);
    }
    const routes = direct ? ['/api/intelliman/direct'] :
        ['/api/intelliman/queue-preview','/api/intelliman/queue-authorize'];
    return {connect,linked,permitted,routes,run};
};
