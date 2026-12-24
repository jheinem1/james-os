#!/usr/bin/python3
import glob,json,os,shlex,subprocess,sys,tempfile,time,traceback
from pathlib import Path
from paths import RESULTS
sys.path.extend(glob.glob(str(Path.home()/'.local/share/uv/tools/kwin-mcp/lib/python*/site-packages')))
from kwin_mcp.core import AutomationEngine
from kwin_mcp.session import Session,SessionConfig
from kwin_mcp.input import InputBackend
from kwin_mcp.screenshot import capture_output_dbus, capture_screenshot_dbus
ROOT=Path(__file__).resolve().parents[2]
from private_bus_guard import establish_private_bus_marker
from runtime_target import PLUGIN_PATH, check_plugin, python_bindings
from virtual_outputs import seed_dual_4k, verify_dual_4k
DUAL_4K=os.environ.get('PERIPHERY_TEST_DUAL_4K')=='1'
PARENT_BUS=os.environ.get('DBUS_SESSION_BUS_ADDRESS','')
OUT=Path(os.environ.get('PERIPHERY_ARTIFACT_DIR',str(RESULTS/'ordinary')));OUT.mkdir(parents=True,exist_ok=True);(OUT/'clients').mkdir(exist_ok=True)
runtime=tempfile.TemporaryDirectory(prefix='periphery-native-')
os.environ['XDG_RUNTIME_DIR']=runtime.name
engine=AutomationEngine()
def dbus(path,method,*args):
 return subprocess.check_output(['/usr/bin/qdbus-qt6','--bus',engine._session.info.dbus_address,'org.kde.KWin',path,method,*map(str,args)],env=engine._session_env(),text=True,timeout=10).strip()
def script(code,name='periphery-test'):
 p=OUT/(name+'.js');p.write_text(code)
 sid=dbus('/Scripting','org.kde.kwin.Scripting.loadScript',str(p),name)
 try:return dbus('/Scripting/Script'+sid,'org.kde.kwin.Script.run')
 finally:dbus('/Scripting','org.kde.kwin.Scripting.unloadScript',name)
class PreviewSession(Session):
 def launch_app(self,command,extra_env=None):
  if command[0]=='/usr/bin/python3':
   extra_env={**(extra_env or {}),**python_bindings()}
  return super().launch_app(command,extra_env=extra_env)
 def _build_wrapper_script(self,config,at_spi_launcher):
  count=int(os.environ.get('PERIPHERY_TEST_OUTPUTS','1'))
  if count not in (1,2):raise ValueError('test supports only one or two virtual outputs')
  if DUAL_4K:
   if not config.isolate_home:raise ValueError('dual 4K requires an isolated test home')
   seed_dual_4k(self._home_dir,count)
  return super()._build_wrapper_script(config,at_spi_launcher).replace('kwin_wayland --virtual',f'kwin_wayland --virtual --output-count {count}')
def setup(clean=False):
 check_plugin()
 engine._session=PreviewSession()
 width,height=(3840,2160) if DUAL_4K else (1600,1000)
 info=engine._session.start(SessionConfig(screen_width=width,screen_height=height,isolate_home=True,extra_env={'PERIPHERY_NATIVE_MULTI_OUTPUT':os.environ.get('PERIPHERY_NATIVE_MULTI_OUTPUT','0'),'PERIPHERY_NATIVE_TEST':'1','PERIPHERY_NATIVE_CLEAN_DEMO':'1' if clean else '0','PERIPHERY_NATIVE_STATE':str(OUT/'state.json'),'QT_PLUGIN_PATH':PLUGIN_PATH}))
 establish_private_bus_marker(runtime.name,info.dbus_address,forbidden_addresses=(PARENT_BUS,))
 time.sleep(.5);engine._input=InputBackend(info.dbus_address)
 print(json.dumps({'startup':{'kwin_pid':info.kwin_pid,'socket':info.wayland_socket,'bus':info.dbus_address}}),flush=True)
 engine.launch_app('/usr/bin/python3 '+str(ROOT/'native/tests/background.py')+' --state '+str(OUT/'state.json')+(' --clean' if clean else ''))
 for kind in ['notes','controls','reference']:
  command=('/usr/bin/python3 '+str(ROOT/'native/tests/clean_demo_client.py')+' --kind '+kind+' --state-dir '+str(OUT/'clients')) if clean else ('/usr/bin/python3 '+str(ROOT/'src/demo_client.py')+' --kind '+kind+' --context native --state-dir '+str(OUT/'clients'))
  engine.launch_app(command)
 time.sleep(2)
 if clean:
  positions={'notes':[475,200],'controls':[530,270],'reference':[1150,200]}
  placements={}
  for app in info.apps.values():
   for kind,xy in positions.items():
    if '--kind '+kind in app.command:placements[str(app.pid)]=xy
  script('var ps='+json.dumps(placements)+";workspace.windowList().forEach(function(w){var r=w.frameGeometry,p=ps[String(w.pid)];if(w.caption.indexOf('Native Background')>=0)w.keepBelow=true;if(p)w.frameGeometry={x:p[0],y:p[1],width:r.width,height:r.height};});")
 else:
  script("var ws=workspace.windowList();for(var i=0;i<ws.length;i++){var w=ws[i],r=w.frameGeometry;if(w.caption.indexOf('Native Background')>=0){w.keepBelow=true;}else if(w.caption.indexOf('Notes')>=0){w.frameGeometry={x:475,y:200,width:r.width,height:r.height};}else if(w.caption.indexOf('Controls')>=0){w.frameGeometry={x:530,y:270,width:r.width,height:r.height};}else if(w.caption.indexOf('Reference')>=0){w.frameGeometry={x:1150,y:200,width:r.width,height:r.height};}}")
 if os.environ.get('PERIPHERY_NATIVE_MULTI_OUTPUT')=='1':
  # Center both windows on their respective logical outputs.
  script("var width="+str(1920 if DUAL_4K else 1600)+";workspace.windowList().forEach(w=>{if(w.caption.indexOf('Reference')>=0||w.caption.indexOf('Controls')>=0){var r=w.frameGeometry;w.frameGeometry={x:Math.round((w.caption.indexOf('Reference')>=0?1.5:0.5)*width-r.width/2),y:270,width:r.width,height:r.height};}});")
 if not clean:
  # Match run-preview.sh. Notes overlaps Controls and may have mapped last.
  script("workspace.windowList().forEach(w=>{if(w.caption==='Periphery · Controls')workspace.activeWindow=w;});")
 time.sleep(.5)
 if DUAL_4K:
  verify_dual_4k(dbus('/KWin','org.kde.KWin.supportInformation'),info.dbus_address,OUT)
 else:
  capture_screenshot_dbus(info.dbus_address,OUT/'00-before-effect.png')
 return {'load':dbus('/Effects','org.kde.kwin.Effects.loadEffect','periphery_native'),'apps':[{'pid':a.pid,'command':a.command} for a in info.apps.values()]}
def main():
 for line in sys.stdin:
  try:
   o=json.loads(line);method=o['method']
   if method=='setup':r=setup(o.get('clean',False))
   elif method=='dbus':r=dbus(*o['args'])
   elif method=='script':r=script(o['code'])
   elif method=='capture':r=str(capture_screenshot_dbus(engine._session.info.dbus_address,OUT/o['name']))
   elif method=='capture-counter':r=str(capture_output_dbus(engine._session.info.dbus_address,'Virtual-1',OUT/'counter.png'))
   elif method=='log':r=engine._session._read_startup_log()[-12000:]
   elif method=='alive':r={'kwin':engine._session.is_running,'apps':{str(a.pid):a.process.poll() for a in engine._session.info.apps.values()}}
   else:r=getattr(engine,method)(**o.get('args',{}))
   print(json.dumps({'result':r}),flush=True)
  except Exception: print(json.dumps({'error':traceback.format_exc()}),flush=True)
def teardown():
 if engine._session:
  (OUT/'kwin.log').write_text(engine._session._read_startup_log())
  engine.session_stop()
 runtime.cleanup()

if __name__ == '__main__':
 try:main()
 finally:teardown()
