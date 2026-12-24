#!/usr/bin/python3
"""Independent native Wayland client used to verify compositor input."""
import argparse, json, sys, time
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QObject, QEvent
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel, QPushButton, QLineEdit, QListWidget, QTextEdit, QHBoxLayout, QComboBox

p=argparse.ArgumentParser(); p.add_argument('--kind',choices=['notes','controls','reference'],default='controls'); p.add_argument('--state-dir',required=True); p.add_argument('--context',choices=['nested','native'],default='nested'); args=p.parse_args()
app=QApplication(sys.argv); app.setStyle('Fusion'); app.setApplicationName('Periphery '+args.kind.title())
app.setStyleSheet('''QWidget { background:#eff4f2; color:#243b44; font-family:DejaVu Sans; font-size:14px; }
QLabel#eyebrow { color:#648278; font-size:11px; font-weight:600; }
QLabel#heading { font-size:26px; font-weight:600; }
QPushButton { background:#246d5a; color:white; border:0; border-radius:7px; padding:12px; font-weight:600; }
QPushButton:hover { background:#34866f; }
QLineEdit,QTextEdit,QListWidget { background:white; border:1px solid #b7cec5; border-radius:6px; padding:9px; selection-background-color:#357c6a; }
QListWidget::item { min-height:31px; }
''')
w=QWidget(); w.setWindowTitle('Periphery · '+args.kind.title()); w.resize(650 if args.kind=='notes' else 540,500 if args.kind=='notes' else 480)
layout=QVBoxLayout(w); layout.setContentsMargins(25,22,25,25); layout.setSpacing(14)
def label(text,name=''):
 q=QLabel(text);q.setObjectName(name);q.setWordWrap(True);layout.addWidget(q);return q
label('INDEPENDENT WAYLAND APPLICATION','eyebrow')
state={'kind':args.kind,'clicks':0,'text':'','scroll':0,'heartbeat':0,'choice':'Option one'}
# Bounded client-side evidence for isolated input regression tests.
class InputRecorder(QObject):
 def eventFilter(self,obj,event):
  types={QEvent.MouseButtonPress:'button-down',QEvent.MouseButtonRelease:'button-up',QEvent.KeyPress:'key-down',QEvent.KeyRelease:'key-up'}
  kind=types.get(event.type())
  if kind and isinstance(obj,QWidget):
   code=event.button().value if kind.startswith('button') else event.key()
   state.setdefault('inputEvents',[]).append([kind,code])
   state['inputEvents']=state['inputEvents'][-64:]
  return False
recorder=InputRecorder();app.installEventFilter(recorder)
controls={}
if args.kind=='notes':
 label('Keep your context in view.','heading')
 label('Drag this window into the periphery. Its content keeps running, and its controls still work.')
 text=QTextEdit();text.setPlainText('A spatial desktop\n\n1. Work at full size in the focus zone.\n\n2. Pull a window aside to shrink it continuously.\n\n3. Click, type or scroll while it stays small.\n\n4. Drag it back to restore its original scale.\n\nThis is a real application surface, not a screenshot.');layout.addWidget(text);controls['editor']=text
 text.textChanged.connect(lambda:state.update(text=text.toPlainText()))
 label('Native KWin effect: an existing compositor window, scaled with matching input.' if args.context=='native' else 'Prototype boundary: apps run inside a nested compositor, not as existing host desktop windows.','eyebrow')
elif args.kind=='controls':
 label('Small, still interactive.','heading')
 label('These controls receive real Wayland input at every scale.')
 counter=QPushButton('Click count: 0');layout.addWidget(counter);controls['counter']=counter
 def click():
  state['clicks']+=1;counter.setText(f"Click count: {state['clicks']}")
 counter.clicked.connect(click)
 edit=QLineEdit();edit.setPlaceholderText('Type here while this window is small');layout.addWidget(edit);controls['input']=edit;edit.textChanged.connect(lambda text:state.update(text=text))
 combo=QComboBox();combo.addItems(['Option one','Option two','Option three']);layout.addWidget(combo);controls['combo']=combo;combo.currentTextChanged.connect(lambda v:state.update(choice=v))
 listing=QListWidget();listing.addItems([f'Context item {i:02d}    ·    Scroll while small' for i in range(1,61)]);layout.addWidget(listing);controls['list']=listing
 listing.verticalScrollBar().valueChanged.connect(lambda v:state.update(scroll=v))
else:
 label('A live reference.','heading')
 label('A second app can remain in your peripheral view while you focus on the center.')
 text=QTextEdit();text.setPlainText('Focus + context\n\nContinuous scale, not minimize.\n\nThe application stays alive.\n\nPointer coordinates follow its visible surface.\n\nKeyboard focus stays where you clicked.\n\nReturn to the center to grow.\n\nThe application-specific widget morph shown in the original concept is not implemented.');layout.addWidget(text)
status=label('Live surface · waiting for input','eyebrow')
def save():
 state['heartbeat']+=1
 status.setText(f"Live surface · update {state['heartbeat']:04d}")
 state['size']=[w.width(),w.height()]
 state['controls']={n:[q.x(),q.y(),q.width(),q.height()] for n,q in controls.items()}
 target=Path(args.state_dir)/(args.kind+'.json');tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(state));tmp.replace(target)
timer=QTimer();timer.timeout.connect(save);timer.start(250)
w.show();save();sys.exit(app.exec())
