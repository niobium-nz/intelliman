#!/usr/bin/env python3
"""Static projection only; not a substitute for exact ARM what-if/readback."""
import collections, json, pathlib, sys
m=json.loads(pathlib.Path(sys.argv[1]).read_text())
r=m["resources"]
assert collections.Counter(x["type"] for x in r)=={
 "Microsoft.ServiceBus/namespaces":1,"Microsoft.ServiceBus/namespaces/queues":1,
 "Microsoft.Storage/storageAccounts/tableServices/tables":3,
 "Microsoft.Storage/storageAccounts/blobServices/containers":1,
 "Microsoft.ManagedIdentity/userAssignedIdentities":2,
 "Microsoft.Authorization/roleAssignments":6,"Microsoft.App/jobs":1}
resources=lambda typ:[x for x in r if x["type"]==typ]
bus=resources("Microsoft.ServiceBus/namespaces")[0]
q=resources("Microsoft.ServiceBus/namespaces/queues")[0]
assert bus["name"]=="[variables('fixture')]" and bus["sku"]=={"name":"Basic","tier":"Basic"}
assert bus["properties"]=={"disableLocalAuth":True,"minimumTlsVersion":"1.2","publicNetworkAccess":"Enabled"}
assert q["name"]=="[format('{0}/{1}', variables('fixture'), 'dispatchpostcommand')]"
assert q["properties"]=={"status":"Active","defaultMessageTimeToLive":"PT30M","maxDeliveryCount":3,"lockDuration":"PT1M","deadLetteringOnMessageExpiration":False,"enablePartitioning":False,"requiresSession":False,"requiresDuplicateDetection":False,"maxSizeInMegabytes":1024}
assert {x["name"] for x in resources("Microsoft.Storage/storageAccounts/tableServices/tables")}=={f"[format('{{0}}/{{1}}/{{2}}', 'intellimanstdtest', 'default', variables('{v}'))]" for v in ("pubTable","targetTable","repairTable")}
c=resources("Microsoft.Storage/storageAccounts/blobServices/containers")[0]
assert c["name"]=="[format('{0}/{1}/{2}', 'intellimanstdtest', 'default', variables('fixture'))]" and c["properties"]=={"publicAccess":"None"}
roles=resources("Microsoft.Authorization/roleAssignments")
assert all(x["properties"]["principalType"]=="ServicePrincipal" for x in roles)
assert collections.Counter(x["properties"]["roleDefinitionId"] for x in roles)=={"[variables('senderRole')]":1,"[variables('receiverRole')]":1,"[variables('tableRole')]":3,"[variables('blobRole')]":1}
for x in roles:
 p=x["properties"]; scope=x["scope"]
 role=p["roleDefinitionId"]
 identity="pub" if role=="[variables('senderRole')]" else "worker"
 assert f"format('{{0}}-{identity}', variables('fixture'))" in p["principalId"]
 if role in ("[variables('senderRole')]","[variables('receiverRole')]"): assert scope=="[resourceId('Microsoft.ServiceBus/namespaces/queues', variables('fixture'), 'dispatchpostcommand')]"
 elif role=="[variables('tableRole')]": assert "'intellimanstdtest', 'default'" in scope and "tableServices/tables" in scope and any(f"variables('{v}')" in scope for v in ("pubTable","targetTable","repairTable"))
 else: assert scope=="[resourceId('Microsoft.Storage/storageAccounts/blobServices/containers', 'intellimanstdtest', 'default', variables('fixture'))]"
j=resources("Microsoft.App/jobs")[0]
p=j["properties"]; cfg=p["configuration"]; containers=p["template"]["containers"]
assert p["workloadProfileName"]=="Consumption" and "intelliman-aca-test" in p["environmentId"]
assert cfg["triggerType"]=="Manual" and cfg["replicaTimeout"]==900 and cfg["replicaRetryLimit"]==0 and cfg["manualTriggerConfig"]=={"parallelism":1,"replicaCompletionCount":1}
assert len(containers)==1 and containers[0]["resources"]=={"cpu":"[json('1.0')]","memory":"2Gi"}
assert len(j["identity"]["userAssignedIdentities"])==2 and len(j["dependsOn"])>=6
assert len(m["outputs"]["cleanupIds"]["value"])==15
assert m["variables"]["sourceRevision"]=="6790804c05070c7da7fae2ada3feb44755dbdaf0"
assert m["variables"]["frameworkRevision"]=="91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4"
print("PASS static 15-resource Phase B shape, scoped role and manual execution bounds.")
