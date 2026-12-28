"""Anonymous GHCR index and both child digest verification, no credential output."""
import hashlib, json, urllib.parse, urllib.request

repo = 'thingspanel/thingspanel-connector-dsmr-local'
index_pin = 'sha256:b36fae91ca101cdd6e8d2ce630bf04130ace8dfb97a5ffa5f42614ac11c65af1'
expected = {
    'amd64': ('sha256:788089b97d15506eb0839634f0c62d5c330ed77c03ee3e29b07f5ac7e1178ed3','sha256:ec50dca59d45ac0e710b6756cf047dbd5a0e440694cfda87ea9330adc864274e'),
    'arm64': ('sha256:3aa596e6771889ad4547795c4b467979a78d3e82c4510c90e4293aa590c87202','sha256:9844834b4ae716acbf596ae1ec1bb81374fbab024b3db05206c4cd9df3a0d30c'),
}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError('unexpected registry redirect')
opener=urllib.request.build_opener(NoRedirect)
query=urllib.parse.urlencode({'service':'ghcr.io','scope':'repository:'+repo+':pull'})
with opener.open('https://ghcr.io/token?'+query,timeout=30) as response:
    token=json.load(response)['token']
def manifest(digest):
    request=urllib.request.Request(f'https://ghcr.io/v2/{repo}/manifests/{digest}',headers={
        'Authorization':'Bearer '+token,
        'Accept': 'application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json',
    })
    with opener.open(request,timeout=30) as response: content=response.read()
    assert 'sha256:'+hashlib.sha256(content).hexdigest()==digest
    return json.loads(content)
index=manifest(index_pin)
for arch,(child,config) in expected.items():
    match=[m for m in index['manifests'] if m.get('platform',{}).get('architecture')==arch and m.get('platform',{}).get('os')=='linux']
    assert len(match)==1 and match[0]['digest']==child
    assert manifest(child)['config']['digest']==config
    print('PASS public linux/'+arch+' child manifest and config pin')
