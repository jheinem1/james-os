#!/usr/bin/python3
"""Opt-in two-output Periphery layout; private virtual KWin only."""
import argparse,json,os,queue,subprocess,sys,threading,time,traceback
from pathlib import Path
from PIL import Image
from paths import RESULTS
HERE=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--dual-4k',action='store_true')
dual_4k=parser.parse_args().dual_4k
width=1920 if dual_4k else 1600
OUT=RESULTS/('multi-output-4k' if dual_4k else 'multi-output');OUT.mkdir(parents=True,exist_ok=True)
results=[];q=queue.Queue()
p=subprocess.Popen([sys.executable,str(HERE/'driver.py')],env=dict(os.environ,PERIPHERY_ARTIFACT_DIR=str(OUT),PERIPHERY_TEST_OUTPUTS='2',PERIPHERY_NATIVE_MULTI_OUTPUT='1',PERIPHERY_TEST_DUAL_4K=str(int(dual_4k))),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
def reader():
 for line in p.stdout:
  try:q.put(json.loads(line))
  except ValueError:print(line.strip(),flush=True)
threading.Thread(target=reader,daemon=True).start()
def call(method,**args):
 p.stdin.write(json.dumps(dict(method=method,**args))+'\n');p.stdin.flush()
 while True:
  r=q.get(timeout=45)
  if 'error' in r:raise RuntimeError(r['error'])
  if 'result' in r:return r['result']
def engine(method,**args):return call(method,args=args)
def state():return json.loads((OUT/'state.json').read_text())
def frame(name):return next(w for w in state()['windows'] if name in w['title'])
def wait(fn):
 end=time.monotonic()+8
 while time.monotonic()<end:
  try:
   if fn():return
  except (OSError,ValueError,StopIteration):pass
  time.sleep(.05)
 raise AssertionError(state())
def report(name):results.append(dict(test=name,passed=True));print('PASS',name,flush=True)
def contained(f):
 assert f['x']>=f['outputX']-1e-6 and f['titlebarY']>=f['outputY']-1e-6,f
 assert f['x']+f['width']*f['scale']<=f['outputX']+f['outputWidth']+1e-6,f
 assert f['y']+f['height']*f['scale']<=f['outputY']+f['outputHeight']+1e-6,f
try:
 assert call('setup')['load']=='true';wait(lambda:state()['intercepting'] and len(state()['windows'])==3)
 assert state()['width']==width*2 and not state()['suspended']
 assert frame('Controls')['outputX']==0 and frame('Reference')['outputX']==width
 assert frame('Controls')['scale']==1 and frame('Reference')['scale']==1
 for f in state()['windows']:contained(f)
 report('each output has an independent full-size center')
 call('script',code="workspace.windowList().forEach(w=>{if(w.caption.indexOf('Controls')>=0)workspace.activeWindow=w;});")
 wait(lambda:frame('Controls')['active'])
 f=frame('Controls');sx=round(f['titlebarX']+100);sy=round(f['titlebarY']+10)
 engine('mouse_button_down',x=sx,y=sy);wait(lambda:frame('Controls')['dragging'])
 for x in range(sx,width+900,40):
  engine('mouse_move',x=x,y=sy);time.sleep(.035);contained(frame('Controls'))
 engine('mouse_button_up',button='left');wait(lambda:not frame('Controls')['dragging'])
 assert frame('Controls')['outputX']==width
 report('drag crosses output boundary with contained rendering')
 f=frame('Controls');client=json.loads((OUT/'clients/controls.json').read_text());r=client['controls']['counter'];before=client['clicks']
 engine('mouse_click',x=round(f['x']+(f['bufferOffsetX']+r[0]+r[2]/2)*f['scale']),y=round(f['y']+(f['bufferOffsetY']+r[1]+r[3]/2)*f['scale']))
 wait(lambda:json.loads((OUT/'clients/controls.json').read_text())['clicks']==before+1)
 report('client receives transformed click after crossing to second output')
 # Keep the moved window on the second output and explicitly shrink it.
 # The initial crossing may have landed in that output's full-size zone.
 engine('mouse_button_down',x=round(f['titlebarX']+100),y=round(f['titlebarY']+10))
 wait(lambda:frame('Controls')['dragging'])
 engine('mouse_move',x=2*width-90,y=500)
 wait(lambda:frame('Controls')['scale']<.3)
 engine('mouse_button_up',button='left')
 wait(lambda:not frame('Controls')['dragging'])
 f=frame('Controls');contained(f)
 assert f['outputX']==width and f['representation']=='window' and .199<f['scale']<.3,f
 # Probe a solid section of the counter away from its text and rounded corners.
 x=f['x']+(f['bufferOffsetX']+r[0]+r[2]*.25)*f['scale']
 y=f['y']+(f['bufferOffsetY']+r[1]+r[3]*.5)*f['scale']
 scale=2 if dual_4k else 1
 def counter_visible():
  with Image.open(call('capture-counter')) as image:
   assert image.size==((3840,2160) if dual_4k else (1600,1000))
   pixel=image.getpixel((round((x-width)*scale),round(y*scale)))[:3]
   return any(max(abs(a-b) for a,b in zip(pixel,target))<14 for target in ((36,109,90),(52,134,111)))
 wait(counter_visible)
 report('shrunken counter renders at the physical pixel predicted by its transform')
 engine('mouse_click',x=round(x),y=round(y))
 wait(lambda:json.loads((OUT/'clients/controls.json').read_text())['clicks']==before+2)
 report('same counter receives the corresponding logical click while shrunken')
 # Fullscreen on the second output suspends all output layouts.
 saved={w['id']:{k:w[k] for k in ('x','y','scale','focusAnchorX','focusAnchorY')} for w in state()['windows']}
 call('script',code="workspace.windowList().forEach(w=>{if(w.caption.indexOf('Reference')>=0)w.fullScreen=true;});")
 wait(lambda:state()['suspended'] and not state()['intercepting'])
 call('script',code="workspace.windowList().forEach(w=>{if(w.caption.indexOf('Reference')>=0)w.fullScreen=false;});")
 wait(lambda:not state()['suspended'] and state()['intercepting'])
 for w in state()['windows']:assert {k:w[k] for k in saved[w['id']]}==saved[w['id']],w
 report('fullscreen on second output suspends globally and restores both layouts')
 assert call('alive')['kwin']
except Exception:
 results.append(dict(passed=False,error=traceback.format_exc()));raise
finally:
 p.stdin.close()
 try:p.wait(timeout=20)
 except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=10)
 (OUT/'results.json').write_text(json.dumps(results,indent=2))
