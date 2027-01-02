from datetime import timedelta
import pytest
from homeassistant.core import State, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, mock_restore_cache
from custom_components.smart_fan_remote.const import *
from custom_components.smart_fan_remote import controller as c

@pytest.fixture(autouse=True)
def _en(enable_custom_integrations, monkeypatch): monkeypatch.setattr(c,"POWER_ON_DELAY",0)

BASE={"brand":"Asia","fan_type":"quat_cay","remote":"remote.rm","command_type":"ir","code_device":"q","speed_mode":"direct","speed_count":3,"features":["nguon","tuoc_nang","tu_nhien","hen_gio"],"remember_speed":True,"press_delay":0}
POWER={"power_sensor":"sensor.w","off_watts":2,"watts":[20,30,45],"settle_time":10}

async def setup(hass, **o):
    sent=[]
    async def send(call): sent.append((call.data["command"][0], call.data.get("num_repeats",1)))
    hass.services.async_register("remote","send_command",send)
    async def sw(call): hass.states.async_set(call.data["entity_id"] if isinstance(call.data["entity_id"],str) else call.data["entity_id"][0], "on" if call.service=="turn_on" else "off")
    hass.services.async_register("switch","turn_on",sw); hass.services.async_register("switch","turn_off",sw)
    hass.states.async_set("remote.rm","on")
    e=MockConfigEntry(domain=DOMAIN,title="Quat",options={**BASE,**o}); e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    return e,sent
async def fan(hass,s,**d): await hass.services.async_call("fan",s,{"entity_id":"fan.quat",**d},blocking=True); await hass.async_block_till_done()
async def later(hass,s): async_fire_time_changed(hass,dt_util.utcnow()+timedelta(seconds=s)); await hass.async_block_till_done()
def st(hass): return hass.states.get("fan.quat")

def F(on): return {f:f in on for f in FEATURES_BY_TYPE['quat_cay']}
IRHEX="2600 0600 1234 5678 0d05"; IR="JgAGABI0VngNBQ=="; RF="sgAGABI0VngNBQ=="
async def test_codes(hass):
    e,s=await setup(hass,codes={"nguon":IR})
    await fan(hass,"turn_on"); assert s==[("b64:"+IR,1),("toc_do_1",1)]

def test_logic():
    assert normalize_code("b64:"+IR.rstrip("="),"ir")==IR==normalize_code(IRHEX,"ir")
    assert speed_presses("cycle",3,1,3)==("toc_do",1)
    assert speed_presses("cycle",0,2,3)==("toc_do",2)
    assert speed_presses("updown",2,1,5)==("giam",1)
    assert speed_presses("updown",2,4,5)==("tang",2)
    assert [detect_level(w,2,[20,30,45],1) for w in (0,2,3,24,26,44,60)]==[0,0,1,1,2,3,3]

async def test_direct(hass):
    e,s=await setup(hass)
    await fan(hass,"turn_off"); assert s==[]
    await fan(hass,"set_percentage",percentage=66); assert s==[("nguon",1),("toc_do_2",1)]; assert st(hass).attributes["percentage"]==66
    s.clear(); await fan(hass,"oscillate",oscillating=True); await fan(hass,"oscillate",oscillating=True); assert s==[("tuoc_nang",1)]
    s.clear(); await fan(hass,"set_preset_mode",preset_mode="natural"); assert s==[("tu_nhien",1)]; assert st(hass).attributes["preset_mode"]=="natural"
    await hass.services.async_call("number","set_value",{"entity_id":"number.quat_off_timer","value":30},blocking=True)
    assert hass.states.get("number.quat_off_timer").state=="30"
    s.clear(); await later(hass,1801); assert s==[("nguon",1)]; assert st(hass).state=="off"; assert hass.states.get("number.quat_off_timer").state=="0"
    s.clear(); await hass.services.async_call(DOMAIN,"sync_state",{"entity_id":"fan.quat","is_on":True,"percentage":100},blocking=True)
    assert s==[] and st(hass).attributes["speed_level"]==3
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_power(hass):
    hass.states.async_set("sensor.w","0",{"unit_of_measurement":"W"})
    e,s=await setup(hass,speed_mode="cycle",**POWER)
    hass.states.async_set("sensor.w","31",{"unit_of_measurement":"W"}); await hass.async_block_till_done()
    assert st(hass).state=="off"
    # nhiễu nhỏ không làm hoãn
    hass.states.async_set("sensor.w","31.4",{"unit_of_measurement":"W"}); await later(hass,11)
    assert st(hass).state=="on" and st(hass).attributes["speed_level"]==2
    await fan(hass,"set_percentage",percentage=33); assert s==[("toc_do",2)]
    # lệnh hụt: công suất vẫn số 2 -> trạng thái tự sửa lại
    hass.states.async_set("sensor.w","31.4",{"unit_of_measurement":"W"})  # ổ cắm báo lại sau lệnh
    await later(hass,11); assert st(hass).attributes["speed_level"]==2
    hass.states.async_set("sensor.w","unavailable"); await later(hass,30); assert st(hass).state=="on"
    hass.states.async_set("sensor.w","0.0004",{"unit_of_measurement":"kW"}); await later(hass,30); assert st(hass).state=="off"

async def test_cut_power_ceiling(hass):
    hass.states.async_set("switch.p","off")
    e,s=await setup(hass,fan_type="quat_tran",features=["thuan","nguoc","den"],power_switch="switch.p")
    await fan(hass,"turn_on"); assert s==[("toc_do_1",1)] and hass.states.is_state("switch.p","on")
    await hass.services.async_call("light","turn_on",{"entity_id":"light.quat_light"},blocking=True)
    await fan(hass,"set_direction",direction="reverse"); assert s[-2:]==[("den",1),("nguoc",1)]
    await fan(hass,"turn_off"); assert hass.states.is_state("switch.p","off") and hass.states.is_state("light.quat_light","off")
    # người khác bật/tắt công tắc tường
    await fan(hass,"turn_on"); hass.states.async_set("switch.p","off"); await hass.async_block_till_done(); assert st(hass).state=="off"

async def test_send_error_keeps_state(hass):
    e,s=await setup(hass)
    async def bad(call): raise HomeAssistantError("x")
    hass.services.async_register("remote","send_command",bad)
    with pytest.raises(HomeAssistantError): await fan(hass,"turn_on")
    assert st(hass).state=="off"

@pytest.mark.parametrize("delta,calls,state",[(30,[],"on"),(-30,[("nguon",1)],"off")])
async def test_restore(hass,delta,calls,state):
    end=(dt_util.utcnow()+timedelta(minutes=delta)).isoformat()
    mock_restore_cache(hass,[State("fan.quat","on",{"speed_level":3,"oscillating":True}),State("number.quat_off_timer","30",{"end":end})])
    e,s=await setup(hass)
    assert s==calls and st(hass).state==state and st(hass).attributes["speed_level"]==3
    assert (hass.states.get("number.quat_off_timer").state!="0")==(delta>0)

async def test_flows(hass):
    hass.states.async_set("sensor.w","21"); hass.states.async_set("remote.rm","on")
    f=hass.config_entries.flow; r=await f.async_init(DOMAIN,context={"source":"user"})
    r=await f.async_configure(r["flow_id"],{"name":"Quat"}); assert r["step_id"]=="device"
    r=await f.async_configure(r["flow_id"],{"brand":"Hãng lạ","model":"F-409M","fan_type":"quat_cay","remote":"remote.rm","command_type":"ir"}); assert r["step_id"]=="control"
    ctl={"speed_mode":"updown","speed_count":2,"features":F(["tuoc_nang"]),"remember_speed":True,"press_delay":0.5,"power_sensor":"sensor.w"}
    r=await f.async_configure(r["flow_id"],ctl); assert r["errors"]=={"base":"no_way_to_turn_off"}
    r=await f.async_configure(r["flow_id"],{**ctl,"features":F(["tuoc_nang","nguon"])}); assert r["step_id"]=="power"
    w={"off_watts":2,"watts_1":30,"watts_2":20,"settle_time":15}
    r=await f.async_configure(r["flow_id"],w); assert r["errors"]=={"base":"watts_not_ascending"}
    r=await f.async_configure(r["flow_id"],{**w,"watts_2":40}); assert r["step_id"]=="codes"
    r=await f.async_configure(r["flow_id"],{"tang":"xin chao","nguon":RF}); assert r["errors"]=={"tang":"invalid_code","nguon":"wrong_code_type"}
    r=await f.async_configure(r["flow_id"],{"tang":IRHEX,"giam":" "}); assert r["type"]=="create_entry"; await hass.async_block_till_done()
    e=r["result"]; from homeassistant.helpers import device_registry as dr
    model=lambda: dr.async_entries_for_config_entry(dr.async_get(hass),e.entry_id)[0].model
    assert model()=="F-409M"; assert e.options["code_device"]=="quat" and e.options["watts"]==[30,40]
    o=hass.config_entries.options; r=await o.async_init(e.entry_id); assert r["type"]=="menu"
    r=await o.async_configure(r["flow_id"],{"next_step_id":"device"})
    r=await o.async_configure(r["flow_id"],{"brand":"KDK","fan_type":"quat_cay","remote":"remote.rm","command_type":"ir","code_device":"quat"})
    r=await o.async_configure(r["flow_id"],{k:v for k,v in {**ctl,"features":F(["tat"])}.items() if k!="power_sensor"}); r=await o.async_configure(r["flow_id"],{}); assert r["type"]=="create_entry"
    await hass.async_block_till_done(); assert "power_sensor" not in e.options and "watts" not in e.options
    assert st(hass).attributes["assumed_state"] is True and model()=="Stand fan"

async def test_toggle_features(hass):
    e,s=await setup(hass,codes={"tuoc_nang":IR,"nguon":IR}); reg=er.async_get(hass); o=hass.config_entries.options
    async def step(name,data):
        r=await o.async_init(e.entry_id); r=await o.async_configure(r["flow_id"],{"next_step_id":name}); r=await o.async_configure(r["flow_id"],data); await hass.async_block_till_done(); return r
    r=await step("features",F([])); assert r["errors"]=={"base":"no_way_to_turn_off"}
    r=await step("features",F(["nguon"])); assert r["type"]=="create_entry"
    assert reg.async_get("number.quat_off_timer") is None and hass.states.get("number.quat_off_timer") is None
    assert st(hass).attributes["supported_features"]==49
    await step("codes",{}); assert e.options["codes"]=={"tuoc_nang":IR}
    await step("features",F(["nguon","tuoc_nang","hen_gio"]))
    assert hass.states.get("number.quat_off_timer"); await fan(hass,"oscillate",oscillating=True); assert s==[("b64:"+IR,1)]

PLUG={"in_use":0,"load_power":0,"power_consumed":None,"voltage":3.6,"battery_level":100.0}

async def test_power_attribute(hass):
    """Ổ cắm vừa là công tắc nguồn vừa chứa công suất trong thuộc tính."""
    assert power_attributes({"power_consumed":5.0,"voltage":220,**PLUG,"load_power":3})[0]=="load_power"
    assert power_attributes({"switch.on":True,"power_consumption.power_consumption":9,"power_consumption.electric_power":4})[0]=="power_consumption.electric_power"
    hass.states.async_set("switch.p","unknown",PLUG)
    e,s=await setup(hass,power_switch="switch.p",**{**POWER,"power_sensor":"switch.p"},power_attribute="load_power")
    on=[]
    async def sw(call): on.append(1); hass.states.async_set("switch.p","on",PLUG)
    hass.services.async_register("switch","turn_on",sw)
    await fan(hass,"turn_on"); assert on==[1] and s==[("nguon",1),("toc_do_1",1)]  # trạng thái unknown vẫn bật ổ cắm
    hass.states.async_set("switch.p","on",{**PLUG,"load_power":44}); await hass.async_block_till_done(); await later(hass,11)
    assert st(hass).state=="on" and st(hass).attributes["speed_level"]==3
    hass.states.async_set("switch.p","on",{**PLUG,"load_power":None}); await hass.async_block_till_done(); await later(hass,30); assert st(hass).state=="on"
    hass.states.async_set("switch.p","on",PLUG); await hass.async_block_till_done(); await later(hass,60); assert st(hass).state=="off"

async def test_power_attribute_flow(hass):
    hass.states.async_set("remote.rm","on"); hass.states.async_set("switch.p","unknown",PLUG); hass.states.async_set("switch.x","on",{"friendly_name":"x"})
    f=hass.config_entries.flow; r=await f.async_init(DOMAIN,context={"source":"user"})
    r=await f.async_configure(r["flow_id"],{"name":"Quat"}); r=await f.async_configure(r["flow_id"],{"brand":"A","fan_type":"quat_cay","remote":"remote.rm","command_type":"ir"})
    ctl={"speed_mode":"direct","speed_count":2,"features":F(["nguon"]),"remember_speed":True,"press_delay":0.5,"power_switch":"switch.p"}
    r=await f.async_configure(r["flow_id"],{**ctl,"power_sensor":"switch.x"}); assert r["errors"]=={"power_sensor":"no_power_attribute"}
    r=await f.async_configure(r["flow_id"],{**ctl,"power_sensor":"switch.p"}); assert r["step_id"]=="power"
    r=await f.async_configure(r["flow_id"],{"off_watts":2,"watts_1":20,"watts_2":30,"settle_time":5}); assert r["step_id"]=="codes"
    r=await f.async_configure(r["flow_id"],{}); assert r["result"].options["power_attribute"]=="load_power"

async def test_rf_needs_pro(hass):
    from homeassistant.helpers import device_registry as dr
    b=MockConfigEntry(domain="broadlink"); b.add_to_hass(hass); D=dr.async_get(hass); E=er.async_get(hass)
    for n,pro in (("mini",False),("pro",True)):
        dev=D.async_get_or_create(config_entry_id=b.entry_id,identifiers={("broadlink",n)})
        E.async_get_or_create("remote","broadlink",n,suggested_object_id=n,config_entry=b,device_id=dev.id)
        if pro: E.async_get_or_create("radio_frequency","broadlink",n,config_entry=b,device_id=dev.id)
    f=hass.config_entries.flow; r=await f.async_init(DOMAIN,context={"source":"user"}); r=await f.async_configure(r["flow_id"],{"name":"Q"})
    d={"brand":"A","fan_type":"quat_tran","command_type":"rf"}
    r=await f.async_configure(r["flow_id"],{**d,"remote":"remote.mini"}); assert r["errors"]=={"remote":"rf_not_supported"}
    r=await f.async_configure(r["flow_id"],{**d,"remote":"remote.pro"}); assert r["step_id"]=="control"

async def test_migrate_direction(hass):
    hass.states.async_set("remote.rm","on")
    e=MockConfigEntry(domain=DOMAIN,title="Quat",version=1,minor_version=1,options={**BASE,"fan_type":"quat_tran","features":["nguon","dao_chieu_2"]}); e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id); assert e.options["features"]==["nguon","thuan","nguoc"] and e.minor_version==2

async def test_direction_needs_both_buttons(hass):
    hass.states.async_set("remote.rm","on"); f=hass.config_entries.flow; r=await f.async_init(DOMAIN,context={"source":"user"})
    r=await f.async_configure(r["flow_id"],{"name":"Q"}); r=await f.async_configure(r["flow_id"],{"brand":"A","fan_type":"quat_tran","remote":"remote.rm","command_type":"rf"})
    c=lambda on:{"speed_mode":"direct","speed_count":6,"remember_speed":True,"press_delay":0.5,"features":{k:k in on for k in FEATURES_BY_TYPE["quat_tran"]}}
    r=await f.async_configure(r["flow_id"],c(["tat","thuan"])); assert r["errors"]=={"base":"direction_pair"}
    r=await f.async_configure(r["flow_id"],c(["tat","thuan","nguoc"])); assert r["step_id"]=="codes" and {"thuan","nguoc"}<={str(k) for k in r["data_schema"].schema}

async def test_code_sets_are_listed(hass, hass_storage):
    er.async_get(hass).async_get_or_create("remote","broadlink","aabb",suggested_object_id="rm"); hass.states.async_set("remote.rm","on")
    key="broadlink_remote_aabb_codes"; full={f"toc_do_{i}":RF for i in range(1,7)}|{"thuan":RF,"nguoc":RF,"tu_nhien":RF}
    hass_storage[key]={"version":1,"key":key,"data":{"rem_cua":{"mo":RF},"quat_tran_pb":{"thuan":RF},"quat_tran_pk":full}}
    f=hass.config_entries.flow; r=await f.async_init(DOMAIN,context={"source":"user"}); r=await f.async_configure(r["flow_id"],{"name":"Q"})
    assert [o["value"] for o in r["data_schema"].schema["code_device"].config["options"]]==["quat_tran_pk","quat_tran_pb"]
    r=await f.async_configure(r["flow_id"],{"brand":"A","fan_type":"quat_tran","remote":"remote.rm","command_type":"rf","code_device":"quat_tran_pk"})
    r=await f.async_configure(r["flow_id"],{"speed_mode":"direct","speed_count":6,"remember_speed":True,"press_delay":0.5,"features":{k:k in("tat","thuan","nguoc","tu_nhien") for k in FEATURES_BY_TYPE["quat_tran"]}})
    filled={str(k) for k in r["data_schema"].schema if (k.description or {}).get("suggested_value") and not str(k).startswith("learn_")}
    assert filled==set(full)

import asyncio, base64
from types import SimpleNamespace
from broadlink_async.exceptions import NetworkTimeoutError, ReadError
from custom_components.smart_fan_remote import learning as L
def rf(bits, noise=0):
    """Gói RF kiểu thật: khung 24 bit lặp lại, độ dài xung lệch nhẹ."""
    f=[x for b in bits for x in ((25+noise,8) if b=="1" else (8,25-noise))]; body=bytes(([*f[:-1],251])*6)
    return bytes([0xB2,0])+len(body).to_bytes(2,"little")+body+b"\0\5\xdc"
A,B=rf("101100111000101011110001"),rf("101100111000101011110010")
def test_signature():
    assert signature(A)==signature(rf("101100111000101011110001",1))!=signature(B) and len(signature(A))==47

class Api:
    """Cục RM Pro giả: mỗi lần vào chế độ học thì nhận được mã kế tiếp."""
    def __init__(s,script): s.script,s.armed,s.cancelled=list(script),[],0
    async def enter_learning(s): s.armed.append("ir")
    async def find_rf_packet(s,f): s.armed.append(f)
    async def cancel_learning(s): s.cancelled+=1
    async def check_data(s):
        x=s.script.pop(0) if s.script else ReadError(-5)
        if isinstance(x,Exception): raise x
        return x
def broadlink(hass,script,monkeypatch,timeout=30):
    b=MockConfigEntry(domain="broadlink"); b.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("remote","broadlink","aabb",suggested_object_id="rm",config_entry=b)
    api=Api(script)
    async def req(fn,*a): return await fn(*a)
    hass.data["broadlink"]=SimpleNamespace(devices={b.entry_id:SimpleNamespace(api=api,async_request=req)}); hass.states.async_set("remote.rm","on")
    monkeypatch.setattr(L,"POLL",0); monkeypatch.setattr(L,"TIMEOUT",timeout); return api

async def test_learn_code(hass,monkeypatch):
    api=broadlink(hass,[ReadError(-5),NetworkTimeoutError(-4000),A,A,B],monkeypatch)
    a=await L.learn_code(hass,"remote.rm","rf",433.92); assert base64.b64decode(a)==A and api.armed==[433.92]*2 and api.cancelled==1
    # vẫn còn giữ nút trước: bỏ qua, chờ nút mới
    assert base64.b64decode(await L.learn_code(hass,"remote.rm","rf",433.92,a))==B
    monkeypatch.setattr(L,"TIMEOUT",0.05)
    with pytest.raises(L.LearnError) as x: await L.learn_code(hass,"remote.rm","ir",0)
    assert x.value.key=="no_signal_ir" and api.cancelled==3
    with pytest.raises(L.LearnError): await L.learn_code(hass,"remote.other","ir",0)

async def test_learn_in_new_fan_flow(hass,monkeypatch):
    api=broadlink(hass,[A,B],monkeypatch); f=hass.config_entries.flow
    async def run(r):
        for _ in range(8):
            if r["type"]!="progress": break
            await hass.async_block_till_done(); await asyncio.sleep(.06); r=await f.async_configure(r["flow_id"])
        return r
    r=await f.async_init(DOMAIN,context={"source":"user"}); r=await f.async_configure(r["flow_id"],{"name":"Q"})
    d={"brand":"A","fan_type":"quat_cay","remote":"remote.rm","command_type":"rf"}
    monkeypatch.setattr("custom_components.smart_fan_remote.config_flow.SettingsSteps._rf_unsupported",lambda *a:False)
    r=await f.async_configure(r["flow_id"],{**d,"rf_frequency":"abc"}); assert r["errors"]=={"rf_frequency":"invalid_frequency"}
    r=await f.async_configure(r["flow_id"],{**d,"rf_frequency":"315"})
    r=await f.async_configure(r["flow_id"],{"speed_mode":"updown","speed_count":2,"features":F(["nguon"]),"remember_speed":True,"press_delay":0.5})
    r=await f.async_configure(r["flow_id"],{"giam":"sai","learn_nguon":True}); assert r["errors"]=={"giam":"invalid_code"} and not api.armed
    monkeypatch.setattr(L,"TIMEOUT",0.05)
    r=await f.async_configure(r["flow_id"],{"learn_nguon":True,"learn_tang":True,"learn_giam":True}); assert r["progress_action"]=="press_rf"
    r=await run(r); assert r["errors"]=={"base":"no_signal_rf"} and r["description_placeholders"]["frequency"]=="315" and set(api.armed)=={315.0}
    k=lambda n:[x for x in r["data_schema"].schema if str(x)==n][0]
    assert k("nguon").description["suggested_value"]==base64.b64encode(A).decode() and k("tang").description and k("learn_giam").default() is True and k("learn_nguon").default() is False
    api.script=[rf("1"*24)]; monkeypatch.setattr(L,"TIMEOUT",5)
    r=await run(await f.async_configure(r["flow_id"],{**{n:k(n).description["suggested_value"] for n in("nguon","tang")},"learn_giam":True})); assert not r["errors"] and "✅" in r["description_placeholders"]["learned"]
    r=await f.async_configure(r["flow_id"],{n:k(n).description["suggested_value"] for n in("nguon","tang","giam")}); assert r["type"]=="create_entry" and set(r["result"].options["codes"])=={"nguon","tang","giam"}

async def test_relearn_and_close(hass,monkeypatch):
    api=broadlink(hass,[A],monkeypatch); e,_=await setup(hass,command_type="rf",codes={"nguon":"cũ"}); o=hass.config_entries.options
    r=await o.async_init(e.entry_id); r=await o.async_configure(r["flow_id"],{"next_step_id":"codes"}); 
    r=await o.async_configure(r["flow_id"],{"learn_nguon":True,"learn_toc_do_1":True})
    for _ in range(20): await asyncio.sleep(0.005)
    n=api.cancelled; o.async_abort(r["flow_id"]); await hass.async_block_till_done()
    assert api.cancelled==n+1 and e.options["codes"]=={"nguon":base64.b64encode(A).decode()}  # nút đã học được lưu, đóng cửa sổ thì ngừng học


async def test_screen_wake(hass, monkeypatch):
    """Chỉ bấm đánh thức khi quạt đang chạy và đã quá thời gian tắt màn hình."""
    sent=[]
    now=[1000.0]
    monkeypatch.setattr(c.FanController,"_now",lambda self: now[0])
    e,_=await setup(hass,speed_mode="updown",speed_count=6,wake_after=60,codes={})
    async def send(call): sent.append((call.data["command"],call.data["num_repeats"]))
    hass.services.async_register("remote","send_command",send)
    async def go(s,**d): sent.clear(); await fan(hass,s,**d); return list(sent)
    assert await go("turn_on")==[(["nguon"],1)]  # quạt đang tắt: không đánh thức
    now[0]+=59; assert await go("set_percentage",percentage=50)==[(["tang"],2)]  # 1 -> 3, màn hình còn sáng
    now[0]+=60; assert await go("set_percentage",percentage=33)==[(["giam"],2)]  # 3 -> 2, thêm 1 lần đánh thức
    now[0]+=10; assert await go("set_percentage",percentage=16)==[(["giam"],1)]  # về số 1 không bấm dư
    now[0]+=61; assert await go("oscillate",oscillating=True)==[(["tang","tuoc_nang"],1)]
    now[0]+=61; assert await go("turn_off")==[(["tang","nguon"],1)]
    now[0]+=500; assert await go("turn_on")==[(["nguon"],1)]
    await go("turn_off"); now[0]+=500
    c_=e.runtime_data; c_.is_on=True; c_._last_press=None  # sau khi HA khởi động lại
    assert (await go("turn_off"))[0][0]==["tang","nguon"]

def test_wake_command():
    assert [wake_command(m,"nguon",4) for m in ("direct","updown","cycle")]==["toc_do_4","tang","toc_do"]
    assert wake_command("direct","toc_do_2",4)=="toc_do_2"

async def test_power_on_off_only(hass):
    """Không khai báo W từng số: công suất chỉ sửa trạng thái bật/tắt, giữ nguyên số."""
    hass.states.async_set("sensor.w","0",{"unit_of_measurement":"W"})
    e,s=await setup(hass,**{**POWER,"watts":[]})
    await fan(hass,"set_percentage",percentage=100); assert st(hass).attributes["speed_level"]==3
    hass.states.async_set("sensor.w","9",{"unit_of_measurement":"W"}); await hass.async_block_till_done(); await later(hass,11)
    assert st(hass).state=="on" and st(hass).attributes["speed_level"]==3
    hass.states.async_set("sensor.w","0.6",{"unit_of_measurement":"W"}); await hass.async_block_till_done(); await later(hass,11)
    assert st(hass).state=="off"


MIDEA=[9,9.6,9.6,38.3,40,46]
def test_detect_groups():
    d=lambda w,cur: detect_level(w,3,MIDEA,cur)
    assert [d(9.6,i) for i in (1,2,3)]==[1,2,3]  # cùng nhóm: giữ số
    assert [d(w,5) for w in (38.33,41.81)]==[5,5]==[d(38.33,5),d(41.81,5)] and d(41.81,4)==4
    assert d(0.6,6)==0 and d(9,6)==1 and d(38.33,6)==4 and d(46,2)==6 and d(50.6,5)==6

async def test_hand_remote_and_slow_plug(hass):
    """Số đo cũ hơn lệnh cuối bị bỏ qua; số đo mới thì kéo trạng thái theo."""
    w=lambda v: hass.states.async_set("sensor.w",v,{"unit_of_measurement":"W"})
    w("46"); e,s=await setup(hass,**{**POWER,"off_watts":3,"watts":MIDEA,"speed_count":6,"speed_mode":"updown"})
    await later(hass,11); assert st(hass).attributes["speed_level"]==6
    await fan(hass,"turn_off"); await later(hass,11); assert st(hass).state=="off"  # ổ cắm còn báo 46 W
    w("0.57"); await hass.async_block_till_done(); await later(hass,11); assert st(hass).state=="off"
    w("38.33"); await hass.async_block_till_done(); await later(hass,11)  # bật bằng remote tay
    assert st(hass).state=="on" and st(hass).attributes["speed_level"]==4
    w("9.1"); await hass.async_block_till_done(); await later(hass,11); assert st(hass).attributes["speed_level"]==1
