import unittest
from dataclasses import replace
from unittest.mock import Mock
from control_plane.recovery.dr_acceptance import Fence, Conflict, coverage, assess, checksum


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.ledger=Mock(stream='csdr-drill-fixture')
        self.rows=[(i,i*10,30) for i in range(1,5)]
        self.times=[10**6*i for i in [10,50,90,130]]
        self.ledger.read_sealed.return_value=self.rows,self.times
        self.fence=Fence(self.ledger.stream,20_000_000,132_000_000,4,
            checksum([self.ledger.stream,20_000_000,132_000_000,self.rows,self.times]))
        self.now=140_000_000

    def test_window(self):
        for now in [100,921_000_000]:
            with self.assertRaises(Conflict):
                coverage(self.ledger,self.fence,now)
        for f in [replace(self.fence,stream='csdr-other'), replace(self.fence,evidence_digest='bad')]:
            with self.assertRaises(Conflict):
                coverage(self.ledger,f,self.now)

    def test_gap(self):
        for times in [[21,50,90,130],[10,11,90,130],[10,20,30,40]]:
            commits=[x*10**6 for x in times]
            self.ledger.read_sealed.return_value=self.rows,commits
            f=replace(self.fence,evidence_digest=checksum([self.ledger.stream,20_000_000,132_000_000,self.rows,commits]))
            with self.assertRaises(Conflict):
                coverage(self.ledger,f,self.now)

    def test_acceptance(self):
        v=coverage(self.ledger,self.fence,self.now)
        result=dict(nativeRows=1,nativeMissing=3,replayed=3,acknowledged=4,sha256=v['rowDigest'],
                    effectiveMissing=0,effectiveRpoSeconds=0)
        again=dict(result,nativeRows=4,replayed=0,nativeMissing=0)
        self.assertEqual(assess(v,result,again,v['rowDigest']),'integrity-verified')
        for k,x in [('effectiveMissing',1),('effectiveRpoSeconds',61),('sha256','wrong'),('nativeRows',0)]:
            with self.assertRaises(Conflict):
                assess(v,dict(result,**{k:x}),again,v['rowDigest'])
