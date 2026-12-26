import copy
from tests import synthetic_legacy as fixture
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier,Lock
from unittest.mock import Mock,patch

import boto3
from botocore.exceptions import ClientError
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec,utils
from moto import mock_aws
from control_plane.audit.epoch import (LEGACY,verify_chain,encode,decode,rotation_data,legacy,
                                       verify_record,digest,message,kid)
from control_plane.audit.journal import Journal,assess,KmsSigner,handler
from control_plane.telemetry.heal_collector import asymmetric_envelope


class Key:
    def __init__(self):
        self.private=ec.generate_private_key(ec.SECP256R1())
        self.der=self.private.public_key().public_bytes(serialization.Encoding.DER,
                                                        serialization.PublicFormat.SubjectPublicKeyInfo)
        self.calls=0

    def sign(self,data):
        self.calls+=1
        return self.private.sign(data,ec.ECDSA(hashes.SHA256()))

    def sign_record(self,body):
        return encode(self.sign(message("record",body)))

    def pin(self,version,state="active",**rest):
        return dict(version=version,public=encode(self.der),state=state,**rest)


class TestEpoch(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock_aws())
        self.table=boto3.resource("dynamodb",region_name="ap-south-1").create_table(
            TableName="monitor-inbox",BillingMode="PAY_PER_REQUEST",KeySchema=[dict(AttributeName="id",KeyType="HASH")],
            AttributeDefinitions=[dict(AttributeName="id",AttributeType="S")])
        self.first,self.next,self.collector,self.admin=[Key() for _ in range(4)]
        self.j=Journal(self.table,self.admin.der)

    def event(self,t):
        samples=[dict(at=t-i,uid="deploy",generation=3,desired=2,pods={"a":"ready","b":"crash"},
                      cpu=60,memory=None,endpoint=True,pdb=True) for i in (30,15,0)]
        return asymmetric_envelope(samples,t,self.collector.der,self.collector.sign)

    def submit(self,t,signer=None,version=1):
        return assess(self.event(t),t,self.collector.der,signer or self.first,self.j,version)

    def permit(self,r):
        return encode(self.admin.sign(message("rotate",rotation_data(self.first.der,self.next.der,2,digest(r)))))

    def rotate(self,r):
        return self.j.rotate(self.first.der,1,self.next,self.permit(r))

    def check_chain(self,rows,trust,tip):
        return verify_chain(rows,trust,digest(tip),self.admin.der)

    def test_legacy_preserved(self):
        raw = fixture.RAW.read_bytes()
        self.assertEqual(fixture.validate(raw)["count"], 5)
        with self.assertRaises(ValueError):
            fixture.validate(raw + b" ")
        with self.assertRaises(ValueError):
            legacy(raw)  # Synthetic evidence must fail production custody verification.
        for old in json.loads(raw)["reports"]:
            self.table.put_item(Item=dict(id="heal/v1/audit/"+old["signature"],raw=json.dumps(old)))
        with patch("control_plane.audit.journal.LEGACY", fixture.CHAIN):
            r = self.submit(100)["record"]
        self.assertEqual(r["body"]["previous"], fixture.CHAIN)
        verify_record(r, self.first.der)
        self.assertEqual(fixture.RAW.read_bytes(), raw)
        self.assertEqual(sorted(json.dumps(o) for o in json.loads(raw)["reports"]),
                         sorted(i["raw"] for i in self.table.scan()["Items"] if i["id"].startswith("heal/v1/")))

    def test_legacy_corruption(self):
        for change in ("content", "link", "signature", "order", "missing"):
            with self.subTest(change=change):
                rows = json.loads(fixture.RAW.read_bytes())["reports"]
                if change == "content":
                    rows[1]["report"]["sequence"] += 1
                elif change == "link":
                    rows[1]["previous"] = None
                elif change == "signature":
                    rows[1]["signature"] = rows[0]["signature"]
                elif change == "order":
                    rows.reverse()
                else:
                    rows.pop()
                raw = (json.dumps({"reports": rows}, indent=2) + "\n").encode()
                with self.assertRaises(ValueError):
                    fixture.validate(raw)
                if change in ("content", "link", "signature"):
                    with self.assertRaises(InvalidSignature):
                        fixture.verify_signatures(rows)

    def test_production_anchor(self):
        self.assertEqual(self.submit(100)["record"]["body"]["previous"], LEGACY)

    def test_rotation_and_offline_verification(self):
        r=self.submit(100)["record"]
        v=self.rotate(r)
        after=self.submit(120,self.next,2)
        self.assertEqual(after["status"],"suppressed")
        self.assertEqual(self.submit(100,self.next,2)["status"],"duplicate")
        self.assertEqual(self.j.read("public/"+kid(self.first.der))["der"],encode(self.first.der))
        pins=[self.first.pin(1,"retired",last=1,checkpoint=digest(r)),self.next.pin(2)]
        rows=[r,v,after["record"]]
        self.assertEqual(self.check_chain(rows,pins,rows[-1]),digest(rows[-1]))
        with self.assertRaises(ValueError):
            self.submit(140)
        with self.assertRaises(ValueError):
            self.check_chain(rows[:-1],pins,rows[-1])
        with self.assertRaises((ValueError,InvalidSignature)):
            self.check_chain([v,r,rows[-1]],pins,rows[-1])

    def test_revocation_and_compromise(self):
        a=self.submit(100)["record"]
        b=self.submit(120)["record"]
        pins=[self.first.pin(1,"revoked",last=1,checkpoint=digest(a))]
        self.check_chain([a],pins,a)
        with self.assertRaises(ValueError):
            self.check_chain([a,b],pins,b)
        pins[0]["state"]="compromised"
        with self.assertRaises(ValueError):
            self.check_chain([a],pins,a)

    def test_tamper_unknown_key(self):
        r=self.submit(100)["record"]
        for field,val in (("keyId","bad"),("previous","wrong"),("sequence",3),("payload",{})):
            changed=copy.deepcopy(r)
            changed["body"][field]=val
            with self.assertRaises((ValueError,InvalidSignature)):
                self.check_chain([changed],[self.first.pin(1)],changed)
        r["signature"]=encode(b"wrong")
        with self.assertRaises(InvalidSignature):
            verify_record(r,self.first.der)
        with self.assertRaises(ValueError):
            verify_record(r,self.next.der)

    def test_unauthorized(self):
        for patchdata in (dict(action="execute"),dict(scope="default"),dict(signature=encode(b"wrong")),
                          dict(collectorId=kid(self.next.der))):
            with self.assertRaises((ValueError,InvalidSignature)):
                assess(dict(self.event(100),**patchdata),100,self.collector.der,self.first,self.j,1)
        self.assertEqual(self.first.calls,0)
        with patch.dict("os.environ",{"COLLECTOR_PUBLIC_DER":""}),self.assertRaises(ValueError):
            handler({},None)

    def test_stale_and_duplicate(self):
        self.submit(100)
        self.assertEqual(self.submit(100)["status"],"duplicate")
        with self.assertRaises(ValueError):
            assess(self.event(100),145,self.collector.der,self.first,self.j,1)
        self.assertEqual(self.first.calls,1)

    def test_unauthorized_or_replayed_rotation(self):
        r=self.submit(100)["record"]
        with self.assertRaises(InvalidSignature):
            self.j.rotate(self.first.der,1,self.next,encode(self.collector.sign(b"x")))
        self.submit(120)
        with self.assertRaises(InvalidSignature):
            self.rotate(r)
        self.assertEqual(self.next.calls,0)

    def test_concurrent_writers_and_rotation(self):
        r=self.submit(100)["record"]
        # Serialize transaction commits like DynamoDB. Both real signatures use the same starting tip.
        barrier=Barrier(2)
        lock=Lock()
        real=self.table.meta.client.transact_write_items
        def competing(**kw):
            barrier.wait(5)
            with lock:
                return real(**kw)
        def result(call):
            try:
                call()
                return "committed"
            except ClientError as e:
                self.assertEqual(e.response["Error"]["Code"],"TransactionCanceledException")
                return "conflict"
        with patch.object(self.table.meta.client,"transact_write_items",side_effect=competing),ThreadPoolExecutor(2) as pool:
            outcome=list(pool.map(result,[lambda:self.submit(120),lambda:self.rotate(r)]))
        self.assertCountEqual(outcome,["conflict","committed"])
        self.assertEqual(self.j.read("head")["tip"],self.j.read("entry/2")["tip"])
        self.assertIsNone(self.j.read("entry/3"))

    def test_revocation_fences_inflight_signature(self):
        original=self.first.sign_record
        def revoke(body):
            sig=original(body)
            self.table.put_item(Item=dict(id="heal/v2/revoked/"+kid(self.first.der),reason="retired"))
            return sig
        with patch.object(self.first,"sign_record",side_effect=revoke),self.assertRaises(ClientError):
            self.submit(100)
        self.assertIsNone(self.j.read("head"))
        with self.assertRaises(ValueError):
            self.submit(110)
        self.assertEqual(self.first.calls,1)

    def test_concurrent_signatures(self):
        # Two valid signatures prepared before either transaction commits.
        with patch.object(self.table.meta.client,"transact_write_items") as write:
            self.submit(100)
            self.submit(101)
        first,second=write.call_args_list
        self.table.meta.client.transact_write_items(**first.kwargs)
        with self.assertRaises(ClientError):
            self.table.meta.client.transact_write_items(**second.kwargs)
        self.assertIsNone(self.j.read("entry/2"))

    def test_reuse_retired_key(self):
        r=self.submit(100)["record"]
        transition=self.rotate(r)
        data=rotation_data(self.next.der,self.first.der,3,digest(transition))
        permit=encode(self.admin.sign(message("rotate",data)))
        with self.assertRaises(ClientError):
            self.j.rotate(self.next.der,2,self.first,permit)
        self.assertEqual(self.j.read("head")["tip"],digest(transition))

    def test_kms_digest(self):
        kms=Mock()
        kms.get_public_key.return_value=dict(KeyId="arn",KeyUsage="SIGN_VERIFY",KeySpec="ECC_NIST_P256",
                                             SigningAlgorithms=["ECDSA_SHA_256"],PublicKey=self.first.der)
        def sign(**kw):
            self.assertEqual(kw["MessageType"],"DIGEST")
            return dict(KeyId="arn",SigningAlgorithm=kw["SigningAlgorithm"],Signature=self.first.private.sign(
                kw["Message"],ec.ECDSA(utils.Prehashed(hashes.SHA256()))))
        kms.sign.side_effect=sign
        r=self.submit(100,KmsSigner(kms,"arn"))["record"]
        self.check_chain([r],[self.first.pin(1)],r)
