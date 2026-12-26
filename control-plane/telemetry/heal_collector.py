"""Injected read-only Kubernetes client. No kubeconfig loading, AWS calls or mutations."""
from control_plane.audit import AuditHashChain
from control_plane.recovery.assessment import APP, CLUSTER, NS, SCOPE, check, classify, pod_status


def sample(read, now, *, cpu=None, memory=None):
    """read(cluster, namespace, kind, name) returns a JSON document or a labelled list."""
    def get(kind, name=APP):
        result=read(CLUSTER,NS,kind,name)
        if name:
            check(result["metadata"]["namespace"]==NS and result["metadata"]["name"]==name)
        return result

    def owned(item, kind, owners):
        meta=item["metadata"]
        check(meta["namespace"]==NS and meta["labels"]["app.kubernetes.io/name"]==APP)
        ref,=[r for r in meta["ownerReferences"] if r.get("controller")]
        check(ref["kind"]==kind and ref["uid"] in owners)
        return meta["uid"]

    deployment=get("Deployment")
    uid=deployment["metadata"]["uid"]
    generation=deployment["metadata"]["generation"]
    desired=deployment["spec"]["replicas"]
    sets=get("ReplicaSet",None)
    pods=get("Pod",None)
    check(not any(x.get("metadata",{}).get("continue") for x in (sets,pods)))
    rs={owned(r,"Deployment",{uid}) for r in sets["items"]}
    states={}
    for pod in pods["items"]:
        key=owned(pod,"ReplicaSet",rs)
        check(key not in states and not pod["metadata"].get("deletionTimestamp"))
        states[key]=pod_status(pod["status"])
    pdb=get("PodDisruptionBudget")
    budget=(pdb["spec"].get("minAvailable")==1 and
            pdb["spec"]["selector"]==deployment["spec"]["selector"] and
            pdb["status"].get("observedGeneration")==pdb["metadata"]["generation"] and
            pdb["status"].get("expectedPods")==desired and pdb["status"].get("currentHealthy",0)>=1 and
            deployment["status"].get("observedGeneration")==generation and
            deployment["status"].get("updatedReplicas")==desired)
    health=read(CLUSTER,NS,"services/proxy",APP+":80/proxy/ready")
    return dict(at=now,uid=uid,generation=generation,desired=desired,pods=states,
                cpu=cpu,memory=memory,endpoint=health.get("status")=="ready",pdb=budget)


def envelope(samples,now,secret):
    check(len(secret)>=32)
    classify(samples,now)
    return dict(scope=SCOPE,samples=samples,
                signature=AuditHashChain(secret).sign(SCOPE,"observed","collector",samples,None))


def asymmetric_envelope(samples, now, public_der, sign):
    """The collector owns its independent signing callback. Only its public DER is pinned."""
    from control_plane.audit.epoch import encode, kid, message
    classify(samples,now)
    body=dict(scope=SCOPE,samples=samples,collectorId=kid(public_der))
    return dict(body,signature=encode(sign(message("observation",body))))
