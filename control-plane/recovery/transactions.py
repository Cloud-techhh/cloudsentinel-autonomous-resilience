"""Shared synthetic transfer schema and canonical audit digest."""
import hashlib
import json

DDL="""
CREATE TABLE transfers(id bigint PRIMARY KEY, ts bigint NOT NULL, amount int NOT NULL CHECK(amount>0));
CREATE TABLE entries(id bigint REFERENCES transfers, leg int CHECK(leg IN (-1,1)), amount int NOT NULL,
 PRIMARY KEY(id,leg));
"""
ROWS="SELECT id,ts,amount FROM transfers ORDER BY id"
CHECK="""SELECT count(*) FROM (
 SELECT t.id FROM transfers t LEFT JOIN entries e USING(id)
 GROUP BY t.id,t.amount HAVING count(e.id)<>2 OR sum(e.amount)<>0
 OR bool_or(e.amount<>t.amount*e.leg)
) broken"""

def checksum(rows):
    return hashlib.sha256(json.dumps(rows,separators=(',',':')).encode()).hexdigest()
