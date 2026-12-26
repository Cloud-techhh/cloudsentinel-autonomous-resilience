"""One-shot regional inventory. No credentials, pod specs or function environments persisted."""
import json
import subprocess
from botocore.exceptions import BotoCoreError, ClientError
from .dependencies import Graph, map_database, map_workload, map_database_clients

ACCOUNT="000000000000"
REGION="ap-south-1"
CLUSTER="cloudsentinel-dev"
APP="cloudsentinel-test-workload"
BASE=CLUSTER+"-recovery"
CONTEXT=f"arn:aws:eks:{REGION}:{ACCOUNT}:cluster/{CLUSTER}"


def kube(*args):
    return json.loads(subprocess.check_output(["kubectl","--context",CONTEXT,"-n","default",
        "get",*args,"-o","json","--request-timeout=10s"],timeout=20))


def inventory(session):
    if session.region_name!=REGION or session.client("sts").get_caller_identity()["Arn"]!=f"arn:aws:iam::{ACCOUNT}:user/cloudsentinel-admin":
        raise ValueError("unexpected account, region or principal")
    g=Graph()
    def collect(label,fn):
        try:
            fn()
        except (ClientError,BotoCoreError,subprocess.SubprocessError,KeyError,ValueError,OSError) as exc:
            g.gaps.append(label+": "+type(exc).__name__)
    eks=session.client("eks").describe_cluster(name=CLUSTER)["cluster"]["resourcesVpcConfig"]
    vpc=eks["vpcId"]
    cluster="eks:"+CLUSTER
    g.link(cluster,"vpc:"+vpc,"eks:DescribeCluster/resourcesVpcConfig.vpcId")
    ec2=session.client("ec2")
    instances={}
    endpoints={}
    def pages(client,operation,field,**kwargs):
        for page in client.get_paginator(operation).paginate(**kwargs):
            yield from page[field]
    def network():
        filters=[dict(Name="vpc-id",Values=[vpc])]
        for subnet in pages(ec2,"describe_subnets","Subnets",Filters=filters):
            sid=subnet["SubnetId"]
            g.link("subnet:"+sid,"vpc:"+vpc,"ec2:DescribeSubnets/"+sid+"/VpcId")
            g.link("subnet:"+sid,"az:"+subnet["AvailabilityZone"],"ec2:DescribeSubnets/"+sid+"/AvailabilityZone")
            g.node("az:"+subnet["AvailabilityZone"],singleton="Single availability zone")
            if sid in eks["subnetIds"]:
                g.link(cluster,"subnet:"+sid,"eks:DescribeCluster/resourcesVpcConfig.subnetIds",group="control-subnets")
        for rt in pages(ec2,"describe_route_tables","RouteTables",Filters=filters):
            for route in rt["Routes"]:
                if route.get("DestinationCidrBlock")!="0.0.0.0/0" or route.get("State")!="active":
                    continue
                target=route.get("NatGatewayId") or route.get("GatewayId")
                if not target:
                    continue
                ref="ec2:DescribeRouteTables/"+rt["RouteTableId"]+"/default"
                for a in rt["Associations"]:
                    if "SubnetId" in a:
                        sid=a["SubnetId"]
                        egress=g.node("egress:"+sid,boundary=True)
                        g.link(egress,"gateway:"+target,ref)
                        g.link("subnet:"+sid,egress,ref,context=True)
        for nat in pages(ec2,"describe_nat_gateways","NatGateways",Filter=filters):
            if nat["State"]=="available":
                key=g.node("gateway:"+nat["NatGatewayId"],singleton="Single NAT route for subnet egress")
                g.link(key,"subnet:"+nat["SubnetId"],"ec2:DescribeNatGateways/"+nat["NatGatewayId"])
                g.link(key,"egress:"+nat["SubnetId"],"ec2:DescribeNatGateways/"+nat["NatGatewayId"]+"/public route")
    def hosts():
        for reservation in pages(ec2,"describe_instances","Reservations",Filters=[
                dict(Name="vpc-id",Values=[vpc]),dict(Name="instance-state-name",Values=["running"])]):
            for i in reservation["Instances"]:
                instances[i["PrivateIpAddress"]]=i
    def databases():
        for db in pages(session.client("rds"),"describe_db_instances","DBInstances"):
            map_database(g,db,vpc)
            resource="rds:"+db["DBInstanceIdentifier"]
            address=db.get("Endpoint",{}).get("Address")
            if resource in g.nodes and address:
                endpoints[address]=resource
    def workload():
        dep=kube("deployment",APP)
        workload_id=map_workload(g,dep,kube("service",APP),
                     kube("pods","-l","app.kubernetes.io/name="+APP)["items"],cluster,instances)
        for container in dep["spec"]["template"]["spec"]["containers"]:
            variables={env["name"]:env.get("value") for env in container.get("env",[])}
            map_database_clients(g,endpoints,workload_id,variables)
    def workflow():
        events=session.client("events")
        rule=events.describe_rule(Name=BASE,EventBusName=BASE)
        if rule["State"]!="ENABLED":
            raise ValueError("disabled rule")
        for target in events.list_targets_by_rule(Rule=BASE,EventBusName=BASE)["Targets"]:
            machine=target["Arn"]
            if machine!=f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:{BASE}":
                continue
            g.node("bus:"+BASE,boundary=True)
            g.link("bus:"+BASE,"rule:"+BASE,"events:DescribeRule/"+BASE)
            g.link("rule:"+BASE,"workflow:"+BASE,"events:ListTargetsByRule/"+target["Id"])
            definition=session.client("stepfunctions").describe_state_machine(stateMachineArn=machine)["definition"]
            for label,state in json.loads(definition)["States"].items():
                fn=state.get("Parameters",{}).get("FunctionName")
                if fn:
                    g.link("workflow:"+BASE,"lambda:"+fn.split(":")[-1],"states:DescribeStateMachine/"+label,
                           context=label=="TriggerAIAnalysis")
    def function(suffix):
        name=BASE+"-"+suffix
        cfg=session.client("lambda").get_function_configuration(FunctionName=name)
        g.node("lambda:"+name,timeoutMs=cfg["Timeout"]*1000)
        map_database_clients(g,endpoints,"lambda:"+name,cfg["Environment"]["Variables"])
        for key,value in cfg["Environment"]["Variables"].items():
            if key in ("HISTORY","CONTROLS","CLAIMS","REPORTS") and value.startswith(BASE+"-"):
                if suffix=="control" and key=="HISTORY":
                    continue
                table=session.client("dynamodb").describe_table(TableName=value)["Table"]
                if suffix=="advisor" and key=="CLAIMS":
                    for index in table.get("GlobalSecondaryIndexes",[]):
                        if index["IndexName"]=="prior-results":
                            g.link("lambda:"+name,"index:prior-results","advisor:claims.query/IndexName")
                            g.link("index:prior-results","table:"+value,"dynamodb:DescribeTable/GlobalSecondaryIndexes")
                g.link("lambda:"+name,"table:"+value,"lambda:GetFunctionConfiguration/"+name+"/"+key)
    def api():
        client=session.client("apigatewayv2")
        for a in pages(client,"get_apis","Items"):
            if a["Name"]==BASE:
                for integration in client.get_integrations(ApiId=a["ApiId"])["Items"]:
                    if BASE+"-control" in integration["IntegrationUri"]:
                        g.node("api:"+BASE,boundary=True)
                        g.link("api:"+BASE,"lambda:"+BASE+"-control","apigateway:GetIntegrations/"+integration["IntegrationId"])
    for label,fn in [("network",network),("instances",hosts),("RDS",databases),
                     ("Kubernetes",workload),("routing",workflow),("API",api)]:
        collect(label,fn)
    for suffix in ("worker","advisor","control"):
        collect(suffix,lambda:function(suffix))
    return g
