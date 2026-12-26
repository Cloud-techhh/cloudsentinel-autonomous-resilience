"""Edges point from consumers to dependencies. Alternative groups need one survivor."""
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class Graph:
    nodes: dict = field(default_factory=dict)
    edges: list = field(default_factory=list)
    gaps: list = field(default_factory=list)

    def node(self, name, **facts):
        self.nodes.setdefault(name, {}).update(facts)
        return name

    def link(self, consumer, dependency, evidence, group=None, context=False):
        if not evidence:
            raise ValueError("edge requires evidence")
        edge = dict(consumer=self.node(consumer), dependency=self.node(dependency),
                    evidence=evidence, group=group, context=context)
        if edge not in self.edges:
            self.edges.append(edge)

    def impact(self, *failures):
        if not set(failures) <= self.nodes.keys():
            raise KeyError("unknown dependency")
        groups = defaultdict(set)
        for e in self.edges:
            if not e["context"]:
                groups[e["consumer"], e["group"] or e["dependency"]].add(e["dependency"])
        down = set(failures)
        waves = []
        while True:
            wave = {c for (c,_), deps in groups.items() if deps <= down} - down
            if not wave:
                return waves
            waves.append(sorted(wave))
            down.update(wave)

    def single_points(self):
        findings = {}
        for name, facts in self.nodes.items():
            affected = [n for wave in self.impact(name) for n in wave if self.nodes[n].get("boundary")]
            if facts.get("singleton") and (affected or facts.get("boundary")):
                findings[name] = dict(reason=facts["singleton"], affected=affected)
        return findings


def map_database(g, instance, subnet_vpc):
    network = instance.get("DBSubnetGroup", {})
    if network.get("VpcId") != subnet_vpc or not instance["DBInstanceIdentifier"].startswith("cloudsentinel-"):
        return
    db = g.node("rds:"+instance["DBInstanceIdentifier"],boundary=True)
    ref = "rds:DescribeDBInstances/"+instance["DBInstanceIdentifier"]
    g.link(db,"vpc:"+subnet_vpc,ref+"/DBSubnetGroup.VpcId")
    if instance.get("MultiAZ") is False and not instance.get("DBClusterIdentifier"):
        g.node(db,singleton="Single-AZ database without a cluster failover member")
    for subnet in network.get("Subnets",[]):
        g.link(db,"subnet:"+subnet["SubnetIdentifier"],ref+"/DBSubnetGroup.Subnets",context=True)


def map_workload(g, dep, svc, pods, cluster, instances):
    meta = dep["metadata"]
    name = meta["namespace"]+"/"+meta["name"]
    workload = g.node("deployment:"+name,boundary=True)
    g.link(workload,cluster,"kubectl:get deployment/"+name+" context",context=True)
    labels = dep["spec"]["template"]["metadata"]["labels"]
    selector = svc["spec"].get("selector",{})
    if selector and selector.items() <= labels.items() and svc["metadata"]["namespace"]==meta["namespace"]:
        service = "service:"+meta["namespace"]+"/"+svc["metadata"]["name"]
        g.link(service,workload,"kubectl:get service/"+service+"/spec.selector")
        g.node(service,boundary=True)
    else:
        g.gaps.append("Service selector mismatch")
    ready = 0
    for pod in pods:
        m = pod["metadata"]
        if (m["namespace"]!=meta["namespace"] or m.get("deletionTimestamp") or
                not dep["spec"]["selector"]["matchLabels"].items() <= m["labels"].items() or
                not any(c["type"]=="Ready" and c["status"]=="True" for c in pod["status"].get("conditions",[]))):
            continue
        ready += 1
        p = "pod:"+m["name"]
        ref = "kubectl:get pod/"+m["name"]
        g.link(workload,p,ref+"/labels+Ready",group="replicas")
        node = "node:"+pod["spec"]["nodeName"]
        g.node(node,singleton="One worker hosts all ready replicas")
        g.link(p,node,ref+"/spec.nodeName")
        host = pod["status"].get("hostIP")
        if host in instances:
            i = instances[host]
            g.node(node,instance=i["InstanceId"])
            g.link(node,"subnet:"+i["SubnetId"],"ec2:DescribeInstances/"+i["InstanceId"]+"/hostIP+SubnetId")
        else:
            g.gaps.append("No EC2 placement for "+p)
    g.node(workload,ready=ready,desired=dep["spec"]["replicas"])
    if ready==1:
        g.node(workload,singleton="Only one ready replica")
    if not ready:
        g.gaps.append("No ready workload pods")
    return workload


def map_database_clients(g, endpoints, consumer, variables):
    """Resolve explicit hostnames only. Never store URLs, secrets or environment values."""
    for field in ("DB_HOST","DATABASE_HOST","PGHOST"):
        target=endpoints.get(variables.get(field))
        if target:
            g.link(consumer,target,consumer+"/environment/"+field+" matches rds:Endpoint.Address")
