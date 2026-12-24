#!/usr/bin/env python3
"""Static fixture plan; not actual Azure/KEDA proof."""
import collections,json,pathlib,sys
m=json.loads(pathlib.Path(sys.argv[1]).read_text());r=m["resources"];v=m["variables"]
assert collections.Counter(x["type"] for x in r)=={
"Microsoft.ServiceBus/namespaces/queues":1,"Microsoft.Storage/storageAccounts/tableServices/tables":1,
"Microsoft.Storage/storageAccounts/blobServices/containers":1,"Microsoft.ManagedIdentity/userAssignedIdentities":2,
"Microsoft.Authorization/roleAssignments":6,"Microsoft.App/jobs":1,"Microsoft.App/containerApps":1}
one=lambda typ:next(x for x in r if x["type"]==typ)
q=one("Microsoft.ServiceBus/namespaces/queues");t=one("Microsoft.Storage/storageAccounts/tableServices/tables");c=one("Microsoft.Storage/storageAccounts/blobServices/containers")
assert q["name"]=="[format('{0}/{1}', 'intelliman-sb-test', variables('name'))]"
assert q["properties"]=={"status":"Active","defaultMessageTimeToLive":"PT30M","maxDeliveryCount":3,"lockDuration":"PT1M","deadLetteringOnMessageExpiration":False,"enablePartitioning":False,"requiresSession":False,"requiresDuplicateDetection":False,"maxSizeInMegabytes":1024}
assert t["name"]=="[format('{0}/{1}/{2}', 'intellimanstdtest', 'default', variables('tableName'))]"
assert c["name"]=="[format('{0}/{1}/{2}', 'intellimanstdtest', 'default', variables('name'))]" and c["properties"]=={"publicAccess":"None"}
roles=[x for x in r if x["type"]=="Microsoft.Authorization/roleAssignments"]
assert collections.Counter(x["properties"]["roleDefinitionId"] for x in roles)=={"[variables('senderRole')]":1,"[variables('receiverRole')]":1,"[variables('tableRole')]":2,"[variables('blobRole')]":2}
assert all(x["properties"]["principalType"]=="ServicePrincipal" for x in roles)
for x in roles:
 p=x["properties"];role=p["roleDefinitionId"]
 if role in ("[variables('senderRole')]","[variables('receiverRole')]"):
  assert x["scope"]=="[resourceId('Microsoft.ServiceBus/namespaces/queues', 'intelliman-sb-test', variables('name'))]"
  assert "format('{0}-worker', variables('name'))" in p["principalId"]
 elif role=="[variables('tableRole')]":
  assert x["scope"]=="[resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', 'intellimanstdtest', 'default', variables('tableName'))]"
 else: assert x["scope"]=="[resourceId('Microsoft.Storage/storageAccounts/blobServices/containers', 'intellimanstdtest', 'default', variables('name'))]"
for role in ("[variables('tableRole')]","[variables('blobRole')]"):
 assert {i for i in ("seed","worker") if any(f"format('{{0}}-{i}', variables('name'))" in x["properties"]["principalId"] for x in roles if x["properties"]["roleDefinitionId"]==role)}=={"seed","worker"}
j=one("Microsoft.App/jobs");a=one("Microsoft.App/containerApps")
for o,identity,mode in ((j,"seed","--seed"),(a,"worker","--run")):
 p=o["properties"];assert p["workloadProfileName"]=="Consumption" and "intelliman-aca-test" in p["environmentId"]
 assert len(o["identity"]["userAssignedIdentities"])==1 and f"format('{{0}}-{identity}', variables('name'))" in next(iter(o["identity"]["userAssignedIdentities"]))
 c=p["template"]["containers"];assert len(c)==1 and c[0]["image"]=="[variables('sdkImage')]" and c[0]["resources"]=={"cpu":"[json('1.0')]","memory":"2Gi"} and c[0]["args"][-2]==mode
 assert not c[0].get("env") and not p["template"].get("volumes") and not p["configuration"].get("secrets")
cfg=j["properties"]["configuration"]
assert cfg["triggerType"]=="Manual" and cfg["replicaTimeout"]==450 and cfg["replicaRetryLimit"]==0 and cfg["manualTriggerConfig"]=={"parallelism":1,"replicaCompletionCount":1}
cfg=a["properties"]["configuration"];assert cfg["activeRevisionsMode"]=="Single" and cfg.get("ingress") is None and cfg.get("dapr") is None
scale=a["properties"]["template"]["scale"];assert scale["minReplicas"]==0 and scale["maxReplicas"]==1 and scale["pollingInterval"]==30 and scale["cooldownPeriod"]==300 and len(scale["rules"])==2
rules={x["name"]:x["custom"] for x in scale["rules"]}
assert rules["publication-recovery"]=={"type":"cron","metadata":{"timezone":"Etc/UTC","start":"0 * * * *","end":"15 * * * *","desiredReplicas":"1"}}
assert rules["queue"]["type"]=="azure-servicebus" and rules["queue"]["metadata"]=={"namespace":"intelliman-sb-test","queueName":"[variables('name')]","messageCount":"1"}
assert "format('{0}-worker', variables('name'))" in rules["queue"]["identity"]
assert len(m["outputs"]["cleanupIds"]["value"])==13
assert v["sourceRevision"]=="5a442cf652ed6510fdeaaf47af30f8a9e2ddcd08" and v["frameworkRevision"]=="91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4"
print("PASS static 13-resource seed+app projection, six exact roles, one replica, exact UTC 00–15 cron/queue and explicit cooldown.")
