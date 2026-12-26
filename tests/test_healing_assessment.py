import tempfile
import time
import unittest
from unittest.mock import Mock,patch
import boto3
from moto import mock_aws
from control_plane.recovery import assessment as a
from control_plane.recovery.healing import Approval, Healer

COLLECT="a"*40
AUDIT="b"*40


def samples(state="ready",cpu=10):
    return [dict(at=at,uid="deploy",generation=3,desired=2,pods={"one":"ready","two":state},
                 endpoint=True,pdb=True,cpu=cpu,memory=None) for at in (970,985,1000)]


def event(rows):
    return dict(scope=a.SCOPE,samples=rows,
                signature=a.AuditHashChain(COLLECT).sign(a.SCOPE,"observed","collector",rows,None))


class Assess(unittest.TestCase):
    def test_kube(self):
        status=dict(containerStatuses=[dict(state=dict(waiting=dict(reason="CrashLoopBackOff")))])
        self.assertEqual(a.pod_status(status),"crash")
        self.assertEqual(a.pod_status({}),"unready")
        for state,kind in [("crash","CrashLoopBackOff"),("unready","ReadinessFailed")]:
            r=a.classify(samples(state),1000)
            self.assertEqual((r["kind"],r["action"],r["target"]),(kind,"restart-workload","two"))

    def test_no_survivor(self):
        rows=samples("unready")
        for row in rows:
            row["pods"]["one"]="crash"
        result=a.classify(rows,1000)
        self.assertTrue(result["impact"])
        self.assertIsNone(result["action"])

    def test_unstable_or_unsafe(self):
        rows=samples("unready")
        rows[0]["pods"]["two"]="ready"
        self.assertIsNone(a.classify(rows,1000)["action"])
        for field in ("pdb","endpoint"):
            rows=samples("crash")
            rows[-1][field]=False
            self.assertIsNone(a.classify(rows,1000)["action"])

    def test_saturation(self):
        self.assertEqual(a.classify(samples(cpu=91),1000)["action"],"scale-up")
        rows=samples(cpu=None)
        rows[-1]["cpu"]=100
        self.assertIsNone(a.classify(rows,1000)["action"])
        for row in rows:
            row["memory"]=95
        self.assertEqual(a.classify(rows,1000)["saturation"],["memory"])

    def test_deficit(self):
        rows=samples()
        for row in rows:
            del row["pods"]["two"]
        self.assertIsNone(a.classify(rows,1000)["action"])
        for row in rows:
            row["desired"]=1
        self.assertEqual(a.classify(rows,1000)["action"],"recover-replicas")

    def test_invalid(self):
        for change in ({"at":0},{"at":1001},{"generation":4},{"cpu":float("nan")},{"action":"delete"}):
            rows=samples()
            rows[-1].update(change)
            with self.assertRaises(ValueError):
                a.classify(rows,1000)
        for change in ({"scope":"default"},{"signature":"forged"},{"source":"AI"}):
            with self.assertRaises(ValueError):
                a.assess(dict(event(samples()),**change),1000,COLLECT,AUDIT,None)

    @mock_aws
    def test_atomic_audit(self):
        table=boto3.resource("dynamodb",region_name="ap-south-1").create_table(
            TableName="inbox",BillingMode="PAY_PER_REQUEST",KeySchema=[dict(AttributeName="id",KeyType="HASH")],
            AttributeDefinitions=[dict(AttributeName="id",AttributeType="S")])
        rows=samples("crash")
        def submit():
            return a.assess(event(rows),rows[-1]["at"],COLLECT,AUDIT,table)
        first=submit()
        self.assertEqual(submit()["status"],"duplicate")
        head=table.get_item(Key={"id":a.PREFIX+"head"})
        for row in rows:
            row["at"]+=15
        second=submit()
        self.assertEqual(second["status"],"suppressed")
        self.assertEqual(second["previous"],first["signature"])
        with patch.object(table,"get_item",return_value=head):
            self.assertEqual(submit()["status"],"contended")
        self.assertEqual(table.scan()["Count"],3)
        table.update_item(Key={"id":a.PREFIX+"head"},UpdateExpression="SET body = :x",
                          ExpressionAttributeValues={":x":"{}"})
        with self.assertRaises(ValueError):
            submit()


class Act(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client=Mock()
        self.image="repo/test@sha256:"+"a"*64
        self.before=dict(uid="deploy",generation=3,desired=2,endpoint=True,pdbMinimum=1,
                         image="repo/test@sha256:"+"b"*64,pods={"one":{"ready":True},"two":{"ready":False}})
        self.after=dict(self.before,generation=4,image=self.image,pods={"a":{"ready":True},"b":{"ready":True}})
        self.client.observe.side_effect=[self.before,self.after]
        self.runner=Healer(self.client,tmp.name+"/db",lambda _:self.approval,lambda:False,
                           secret=AUDIT,known_good=self.image)

    def execute(self,action="rollback-image",generation=3,image=None):
        self.approval=Approval("i",action,"deploy","reviewer",time.time()+60,generation,image or self.image)
        result=self.runner.execute("i",action)
        self.assertTrue(self.runner.audit.verify_chain(self.runner.store.list_audit("i")))
        return result

    def test_approved_scale(self):
        self.before["pods"]["two"]["ready"]=True
        self.after["pods"]={**self.before["pods"],"third":{"ready":True}}
        self.after.update(desired=3,image=self.before["image"])
        self.assertEqual(self.execute("scale-up"),"passed")
        self.client.scale.assert_called_once_with(self.before,3)

    def test_revert_scale(self):
        self.before["pods"]["two"]["ready"]=True
        self.runner.timeout=0
        self.client.observe.side_effect=[self.before,dict(self.before,desired=3,generation=4),
                                         dict(self.before,generation=5)]
        self.assertEqual(self.execute("scale-up"),"rolled-back")
        self.assertEqual([c.args[1] for c in self.client.scale.call_args_list],[3,2])

    def test_rollback(self):
        self.assertEqual(self.execute(),"passed")
        self.client.rollback_image.assert_called_once_with(self.before,self.image)

    def test_generation(self):
        self.assertEqual(self.execute(generation=1),"blocked")
        self.client.rollback_image.assert_not_called()

    def test_unknown_image(self):
        self.assertEqual(self.execute(image="repo/test:latest"),"blocked")
        self.client.rollback_image.assert_not_called()

    def test_replicas(self):
        self.before["desired"]=1
        del self.before["pods"]["two"]
        self.after["image"]=self.before["image"]
        self.assertEqual(self.execute("recover-replicas"),"passed")
        self.client.scale.assert_called_once_with(self.before,2)

    def test_lost_response(self):
        self.client.rollback_image.side_effect=TimeoutError()
        self.assertEqual(self.execute(),"failed")
        self.assertEqual(self.client.rollback_image.call_count,1)

    def test_competing_controller(self):
        self.after["generation"]=5
        self.assertEqual(self.execute(),"failed")
        self.client.scale.assert_not_called()


class Bridge(unittest.TestCase):
    def setUp(self):
        from control_plane.orchestrator import healing
        from control_plane.orchestrator.recovery import History
        self.h=healing
        self.enterContext(mock_aws())
        self.tmp=self.enterContext(tempfile.TemporaryDirectory())
        db=boto3.resource("dynamodb",region_name="ap-south-1")
        def table(name,keys):
            return db.create_table(TableName=name,BillingMode="PAY_PER_REQUEST",
                KeySchema=[dict(AttributeName=k,KeyType=t) for k,t in zip(keys,["HASH","RANGE"])],
                AttributeDefinitions=[dict(AttributeName=k,AttributeType="S") for k in keys])
        self.inbox=table("inbox",["id"])
        self.history=History(*(table(name,["incidentId","eventTimestamp"]) for name in ("history","claims","controls")))
        self.rows=samples("crash")
        now=int(time.time())
        for row in self.rows:
            row["at"]+=now-1000
        a.assess(event(self.rows),now,COLLECT,AUDIT,self.inbox)
        self.i,binding=healing.propose(self.history,self.inbox,AUDIT,"exec")
        self.ctx={"routeKey":"POST /healing/control","authorizer":{"iam":{"userArn":"reviewer"}}}
        self.data=dict(incidentId=self.i,binding=binding,decision="approved",execution="exec")
        self.client=Mock()
        self.pre=dict(uid="deploy",generation=3,endpoint=True,pdbMinimum=1,desired=2,
                      pods={"one":{"ready":True},"two":{"ready":False}})
        self.post=dict(self.pre,pods={"one":{"ready":True},"new":{"ready":True}})
        self.client.observe.side_effect=[self.pre,self.post]

    def review(self,**changes):
        import json
        self.h.review(self.history,dict(requestContext=self.ctx,body=json.dumps(dict(self.data,**changes))),"reviewer")

    def execute(self):
        return self.h.execute(self.history,self.inbox,AUDIT,"exec",self.i,"reviewer",self.client,self.tmp+"/db")

    def test_signed_handoff(self):
        self.review()
        self.assertEqual(self.execute(),"passed")
        self.assertEqual(self.execute(),"duplicate")
        self.client.evict.assert_called_once()
        import json
        chain=json.loads(self.history.read(self.i,"healing-audit")["chain"])
        self.assertTrue(a.AuditHashChain(AUDIT).verify_chain(chain))

    def test_bad_actor_or_binding(self):
        with self.assertRaises(ValueError):
            self.review(binding="forged")
        self.ctx["authorizer"]["iam"]["userArn"]="unknown"
        with self.assertRaises(ValueError):
            self.review()
        with self.assertRaises(ValueError):
            self.execute()
        self.client.evict.assert_not_called()

    def test_stop(self):
        self.review()
        self.review(decision="stop")
        with self.assertRaises(ValueError):
            self.execute()
        self.client.evict.assert_not_called()

    def test_expiry(self):
        self.review()
        with patch("time.time",return_value=time.time()+35),self.assertRaises(ValueError):
            self.execute()
        self.client.evict.assert_not_called()

    def test_competing(self):
        self.review()
        self.history.claims.put_item(Item=dict(self.h.LOCK,holder="other"))
        self.assertEqual(self.execute(),"busy-or-open")
        self.client.evict.assert_not_called()

    def test_persistent_breaker(self):
        self.review()
        self.history.claims.put_item(Item=dict(self.h.LOCK,failures=2,blockedUntil=int(time.time())+300))
        self.assertEqual(self.execute(),"busy-or-open")
        self.client.evict.assert_not_called()

    def test_live_drift(self):
        self.review()
        self.pre["uid"]="foreign"
        self.assertEqual(self.execute(),"blocked")
        self.client.evict.assert_not_called()


class Collector(unittest.TestCase):
    def test_controller_and_pdb(self):
        from control_plane.telemetry.heal_collector import sample,envelope
        selector={"matchLabels":{"app.kubernetes.io/name":a.APP}}
        meta=dict(namespace=a.NS,name=a.APP,uid="deploy",generation=3)
        def owned(kind,owner,uid):
            return dict(metadata=dict(meta,uid=uid,labels=selector["matchLabels"],
                ownerReferences=[dict(kind=kind,uid=owner,controller=True)]))
        data={"Deployment":dict(metadata=meta,spec=dict(selector=selector,replicas=2),
                                 status=dict(updatedReplicas=2,observedGeneration=3)),
              "PodDisruptionBudget":dict(metadata=meta,spec=dict(selector=selector,minAvailable=1),
                  status=dict(expectedPods=2,currentHealthy=1,observedGeneration=3)),
              "ReplicaSet":{"items":[owned("Deployment","deploy","rs")]},
              "Pod":{"items":[dict(owned("ReplicaSet","rs","one"),status={"conditions":[{"type":"Ready","status":"True"}]}),
                              dict(owned("ReplicaSet","rs","two"),status={})]},
              "services/proxy":{"status":"ready"}}
        def read(cluster,namespace,kind,name):
            self.assertEqual((cluster,namespace),("cloudsentinel-dev",a.NS))
            return data[kind]
        rows=[sample(read,t) for t in (970,985,1000)]
        self.assertEqual(envelope(rows,1000,COLLECT),event(rows))
        self.assertEqual(a.classify(rows,1000)["target"],"two")
        data["PodDisruptionBudget"]["status"]["observedGeneration"]=2
        self.assertFalse(sample(read,1000)["pdb"])
        data["Pod"]["items"][0]["metadata"]["ownerReferences"][0]["uid"]="foreign"
        with self.assertRaises(ValueError):
            sample(read,1000)
