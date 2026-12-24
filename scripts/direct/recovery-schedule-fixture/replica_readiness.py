"""Sanitize ACA 2025-07-01 replica status, not configured app spec.

Caller independently validates exact app spec (one user container proof, no
managed Dapr/ingress), exact active revision, replica count and identity.
Readiness/status collections can be pending or show platform entries.
Their count alone is not an unexpected configured user-container proof.
"""
import hashlib

def inspect_replica(replica,revision_id,expected_container='proof'):
    rid=replica.get('id')
    if not isinstance(rid,str) or not rid.lower().startswith((revision_id+'/replicas/').lower()) or not rid.rsplit('/',1)[-1]:
        raise RuntimeError('fixture replica scope differs')
    p=replica.get('properties')
    if p is None:p={}
    if not isinstance(p,dict):raise RuntimeError('invalid replica property shape')
    init=p.get('initContainers')
    if init is not None and not isinstance(init,list):raise RuntimeError('invalid replica init status collection')
    c=p.get('containers')
    if c is not None and not isinstance(c,list):raise RuntimeError('invalid replica container status collection')
    view={'idSha256':hashlib.sha256(rid.encode()).hexdigest(),'createdTimePresent':isinstance(p.get('createdTime'),str),
          'containerCount':None if c is None else len(c),'initStatusCount':None if init is None else len(init),
          'expectedNameCount':0,'unknownEntryCount':0,'otherNamedEntryCount':0,
          'expectedNamePresent':False,'restartCount':None,'ready':None,'started':None,'runningState':None,'readiness':'Pending'}
    if not c:
        view['pendingReason']='containers-missing' if c is None else 'containers-empty'
        return view
    expected=[]
    for item in c:
        if item is None:item={}
        if not isinstance(item,dict):raise RuntimeError('invalid replica status item')
        name=item.get('name')
        if name==expected_container:expected.append(item)
        elif name is None or name=='':view['unknownEntryCount']+=1
        elif isinstance(name,str):view['otherNamedEntryCount']+=1
        else:raise RuntimeError('invalid replica status name')
    view['expectedNameCount']=len(expected)
    if len(expected)>1:raise RuntimeError('duplicate expected proof container status')
    if not expected:
        view['pendingReason']='expected-container-status-not-present';return view
    q=expected[0];view['expectedNamePresent']=True
    for field in ('ready','started'):
        value=q.get(field)
        if value is not None and type(value) is not bool:raise RuntimeError('invalid replica boolean readiness field')
        view[field]=value
    count=q.get('restartCount')
    if count is not None and (type(count) is not int or count<0):raise RuntimeError('invalid replica restart count')
    view['restartCount']=count
    # Only established status values, no arbitrary runningStateDetails or
    # container/exec/log endpoints. Unknown status is not readiness evidence.
    state=q.get('runningState')
    view['runningState']=state if state in ('Running','Waiting','Terminated','Unknown','Stopped') else 'Other' if state is not None else None
    if count is not None and view['ready'] is True and view['started'] is not False and view['runningState'] not in ('Terminated','Stopped','Waiting'):
        view['readiness']='Ready';view['pendingReason']=None
    else:view['pendingReason']='readiness-incomplete'
    return view
