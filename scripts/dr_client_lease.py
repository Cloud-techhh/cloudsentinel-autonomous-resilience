"""Build an operator-reviewed Lambda security-group lease. No AWS writes."""
import re
from control_plane.recovery.dr_client import identity, require


def ingress(run, role, start, expires, now, client_group, db_group):
    identity(run, role)
    require(all(re.fullmatch(r'sg-[0-9a-f]{17}',g) for g in (client_group,db_group)))
    require(client_group!=db_group and start<=now<expires<=start+(900 if role=='writer' else 5400))
    until=min(expires,now+900)
    require(until-now>= (700 if role=='writer' else 120))
    tags={'Temporary':'true','Client':role,'ExpiresAt':str(until),'DrillId':run}
    return dict(GroupId=db_group,IpPermissions=[dict(IpProtocol='tcp',FromPort=5432,ToPort=5432,
        UserIdGroupPairs=[dict(GroupId=client_group,Description=run+'-'+role)])],
        TagSpecifications=[dict(ResourceType='security-group-rule',Tags=[
            dict(Key=k,Value=v) for k,v in tags.items()])])
