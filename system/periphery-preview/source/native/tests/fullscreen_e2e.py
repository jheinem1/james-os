#!/usr/bin/python3
"""Fullscreen/gesture regression in a private virtual KWin, never the host seat."""
import argparse,json,os,queue,subprocess,sys,threading,time,traceback
from pathlib import Path
from paths import RESULTS
HERE=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--dual-4k',action='store_true',help='only test the two-output safety gate at 2x')
dual_4k=parser.parse_args().dual_4k
OUT=RESULTS/('fullscreen-4k' if dual_4k else 'fullscreen');OUT.mkdir(parents=True,exist_ok=True)
results=[]
def run(outputs):
 out=OUT/str(outputs);out.mkdir(exist_ok=True)
 proc=subprocess.Popen([sys.executable,str(HERE/'driver.py')],env=dict(os.environ,PERIPHERY_ARTIFACT_DIR=str(out),PERIPHERY_TEST_OUTPUTS=str(outputs),PERIPHERY_NATIVE_MULTI_OUTPUT='0',PERIPHERY_TEST_DUAL_4K=str(int(dual_4k))),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
 q=queue.Queue()
 def reader():
  for line in proc.stdout:
   try:q.put(json.loads(line))
   except ValueError:print(line.strip(),flush=True)
 threading.Thread(target=reader,daemon=True).start()
 def call(method,**args):
  proc.stdin.write(json.dumps(dict(method=method,**args))+'\n');proc.stdin.flush()
  while True:
   r=q.get(timeout=45)
   if 'error' in r:raise RuntimeError(r['error'])
   if 'result' in r:return r['result']
 def engine(method,**args):return call(method,args=args)
 def state():return json.loads((out/'state.json').read_text())
 def frame():return next(w for w in state()['windows'] if 'Controls' in w['title'])
 def wait(fn):
  until=time.monotonic()+8
  while time.monotonic()<until:
   try:
    if fn():return
   except (OSError,ValueError,StopIteration):pass
   time.sleep(.05)
  raise AssertionError(state())
 def script(code):return call('script',code=code)
 def fs(value):script("workspace.windowList().forEach(w=>{if(w.caption.indexOf('Controls')>=0)w.fullScreen="+str(value).lower()+";});")
 def check(name):results.append(dict(test=name,passed=True,outputs=outputs));print('PASS',name,flush=True)
 try:
  assert call('setup')['load']=='true'
  wait(lambda:len(state()['windows'])==3)
  if outputs==2:
   wait(lambda:state()['suspended'] and not state()['intercepting'])
   assert state()['suspendReason']=='unsupported-output-count'
   assert state()['width']==(3840 if dual_4k else 3200)
   check('two-output configuration fails closed without pointer interception')
   fs(True);wait(lambda:state()['suspendReason']=='fullscreen');fs(False)
   wait(lambda:state()['suspendReason']=='unsupported-output-count')
   check('fullscreen exit does not bypass two-output safety gate')
   return
  wait(lambda:state()['intercepting'] and not state()['suspended'])
  f=frame();saved={k:f[k] for k in ('x','y','scale','focusAnchorX','focusAnchorY')}
  fs(True);wait(lambda:state()['suspended'] and not state()['intercepting'])
  assert state()['suspendReason']=='fullscreen'
  fs(False);wait(lambda:not state()['suspended'] and state()['intercepting'])
  assert {k:frame()[k] for k in saved}==saved,(saved,frame())
  check('fullscreen enter/exit restores exact placement and native input handoff')
  f=frame();engine('mouse_button_down',x=round(f['titlebarX']+30),y=round(f['titlebarY']+10))
  wait(lambda:frame()['dragging']);fs(True)
  wait(lambda:state()['suspended'] and not frame()['dragging'])
  assert state()['intercepting']
  engine('mouse_button_up',button='left');wait(lambda:not state()['intercepting'])
  assert state()['forwardedButtons']==0 and state()['suppressedButtons']==0
  fs(False);wait(lambda:state()['intercepting'] and not state()['suspended'])
  check('fullscreen cancels titlebar drag and drains held release before native handoff')
  fs(True);wait(lambda:not state()['intercepting'])
  engine('mouse_button_down',x=800,y=700,button='right');fs(False)
  time.sleep(.25);assert state()['suspended'] and not state()['intercepting']
  engine('mouse_button_up',button='right');wait(lambda:not state()['suspended'] and state()['intercepting'])
  check('fullscreen exit waits for native held right-button gesture to complete')
  # A forwarded client press must be balanced when fullscreen interrupts it.
  def right_events(kind):return json.loads((out/'clients/controls.json').read_text()).get('inputEvents',[]).count([kind,2])
  before_down=right_events('button-down');before_up=right_events('button-up')
  f=frame();engine('mouse_button_down',x=round(f['x']+400*f['scale']),y=round(f['y']+300*f['scale']),button='right')
  wait(lambda:state()['forwardedButtons']==1)
  wait(lambda:right_events('button-down')>before_down)
  fs(True)
  wait(lambda:state()['suspended'] and state()['forwardedButtons']==0)
  wait(lambda:right_events('button-up')>before_up)
  engine('mouse_button_up',button='right');wait(lambda:not state()['intercepting'])
  fs(False);wait(lambda:not state()['suspended'])
  check('fullscreen balances forwarded client button and drains physical release')
  # Observe an untracked fullscreen background as well as eligible clients.
  script("workspace.windowList().forEach(w=>{if(w.caption.indexOf('Native Background')>=0)w.fullScreen=true;});")
  wait(lambda:state()['suspended'] and not state()['intercepting'])
  script("workspace.windowList().forEach(w=>{if(w.caption.indexOf('Native Background')>=0)w.fullScreen=false;});")
  wait(lambda:not state()['suspended'])
  check('untracked fullscreen window also suspends globally')
  fs(True);wait(lambda:not state()['intercepting'])
  old_down=right_events('button-down');old_up=right_events('button-up')
  engine('mouse_button_down',x=800,y=700,button='right')
  wait(lambda:right_events('button-down')>old_down)
  call('dbus',args=['/Effects','org.kde.kwin.Effects.unloadEffect','periphery_native'])
  engine('mouse_button_up',button='right')
  wait(lambda:right_events('button-up')>old_up)
  check('unload during suspended native held gesture preserves client release')
  assert call('alive')['kwin']
 finally:
  proc.stdin.close()
  try:proc.wait(timeout=20)
  except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=10)
try:
 if not dual_4k:run(1)
 run(2)
except Exception:
 traceback.print_exc();results.append(dict(passed=False,error=traceback.format_exc()));raise
finally:(OUT/'results.json').write_text(json.dumps(results,indent=2))
