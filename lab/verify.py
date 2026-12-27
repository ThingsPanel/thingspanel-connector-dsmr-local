#!/usr/bin/env python3
"""P010 real-platform acceptance for the TP819 v1.4.10 isolated lab only."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import urllib.request, urllib.error, urllib.parse
from stage import LAB, PROJECT, NETWORK, SUBNET, ROOT, assert_lab, run, atomic

URL="http://127.0.0.1:58140/api/v1/"
PLUG="dsmr-local"
KEYS=("power_import_w","power_export_w","power_net_w","energy_import_kwh","current_l1_a","voltage_l1_v")
EXPECTED={
 "tcp":{"baseline":dict(zip(KEYS,[1250,0,1250,3.5,5,230])),
        "recovery":dict(zip(KEYS,[500,100,400,3.75,2,232]))},
 "ws":{"baseline":dict(zip(KEYS,[125,250,-125,7.25,0,231])),
       "recovery":dict(zip(KEYS,[50,400,-350,7.75,0,233]))},
}
MISSING={"voltage_l2_v","voltage_l3_v","power_net_l2_w","power_net_l3_w","energy_export_kwh"}
PORT={"tcp":1502,"ws":8080}
IDs={"tcp":"54503831392D503031302D544350","ws":"54503831392D503031302D5753"}
REMOTE={k:"p1-"+hashlib.sha256(("equipment:"+v).encode()).hexdigest()[:32] for k,v in IDs.items()}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())

def api(token,path,params=None,body=None,method=None,headers=None):
    query="?"+urllib.parse.urlencode(params) if params else ""
    h={"Content-Type":"application/json","x-token":token,**(headers or {})}
    req=urllib.request.Request(URL+path+query,
        data=json.dumps(body,separators=(",",":")).encode() if body is not None else None,
        headers=h,method=method or ("POST" if body is not None else "GET"))
    try:
        with OPENER.open(req,timeout=40) as r:
            x=json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{path}: HTTP {e.code}") from None
    except (urllib.error.URLError,TimeoutError,ValueError):
        raise RuntimeError(f"{path}: connection or response failed") from None
    if not isinstance(x,dict) or x.get("code")!=200:
        # Only result code, never echo API response (can contain token or vouchers).
        code=x.get("code") if isinstance(x,dict) else "invalid"
        raise RuntimeError(f"{path}: API code {code}")
    return x.get("data")

def credentials(role):
    tok=os.environ.get(f"TP819_LAB_{role.upper()}_TOKEN")
    if tok:
        return tok
    supplied=os.environ.get(f"TP819_LAB_{role.upper()}_CREDENTIALS_FILE")
    if not supplied:
        raise RuntimeError(f"{role}: isolated lab token or credentials file env missing")
    p=Path(supplied).resolve()
    if not p.is_file() or not p.is_relative_to(LAB.resolve()) or (p.stat().st_mode & 0o077):
        raise RuntimeError(f"{role}: credentials must be a private file under isolated lab")
    d=json.loads(p.read_text())
    if not isinstance(d,dict) or not all(isinstance(d.get(k),str) and d[k] for k in ("email","password")):
        raise RuntimeError(f"{role}: invalid login file")
    return api("","login",body={k:d[k] for k in ("email","password")})["token"]

def ts(v):
    if isinstance(v,bool) or v is None:
        raise ValueError("bad timestamp")
    if isinstance(v,(int,float)):
        return float(v)/1000 if abs(v)>1e11 else float(v)
    try:
        return ts(float(v))
    except ValueError:
        d=datetime.fromisoformat(v.replace("Z","+00:00"))
        if d.tzinfo is None:
            raise ValueError("missing timestamp timezone")
        return d.timestamp()

def eq(v,w):
    try:
        return not isinstance(v,bool) and math.isclose(float(v),float(w),rel_tol=1e-8,abs_tol=1e-8)
    except (TypeError,ValueError):
        return False

def utcnow():
    return datetime.now(timezone.utc).isoformat()

def wait(label,pred,seconds=95):
    end=time.monotonic()+seconds
    while True:
        val=pred()
        if val:
            return val
        if time.monotonic()>=end:
            raise RuntimeError("timeout: "+label)
        time.sleep(3)

def rows(data):
    if isinstance(data,list):
        return data
    if isinstance(data,dict) and isinstance(data.get("list"),list):
        return data["list"]
    if isinstance(data,dict) and "list" in data and data["list"] is None:
        return []
    raise RuntimeError("unexpected platform list shape")

def ident(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-fA-F0-9-]{8,36}",value):
        raise RuntimeError("invalid resource ID")
    return value

def one_match(items,key,value):
    found=[i for i in items if i.get(key)==value]
    if len(found)>1:
        raise RuntimeError("ambiguous resource "+key)
    return found[0] if found else None

class Trial:
    def __init__(self,runroot):
        self.path=runroot
        self.stage=json.loads((runroot/"stage.json").read_text())
        self.entry=json.loads((runroot/"entry.json").read_text())
        self.runid=self.stage["run_id"]
        assert runroot.name==self.runid and self.stage["plugin_id"]==PLUG
        assert self.entry["image_id"]==self.stage["local_image_id"]
        assert self.entry["version"]==self.stage["version"]
        ins=json.loads(run("docker","inspect",self.stage["simulator"]))[0]
        labels=ins["Config"]["Labels"]
        assert labels.get("tp819.lab")==PROJECT and labels.get("tp819.plugin")==PLUG
        assert labels.get("tp819.run")==self.runid
        assert set(ins["NetworkSettings"]["Networks"])=={NETWORK}
        assert ins["NetworkSettings"]["Networks"][NETWORK]["IPAddress"]==self.stage["simulator_ip"]
        self.ip=self.stage["simulator_ip"]
        self.evidence={"run_id":self.runid,"plugin_id":PLUG,"version":self.entry["version"],
            "image_id":self.entry["image_id"],"started":utcnow(),"passed":False,
            "boundary":"real isolated ThingsPanel v1.4.10; synthetic TCP and Homey-format websocket only",
            "expected":EXPECTED,"phases":{},"history":{}}
        self.ownpath=runroot/"owned.json"
        self.own=json.loads(self.ownpath.read_text()) if self.ownpath.exists() else {"run_id":self.runid,"fixtures":{}}
        assert self.own["run_id"]==self.runid
        self.admin=None
        self.tenant=credentials("tenant")
    def save(self):
        atomic(self.ownpath,self.own,0o600)
        atomic(self.path/"evidence.json",self.evidence,0o600)
    def t(self,path,**kw):
        return api(self.tenant,path,**kw)
    def a(self,path,**kw):
        if self.admin is None:
            self.admin=credentials("admin")
        return api(self.admin,path,**kw)
    def state(self,tcp,ws):
        atomic(self.path/"fixture-state"/"state.json",{"tcp":tcp,"ws":ws})
    def install(self):
        catalog=rows(self.a("plugin/catalog"))
        e=one_match(catalog,"id",PLUG)
        if not e or e.get("version")!=self.entry["version"]:
            raise RuntimeError("signed catalog does not contain exact staged P010 version; ask lab catalog maintainer")
        existing=one_match(rows(self.a("plugin/installs")),"plugin_id",PLUG)
        if existing and existing.get("version")!=self.entry["version"]:
            raise RuntimeError("P010 different version already installed; no mutation")
        if not existing:
            self.a("plugin/installs",body={"plugin_id":PLUG,"config":{}},
                headers={"Idempotency-Key":"tp819-p010-"+self.runid})
        def ready():
            row=one_match(rows(self.a("plugin/installs")),"plugin_id",PLUG)
            if not row:
                return None
            v={k:row.get(k) for k in ("id","state","version","health","error_code")}
            self.evidence["install"]=v
            if row.get("state")=="failed":
                raise RuntimeError("isolated plugin install failed")
            return v if row.get("state")=="enabled" and row.get("version")==self.entry["version"] and row.get("health")=="ok" else None
        self.evidence["install"]=wait("installed and healthy",ready,180)
        self.save()
        def service_ready():
            return one_match(rows(self.t("service/list",params={"page":1,"page_size":100})),"service_identifier",PLUG)
        s=wait("service registration",service_ready)
        self.serviceid=ident(s["id"])
        self.own["service_id"]=self.serviceid
        f=self.t("service/access/voucher/form",params={"service_plugin_id":self.serviceid})
        assert "transport" in str(f) and "host" in str(f), "voucher form missing"
        self.evidence["voucher_form"]=True
        self.save()
    def access_rows(self):
        return rows(self.t("service/access/list",params={"page":1,"page_size":100,"service_plugin_id":self.serviceid}))
    def devices(self,aid):
        return rows(self.t("device",params={"page":1,"page_size":100,"service_access_id":aid}))
    def discovery(self,v):
        return rows(self.t("service/access/device/list",params={"page":1,"page_size":100,"voucher":v}))
    def bind(self,k):
        name="TP819-P010-"+self.runid+"-"+k
        voucher=json.dumps({"transport":k,"host":self.ip,"port":PORT[k],"timeout_seconds":3,"interval_seconds":2},separators=(",",":"))
        if one_match(self.access_rows(),"name",name):
            raise RuntimeError("access with same run name exists; no reuse of dirty trial")
        own={"name":name}
        self.own["fixtures"][k]=own
        self.save()
        self.t("service/access",body={"name":name,"service_plugin_id":self.serviceid,"voucher":voucher,
            "service_access_config":"{}","operation_key":"tp819-p010-"+self.runid+"-"+k})
        a=wait("created access",lambda:one_match(self.access_rows(),"name",name))
        own["access_id"]=aid=ident(a["id"])
        self.save()
        def found():
            found=one_match(self.discovery(voucher),"device_number",REMOTE[k])
            return found
        d=wait("validated telegram discovery "+k,found)
        assert d.get("is_bind") in (None,False,0), "discovered meter already bound"
        pc=json.loads(d["protocol_config"])
        assert pc["remote_id"]==REMOTE[k]
        n=d["device_number"]
        own["remote_id"]=REMOTE[k]
        self.evidence.setdefault("discovery",{})[k]=dict(device_number=n,remote_id=pc["remote_id"],passed=True)
        # The v1.4.10 lab may mandate a device_config id; use only a newly created per-run config.
        config_name=name+"-config"
        own["config_name"]=config_name
        self.save()
        self.t("device_config",body={"name":config_name,"device_type":"1","protocol_type":"MQTT",
            "voucher_type":"ACCESSTOKEN","device_conn_type":"B","protocol_config":"{}","description":"TP819 P010 isolated lab only"})
        dc=wait("created device config",lambda:one_match(rows(self.t("device_config",params={"page":1,"page_size":100,"name":config_name})),"name",config_name))
        own["config_id"]=cid=ident(dc["id"]);own["config_name"]=config_name
        self.save()
        pc["device_number"]=n
        self.t("device/service/access/batch",body={"service_access_id":aid,
            "device_list":[{"device_name":name,"device_number":n,"device_config_id":cid,
                            "protocol_config":json.dumps(pc,separators=(",",":"))}]})
        d2=wait("bound platform device",lambda:one_match(self.devices(aid),"name",name))
        own["device_id"]=ident(d2["id"]); self.save()
        def isbound():
            item=found()
            return item if item and item.get("is_bind") else None
        d3=wait("backend discovery bind flag",isbound)
        assert d3.get("is_bind")
        return own
    def read(self,k):
        own=self.own["fixtures"][k]
        d=one_match(self.devices(own["access_id"]),"id",own["device_id"])
        if not d or d.get("name")!=own["name"]:
            raise RuntimeError("owned device missing or renamed")
        data=rows(self.t("telemetry/datas/current/"+own["device_id"]))
        m={r.get("key"):r for r in data}
        assert not (set(m)&MISSING), "unexpected field from unrelated phase or invented energy"
        values={x:m[x].get("value") for x in KEYS if x in m}
        times={x:m[x].get("ts") for x in KEYS if x in m}
        return {"values":values,"times":times,"online":d.get("is_online"),"device_id":own["device_id"]}
    def online(self,k,phase,after=None):
        f=self.read(k)
        if str(f["online"]).lower() not in ("1","true"):
            return None
        if not all(eq(f["values"].get(key),val) for key,val in EXPECTED[k][phase].items()):
            return None
        try:
            if not all(key in f["times"] and abs(time.time()-ts(f["times"][key]))<90 for key in KEYS):
                return None
            if after and not all(ts(f["times"][key])>ts(after["times"][key]) for key in KEYS):
                return None
        except (TypeError,ValueError):
            return None
        return f
    def offline(self,k):
        f=self.read(k)
        return f if str(f["online"]).lower() in ("0","false") else None
    def history(self,k,start):
        did=self.own["fixtures"][k]["device_id"]
        data=rows(self.t("telemetry/datas/history",params={"device_id":did,"key":"power_net_w",
                "start_time":start,"end_time":int(time.time())+1}))
        good=[{"value":r.get("value"),"ts":r.get("ts")} for r in data
              if r.get("device_id")==did and r.get("key")=="power_net_w" and r.get("ts") is not None]
        old=[ts(x["ts"]) for x in good if eq(x["value"],EXPECTED[k]["baseline"]["power_net_w"])]
        new=[ts(x["ts"]) for x in good if eq(x["value"],EXPECTED[k]["recovery"]["power_net_w"])]
        if not old or not new or min(old)>=max(new):
            return None
        return {"valid":True,"point_count":len(good),"baseline_ts":min(old),"recovery_ts":max(new)}
    def counts(self):
        # log.Printf emits stderr in container, docker logs often reports stderr; read
        # both streams but only parse known counters (never save raw runtime logs).
        import subprocess
        p=subprocess.run(["docker","logs",self.stage["simulator"]],cwd=ROOT,capture_output=True,text=True,timeout=30)
        if p.returncode:
            raise RuntimeError("cannot read scoped fixture counters")
        vals={"tcp":0,"ws":0}
        for k,n in re.findall(r"p010_fixture transport=(tcp|ws) phase=\w+ samples=(\d+)",p.stdout+"\n"+p.stderr):
            vals[k]=max(vals[k],int(n))
        return vals
    def delete_owned_device(self,k):
        own=self.own["fixtures"].get(k,{})
        if own.get("device_deleted") or own.get("device_id") is None:
            return
        did=own["device_id"]
        row=one_match(self.devices(own["access_id"]),"id",did)
        if row is not None:
            assert row.get("name")==own["name"] and row.get("device_number")==own["remote_id"],"cleanup scope mismatch"
            self.t("device/"+did,method="DELETE")
        wait("owned device deleted",lambda:not one_match(self.devices(own["access_id"]),"id",did))
        own["device_deleted"]=True
        self.save()
    def cleanup(self):
        self.serviceid=ident(self.own["service_id"])
        for k,own in list(self.own["fixtures"].items()):
            self.delete_owned_device(k)
            aid=own.get("access_id")
            if aid and not own.get("access_deleted"):
                row=one_match(self.access_rows(),"id",aid)
                if row is not None:
                    assert row.get("name")==own["name"],"cleanup access scope mismatch"
                    assert not self.devices(aid),"access still has devices; refuse delete"
                    self.t("service/access/"+aid,method="DELETE")
                wait("owned access deleted",lambda:not one_match(self.access_rows(),"id",aid))
                own["access_deleted"]=True
            cid=own.get("config_id")
            if cid and not own.get("config_deleted"):
                row=one_match(rows(self.t("device_config",params={"page":1,"page_size":100,"name":own["config_name"]})),"id",cid)
                if row is not None:
                    assert row.get("name")==own["config_name"],"cleanup config scope mismatch"
                    self.t("device_config/"+cid,method="DELETE")
                wait("owned config deleted",lambda:not one_match(rows(self.t("device_config",params={"page":1,"page_size":100,"name":own["config_name"]})),"id",cid))
                own["config_deleted"]=True
            self.save()
        self.evidence["cleanup"]={"passed":True,"scope":"only trial-created device/access/config IDs; shared plugin retained"}
        self.save()
    def execute(self):
        if self.own["fixtures"]:
            raise RuntimeError("run already has owned resources; preserve evidence and use --cleanup-only")
        start=int(time.time())
        self.install()
        self.state("baseline","baseline")
        for k in ("tcp","ws"):
            self.bind(k)
        assert self.own["fixtures"]["tcp"]["device_id"]!=self.own["fixtures"]["ws"]["device_id"]
        pre={k:wait("baseline "+k,lambda k=k:self.online(k,"baseline")) for k in ("tcp","ws")}
        self.evidence["phases"]["baseline"]=pre
        second={k:wait("second fresh report "+k,lambda k=k:self.online(k,"baseline",pre[k])) for k in ("tcp","ws")}
        self.evidence["phases"]["fresh"]=second;self.save()
        self.state("failure","baseline")
        tcp_off=wait("TCP offline",lambda:self.offline("tcp"))
        ws_alive=wait("WS continues while TCP offline",lambda:self.online("ws","baseline",second["ws"]))
        time.sleep(5)
        check_off=self.offline("tcp")
        assert check_off and check_off["times"]==tcp_off["times"] and check_off["values"]==tcp_off["values"],"TCP changed telemetry while offline"
        self.evidence["phases"]["tcp_failure"]={"offline":check_off,"other_online":ws_alive};self.save()
        self.state("recovery","failure")
        tcp_ok=wait("TCP recovery",lambda:self.online("tcp","recovery",second["tcp"]))
        ws_off=wait("WS offline",lambda:self.offline("ws"))
        tcp_again=wait("TCP unaffected by WS outage",lambda:self.online("tcp","recovery",tcp_ok))
        time.sleep(5)
        check_ws=self.offline("ws")
        assert check_ws and check_ws["times"]==ws_off["times"] and check_ws["values"]==ws_off["values"],"WS changed telemetry while offline"
        self.evidence["phases"]["ws_failure"]={"offline":check_ws,"other_online":tcp_again};self.save()
        self.state("recovery","recovery")
        ws_ok=wait("WS recovery",lambda:self.online("ws","recovery",second["ws"]))
        self.evidence["phases"]["recovered"]={"tcp":tcp_again,"ws":ws_ok}
        for k in ("tcp","ws"):
            self.evidence["history"][k]=wait("real stored history "+k,lambda k=k:self.history(k,start))
        self.save()
        # Remove only TCP while WS continues. After two reconciliation intervals,
        # the simulator's TCP connection counter must stop while WS advances.
        self.delete_owned_device("tcp")
        time.sleep(12)
        before=self.counts()
        ws_pre=wait("WS still online after TCP delete",lambda:self.online("ws","recovery"))
        time.sleep(8)
        after=self.counts()
        ws_fresh=wait("WS still reporting",lambda:self.online("ws","recovery",ws_pre))
        assert before["tcp"]>0 and after["tcp"]==before["tcp"] and after["ws"]>before["ws"],"unbind worker still polling or peer stopped"
        self.evidence["unbind"]={"passed":True,"fixture_counts_before":before,"fixture_counts_after":after,"peer":ws_fresh}
        self.save()
        self.cleanup()
        self.evidence["passed"]=True
        self.evidence["completed"]=utcnow()
        self.save()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--run-id",required=True)
    p.add_argument("--confirm-isolated-lab-ready",action="store_true")
    p.add_argument("--cleanup-only",action="store_true")
    args=p.parse_args()
    if not args.confirm_isolated_lab_ready:
        p.error("lab maintainer must confirm readiness")
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]{5,24}",args.run_id)
    assert_lab()
    project_ids=run("docker","ps","--filter",f"label=com.docker.compose.project={PROJECT}","--format","{{.ID}}").splitlines()
    assert project_ids, "isolated compose containers unavailable"
    ports=[p for c in json.loads(run("docker","inspect",*project_ids))
           for bindings in (c["NetworkSettings"].get("Ports") or {}).values()
           for p in (bindings or [])]
    assert sum(x["HostIp"]=="127.0.0.1" and x["HostPort"]=="58140" for x in ports)==1, "frontend port not owned by isolated compose"
    root=(LAB/"p010-runs"/args.run_id).resolve()
    assert root.is_relative_to((LAB/"p010-runs").resolve())
    try:
        trial=Trial(root)
        if args.cleanup_only:
            trial.cleanup()
        else:
            trial.execute()
    except Exception as e:
        if 'trial' in locals():
            # preserve owned resources/evidence; explicit cleanup-only is scoped.
            trial.evidence["passed"]=False
            trial.evidence["failure_type"]=type(e).__name__
            trial.evidence["failure"]=str(e)[:200] if isinstance(e,(RuntimeError,AssertionError)) else "see failure type"
            trial.evidence["completed"]=utcnow()
            trial.save()
        raise SystemExit("P010 lab incomplete; preserve scoped evidence and inspect the first failed gate") from None
    print("P010 scoped cleanup complete" if args.cleanup_only else "P010 real isolated platform checks passed (synthetic upstream only)")

if __name__=="__main__":
    main()
