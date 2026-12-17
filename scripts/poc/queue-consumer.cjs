// IM-103 #9. Only the cold consumer may reach this one vendor endpoint.
'use strict';
module.exports = (directConsent,directAttempt) => async (settings,run,operation,body,signal) => {
    if (operation !== 'direct') return false;
    try {
        const approval = await directConsent.readConsent(settings.root,run);
        return await directAttempt.attempt({...settings,run,approval,
            submit:(payload,token)=>settings.submit('/api/sendText',payload,token)},body,signal);
    } catch {
        return false;
    }
};
