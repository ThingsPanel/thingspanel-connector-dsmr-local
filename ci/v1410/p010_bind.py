#!/usr/bin/env python3
from lab_api import *
import hashlib
admin,tenant=init()
installation=next(e['installation'] for e in api('GET','/api/v1/plugin/catalog',admin) if e['id']=='dsmr-local')
assert installation['state']=='enabled'
plugin=api('GET','/api/v1/service/plugin/info',tenant,query={'service_identifier':'dsmr-local'})
pid=plugin['id']
form=api('GET','/api/v1/service/access/voucher/form',tenant,query={'service_plugin_id':pid})
assert 'transport' in json.dumps(form)
keys={'power_import_w':'W','power_export_w':'W','power_net_w':'W','energy_import_kwh':'kWh','current_l1_a':'A','voltage_l1_v':'V'}
state={}
for task,transport,port,raw,baseline,recovery in [
 ('TCP','tcp',1502,'54503831392D503031302D544350',[1250,0,1250,3.5,5,230],[500,100,400,3.75,2,232]),
 ('WS','ws',8080,'54503831392D503031302D5753',[125,250,-125,7.25,0,231],[50,400,-350,7.75,0,233])]:
    name='TP819-LAB-P010-'+task
    expected_id='p1-'+hashlib.sha256(('equipment:'+raw).encode()).hexdigest()[:32]
    voucher=json.dumps({'host':'172.31.219.240','transport':transport,'port':port,'interval_seconds':5,'timeout_seconds':4})
    aid=api('POST','/api/v1/service/access',tenant,{'name':name,'service_plugin_id':pid,'voucher':voucher})['id']
    records=api('GET','/api/v1/service/access/device/list',tenant,query={'voucher':voucher,'page':1,'page_size':10})['list']
    assert len(records)==1
    discovered=records[0]; config=json.loads(discovered['protocol_config'])
    assert discovered['device_number']==expected_id==config['device_number']==config['remote_id'] and not discovered.get('is_bind',False)
    template=api('POST','/api/v1/device/template',tenant,{'name':name,'description':'synthetic read-only DSMR test'})
    if isinstance(template,dict) and template.get('id'):
        tid=template['id']
    else:
        hits=[x for x in api('GET','/api/v1/device/template',tenant,query={'name':name,'page':1,'page_size':10})['list'] if x.get('name')==name]
        assert len(hits)==1
        tid=hits[0]['id']
    for k,u in keys.items():
        api('POST','/api/v1/device/model/telemetry',tenant,{'data_identifier':k,'data_name':k,'unit':u,'data_type':'Number','read_write_flag':'R','description':'Synthetic fixture field','device_template_id':tid})
    cid=api('POST','/api/v1/device_config',tenant,{'name':name+'-config','device_type':'1','protocol_type':'MQTT','device_conn_type':'B','device_template_id':tid})['id']
    result=api('POST','/api/v1/device/service/access/batch',tenant,{'service_access_id':aid,'device_list':[{'device_name':name,'device_number':expected_id,'device_config_id':cid,'protocol_config':discovered['protocol_config']}]})
    if isinstance(result,list) and len(result)==1:
        d=result[0]
    else:
        hits=[r for r in api('GET','/api/v1/device/list',tenant,query={'name':name,'page':1,'page_size':10})['list'] if r.get('name')==name]
        assert len(hits)==1
        d=hits[0]
    state[task]={'device_id':d['id'],'device_number':expected_id,'voucher':voucher,'expected':dict(zip(keys,baseline)),'recovery':dict(zip(keys,recovery))}
    save_private('p010-bound-ids.json',state)
assert state['TCP']['device_id']!=state['WS']['device_id']
print('BIND COMPLETE')
