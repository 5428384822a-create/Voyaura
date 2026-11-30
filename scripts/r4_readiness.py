"""Print private owner readiness without exposing the access token or configuration."""
import json
from urllib.request import Request, urlopen

from local_setup import read_profile

profile=read_profile()
request=Request("http://127.0.0.1:"+profile["VOYAURA_LOCAL_API_PORT"]+"/api/v1/system/readiness",
                headers={"Authorization":"Bearer "+profile["VOYAURA_AUTH_TOKEN"]})
with urlopen(request,timeout=15) as response:
    print(json.dumps(json.load(response),ensure_ascii=False,indent=2))
