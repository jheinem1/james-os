#!/usr/bin/python3
"""Read-only background for isolated native KWin screenshots, not a compositor."""
import argparse,json,sys
from pathlib import Path
from PySide6.QtCore import Qt,QTimer,QRectF
from PySide6.QtGui import QColor,QPainter,QFont,QLinearGradient
from PySide6.QtWidgets import QApplication,QWidget
p=argparse.ArgumentParser();p.add_argument('--state',required=True);p.add_argument('--clean',action='store_true');a=p.parse_args()
app=QApplication(sys.argv)
class Background(QWidget):
 def __init__(self):
  super().__init__();self.setWindowTitle('Periphery Native Background');self.setWindowFlag(Qt.FramelessWindowHint);self.showMaximized()
 def paintEvent(self,event):
  q=QPainter(self);q.setRenderHint(QPainter.Antialiasing)
  gradient=QLinearGradient(0,0,0,self.height());gradient.setColorAt(0,QColor('#192f3d'));gradient.setColorAt(1,QColor('#0c1523'));q.fillRect(self.rect(),gradient)
  if a.clean:return
  q.setPen(QColor('#dfefeb'));q.setFont(QFont('DejaVu Sans',25,QFont.DemiBold));q.drawText(34,59,'periphery / native')
  q.setFont(QFont('DejaVu Sans',11));q.setPen(QColor('#9bb7c1'));q.drawText(35,84,'Live side windows. Usable drag bars. Far-edge app icons.')
  q.setPen(QColor('#89d2b2'));q.setFont(QFont('DejaVu Sans',9));q.drawText(self.width()-345,53,'KWIN 6.8.4  /  ISOLATED NATIVE EFFECT')
  q.setPen(QColor('#344b58'));q.setBrush(QColor('#101c2d'));q.drawRect(QRectF(self.width()*.4,-1,self.width()*.2,self.height()+2))
  q.setPen(QColor('#91aaa9'));q.setFont(QFont('DejaVu Sans',9));q.drawText(int(self.width()*.4+15),143,'FULL SIZE AT EVERY HEIGHT')
  q.setPen(QColor('#6b8a99'));q.drawText(35,143,'PERIPHERY');q.drawText(self.width()-121,143,'PERIPHERY')
  q.setBrush(QColor('#1b2b39'));q.setPen(QColor('#314553'));q.drawRoundedRect(QRectF(34,self.height()-77,self.width()-68,49),12,12)
  q.setPen(QColor('#b8cccc'));q.setFont(QFont('DejaVu Sans',10));q.drawText(51,self.height()-47,'Drag left/right. Up/down keeps size. Drag any icon or click to restore.')
  try:
   s=json.loads(Path(a.state).read_text())
   value='  /  '.join((w['title'].replace('Periphery · ','')[:15]+': '+('widget' if w.get('representation')=='media' else 'icon' if w.get('representation')=='icon' else str(round(w['scale']*100))+'%')) for w in s['windows'])
   q.setPen(QColor('#8bd2b6'));q.setFont(QFont('DejaVu Sans',9));q.drawText(self.width()-650,self.height()-47,value)
  except (OSError,ValueError):pass
w=Background();t=QTimer();t.timeout.connect(w.update);t.start(200)
sys.exit(app.exec())
