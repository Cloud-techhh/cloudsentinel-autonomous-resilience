import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

from control_plane.orchestrator.recovery import SCHEMA
from control_plane.telemetry.dependencies import Graph,map_database,map_database_clients
from control_plane.telemetry.prediction import predict,risk
from control_plane.telemetry.prevention import advise
from control_plane.telemetry.warnings import Snapshots,event_entry,publish
from scripts.evaluate_warnings import T,evaluate,scenario


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.graph=scenario()
        self.samples=[(T+60*i,80+3*i) for i in range(-15,1)]
        self.obs=predict(self.samples,T)
        self.record=dict(risk(self.graph,"database",self.obs,[]),metric="cpu")

    def test_cascade_and_redundancy(self):
        self.assertEqual(self.graph.impact("worker1"),[["pod1"]])
        self.assertEqual(self.graph.impact("worker1","worker2"),[["pod1","pod2"],["service"],["api"]])
        self.assertEqual(self.graph.single_points()["database"]["affected"],["api"])
        self.graph.link("database","api","cycle")
        self.assertEqual(len(self.graph.impact("database")),3)

    def test_context_not_required(self):
        self.graph.link("service","advisor","optional",context=True)
        self.assertEqual(self.graph.impact("advisor"),[])

    def test_rds_mapping_is_scoped(self):
        g=Graph()
        db=dict(DBSubnetGroup={"VpcId":"a"},MultiAZ=False,DBInstanceIdentifier="cloudsentinel-dev-db")
        map_database(g,db,"b")
        self.assertFalse(g.nodes)
        map_database(g,db,"a")
        key="rds:cloudsentinel-dev-db"
        map_database_clients(g,{"private.example":key},"lambda:app",{"DB_HOST":"private.example","PASSWORD":"redact"})
        self.assertIn(key,g.single_points())
        self.assertEqual(g.impact(key),[["lambda:app"]])
        self.assertNotIn("private.example",str(g))
        self.assertNotIn("redact",str(g))

    def test_missing_stale_invalid(self):
        for samples in ([],self.samples[:-3],self.samples[:-2]+self.samples[-1:],
                        self.samples+[(T,float("nan"))],self.samples+[(T,None)]):
            self.assertEqual(predict(samples,T)["state"],"unknown")

    def test_excludes_future(self):
        self.assertEqual(self.obs["forecastSeconds"],300)
        self.assertEqual(self.obs,predict(self.samples+[(T+60,5)],T))

    def test_spike_vs_sustained(self):
        data=[(T+60*i,20) for i in range(-15,1)]
        self.assertEqual(predict(data+[(T,99)],T)["state"],"normal")
        self.assertTrue(predict(data+[(T-60*i,74) for i in range(3)],T)["anomaly"])

    def test_risk_factors(self):
        failed=risk(self.graph,"database",self.obs,[{"status":"failed"}])
        self.assertGreater(failed["score"],self.record["score"])
        self.assertLess(risk(self.graph,"worker1",self.obs,[])["score"],self.record["score"])
        self.assertIsNone(risk(self.graph,"database",predict([],T),[])["score"])

    def test_persistence_dedupe_and_route(self):
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/"state.db")
            store=Snapshots(path)
            incident,=store.persist(T,self.graph,[self.record])
            store=Snapshots(path)
            self.assertEqual(store.persist(T+60,self.graph,[self.record]),[])
            self.assertEqual(store.persist(T+120,self.graph,[dict(self.record,observation={"state":"unknown"})]),[])
            self.assertEqual(store.persist(T+180,self.graph,[self.record]),[])
            store.persist(T+240,self.graph,[dict(self.record,observation={"state":"normal"})])
            self.assertEqual(len(store.persist(T+300,self.graph,[self.record])),1)
            self.assertEqual(len(store.list_incidents()),2)
            with store._get_connection() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0],6)
            entry=event_entry(incident,simulation=True)
            SCHEMA.validate({"source":entry["Source"],"detail-type":entry["DetailType"],"detail":json.loads(entry["Detail"])})
            self.assertNotEqual(entry["DetailType"],event_entry(incident)["DetailType"])
            client=Mock()
            client.put_events.return_value=dict(FailedEntryCount=0,Entries=[{"EventId":"example"}])
            self.assertEqual(publish(client,incident),"example")

    @patch("control_plane.telemetry.prevention.Ollama.generate")
    def test_unsafe_advice(self,generate):
        generate.return_value=Mock(complete=True,outputs=100,text=json.dumps(dict(
            summary="Risk",impact="Possible outage",causes=[dict(cause="Rise",confidence=.5,refs=["current"])],
            gaps=["Limited data"],recommendation="restart-workload",prevention=[])))
        self.assertEqual(advise(self.record)["status"],"fallback")

    def test_benchmark(self):
        data=evaluate()
        self.assertEqual(data["abstained"],40)
        self.assertEqual(data["windows"],sum(data[k] for k in ("tp","tn","fp","fn","abstained")))
        self.assertGreater(data["fp"],0)
        self.assertGreater(data["fn"],0)
