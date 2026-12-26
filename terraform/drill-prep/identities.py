"""Render review-only IRSA trust and inline policies. No AWS client or deployment."""
import json
import re
from datetime import datetime,timezone

ACCOUNT='000000000000'
OIDC='oidc.eks.ap-south-1.amazonaws.com/id/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'
LEDGER=f'arn:aws:dynamodb:ap-south-1:{ACCOUNT}:table/cloudsentinel-dev-dr-ledger'
PREFIX=f'arn:aws:secretsmanager:ap-south-1:{ACCOUNT}:secret:cloudsentinel-dev-dr/'


def render(run,started):
    if not re.fullmatch(r'csdr-[A-Za-z0-9_-]{1,75}',run):
        raise ValueError('invalid execution')
    def utc(t):
        return datetime.fromtimestamp(t,timezone.utc).isoformat().replace('+00:00','Z')
    def doc(*statements):
        return dict(Version='2012-10-17',Statement=statements)
    identities={}
    for role,action in [('writer','PutItem'),('replay','Query')]:
        account='csdr-'+role
        window={'DateGreaterThanEquals':{'aws:CurrentTime':utc(started)},
                'DateLessThan':{'aws:CurrentTime':utc(started+(900 if role=='writer' else 5400))}}
        trust=doc(dict(Effect='Allow',Action='sts:AssumeRoleWithWebIdentity',
            Principal={'Federated':f'arn:aws:iam::{ACCOUNT}:oidc-provider/{OIDC}'},
            Condition={**window,'StringEquals':{OIDC+':aud':'sts.amazonaws.com',
                OIDC+':sub':'system:serviceaccount:cloudsentinel-dr:'+account}}))
        permissions=doc(dict(Effect='Allow',Action=['dynamodb:GetItem','dynamodb:'+action],
            Resource=LEDGER,Condition={**window,'ForAllValues:StringEquals':{'dynamodb:LeadingKeys':[run]},
                                        'Null':{'dynamodb:LeadingKeys':'false'}}),
            dict(Effect='Allow',Action='secretsmanager:GetSecretValue',
                 Resource=PREFIX+run+'/'+role+'-??????',Condition=window))
        identities[role]=dict(serviceAccount=account,namespace='cloudsentinel-dr',trust=trust,inline=permissions)
    return identities


if __name__=='__main__':
    import sys
    print(json.dumps(render(sys.argv[1],int(sys.argv[2])),indent=2))
