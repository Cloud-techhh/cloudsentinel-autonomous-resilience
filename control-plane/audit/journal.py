"""Versioned assessment journal. No rotation, arbitrary signing or action endpoint."""
import hashlib
import json
import os
import time

from .epoch import (ALGORITHM, EPOCH, LEGACY, SCOPE, check, decode, digest, encode,
                    kid, message, verify, verify_record, rotation_data)
from control_plane.recovery.assessment import classify

PREFIX = "heal/v2/"


class KmsSigner:
    def __init__(self, kms, arn):
        response = kms.get_public_key(KeyId=arn)
        check(response["KeyId"] == arn and response["KeyUsage"] == "SIGN_VERIFY"
              and response["KeySpec"] == "ECC_NIST_P256" and ALGORITHM in response["SigningAlgorithms"])
        self.der = response["PublicKey"]
        self.client, self.arn = kms, arn

    def sign_record(self, body):
        response = self.client.sign(KeyId=self.arn, SigningAlgorithm=ALGORITHM,
            MessageType="DIGEST", Message=hashlib.sha256(message("record",body)).digest())
        check(response["KeyId"] == self.arn and response["SigningAlgorithm"] == ALGORITHM)
        return encode(response["Signature"])


class Journal:
    def __init__(self, table, authority=None):
        self.authority = authority
        self.table = table

    def read(self, name):
        return self.table.get_item(Key={"id":PREFIX+name}, ConsistentRead=True).get("Item")

    def head(self, der, version):
        row = self.read("head")
        if row is None:
            check(version == 1 and not self.read("entry/1"))
            return None
        record = json.loads(row["document"])
        b = verify_record(record, der)
        check(b["version"] == version and row["tip"] == digest(record))
        archive = self.read("entry/"+str(b["sequence"]))
        check(archive["document"] == row["document"] and archive["tip"] == row["tip"])
        return record

    def _append(self, signer, head, version, kind, payload, cursor):
        prev = digest(head) if head else LEGACY
        seq = head["body"]["sequence"]+1 if head else 1
        body = dict(epoch=EPOCH,scope=SCOPE,algorithm=ALGORITHM,keyId=kid(signer.der),
                    version=version,sequence=seq,previous=prev,kind=kind,payload=payload,cursor=cursor)
        revocation = "revoked/"+body["keyId"]
        check(self.read(revocation) is None)
        record = dict(body=body,signature=signer.sign_record(body))
        verify_record(record,signer.der)
        content = dict(document=json.dumps(record,sort_keys=True,allow_nan=False),tip=digest(record))

        def put(name, fields, **conditions):
            return {"Put":dict(TableName=self.table.name,Item=dict(fields,id=PREFIX+name),
                               **(conditions or {"ConditionExpression":"attribute_not_exists(id)"}))}
        cas = dict(ConditionExpression="tip = :old",ExpressionAttributeValues={":old":prev}) if head else {}
        items = [put("head",content,**cas),put("entry/"+str(seq),content)]
        if seq == 1 or kind == "rotation":
            items.append(put("public/"+body["keyId"],dict(version=version,der=encode(signer.der))))
        items.append({"ConditionCheck":dict(TableName=self.table.name,Key={"id":PREFIX+revocation},
                                           ConditionExpression="attribute_not_exists(id)")})
        self.table.meta.client.transact_write_items(TransactItems=items)
        return record

    def rotate(self, old_der, version, new, approved):
        """Offline administration only. Authority public key is provisioned out of band."""
        head = self.head(old_der,version)
        check(head and kid(new.der) != kid(old_der))
        check(self.authority and kid(self.authority) not in (kid(old_der),kid(new.der)))
        payload = rotation_data(old_der,new.der,version+1,digest(head))
        verify(self.authority,"rotate",payload,approved)
        return self._append(new,head,version+1,"rotation",dict(payload,authorization=approved),
                            head["body"]["cursor"])


def assess(event, now, collector_der, signer, journal, version):
    check(type(version) is int and version >= 1 and kid(collector_der) != kid(signer.der))
    check(set(event) == {"scope","samples","collectorId","signature"} and event["scope"] == SCOPE
          and event["collectorId"] == kid(collector_der))
    verify(collector_der,"observation",{k:event[k] for k in ("scope","samples","collectorId")},event["signature"])
    result = classify(event["samples"],now)
    head = journal.head(signer.der,version)
    cursor = head["body"]["cursor"] if head else None
    if cursor and result["observed"] <= cursor["observed"]:
        return {"status":"duplicate"}
    episode = digest([SCOPE,result["uid"],result["generation"],result["kind"],result["target"]])
    opened = result["observed"]
    if cursor and episode == cursor["episode"] and opened-cursor["opened"] < 300:
        opened = cursor["opened"]
    result.update(episode=episode,opened=opened,incidentId="heal-"+digest([episode,opened])[:32])
    state = {k:result[k] for k in ("observed","episode","opened")}
    record = journal._append(signer,head,version,"assessment",result,state)
    return dict(status="suppressed" if opened != result["observed"] else "assessed",
                report=result,record=record)


def handler(event, context):
    import boto3
    pin = os.environ.get("COLLECTOR_PUBLIC_DER","")
    check(bool(pin))
    table = boto3.resource("dynamodb").Table(os.environ["INBOX"])
    signer = KmsSigner(boto3.client("kms"),os.environ["SIGNING_ARN"])
    return assess(event,int(time.time()),decode(pin),signer,Journal(table),int(os.environ["KEY_VERSION"]))
