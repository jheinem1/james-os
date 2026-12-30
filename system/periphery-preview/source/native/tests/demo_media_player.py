#!/usr/bin/python3
"""Silent, real QtMultimedia/MPRIS fixture, exclusively for private native tests.

Run under the private compositor's environment with PERIPHERY_NATIVE_TEST=1,
XDG_RUNTIME_DIR=/tmp/periphery-native-..., and an explicit private session bus.
The JSON state is a snapshot of the actual QMediaPlayer, not a simulated player.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from private_bus_guard import require_private_bus_environment
    try:
        verified_address = require_private_bus_environment()
    except RuntimeError as error:
        sys.exit(str(error))
    os.environ['DBUS_SESSION_BUS_ADDRESS'] = verified_address

    from PySide6.QtGui import QIcon, QPixmap, QColor, QPainter, QPainterPath, QPen
    from PySide6.QtCore import ClassInfo, Property, QMetaType, QTimer, QUrl, Slot
    from PySide6.QtDBus import QDBusAbstractAdaptor, QDBusArgument, QDBusConnection, QDBusMessage, QDBusObjectPath
    from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
    from PySide6.QtMultimediaWidgets import QVideoWidget
    from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget, QStyle

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--video', type=Path)
    parser.add_argument('--service')
    parser.add_argument('--clean', action='store_true')
    parser.add_argument('--identity', default='Periphery Media Player')
    parser.add_argument('--title', default='Periphery Color Study')
    parser.add_argument('--artist', default='Silent Demo')
    parser.add_argument('--variant', choices=['film','disc'], default='film')
    args = parser.parse_args()
    args.state = args.state.resolve()
    args.state.parent.mkdir(parents=True, exist_ok=True)
    service = args.service or f'org.mpris.MediaPlayer2.periphery_demo_{os.getpid()}'
    if not re.fullmatch(r'org\.mpris\.MediaPlayer2\.[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*', service):
        parser.error('--service must be a valid org.mpris.MediaPlayer2.* bus name')
    video = (args.video or args.state.parent / 'periphery-silent-test.mp4').resolve()
    if args.video is None and not video.exists():
        temporary = video.with_name(f'.{video.stem}.{os.getpid()}.mp4')
        try:
            subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin',
                            '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=24',
                            '-t', '20', '-an', '-c:v', 'mpeg4', '-q:v', '4',
                            '-pix_fmt', 'yuv420p', str(temporary)], check=True, timeout=45)
            os.replace(temporary, video)
        finally:
            temporary.unlink(missing_ok=True)
    if not video.is_file():
        parser.error(f'Video not found: {video}')

    app = QApplication(sys.argv[:1])
    app.setApplicationName(args.identity)
    app.setOrganizationName('Periphery Native Tests')
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        sys.exit(f'Cannot connect to private session bus: {bus.lastError().message()}')

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.error = ''
            self.service_registered = False
            self.toggle_count = 0
            self.last_method = ''
            self.method_counts = {}
            self.can_control = self.can_play = self.can_pause = True
            caption='Media Player' if args.identity=='Periphery Media Player' else args.identity
            self.setWindowTitle('\u200b'*4 if args.clean else 'Periphery · '+caption)
            icon=QPixmap(32,32);icon.fill(QColor('transparent'));p=QPainter(icon);p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor('transparent')));p.setBrush(QColor('#72b5ab' if args.variant=='film' else '#b99ad0'));p.drawRoundedRect(0,0,32,32,7,7)
            p.setBrush(QColor('#eff6f3'))
            if args.variant=='film':
                shape=QPainterPath();shape.moveTo(12,8);shape.lineTo(24,16);shape.lineTo(12,24);shape.closeSubpath();p.drawPath(shape)
            else:
                p.drawEllipse(6,6,20,20);p.setBrush(QColor('#87649e'));p.drawEllipse(13,13,6,6)
            p.end();self.setWindowIcon(QIcon(icon))
            self.resize(720, 470)
            body = QWidget(self)
            layout = QVBoxLayout(body)
            self.video_widget = QVideoWidget(body)
            layout.addWidget(self.video_widget, 1)
            self.label = QLabel(args.title+' · '+args.artist, body)
            if not args.clean: layout.addWidget(self.label)
            else: self.label.hide()
            self.button = QPushButton('' if args.clean else 'Play', body)
            if args.clean:self.button.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
            layout.addWidget(self.button)
            self.setCentralWidget(body)
            self.player = QMediaPlayer(self)
            # No audio output is connected, even if a supplied video has audio.
            self.audio_output = QAudioOutput(self)
            self.audio_output.setMuted(True)
            self.audio_output.setVolume(0.0)
            self.player.setVideoOutput(self.video_widget)
            self.player.setLoops(QMediaPlayer.Infinite)
            self.button.clicked.connect(self.toggle)
            self.player.playbackStateChanged.connect(self.changed)
            self.player.durationChanged.connect(self.metadata_changed)
            self.player.errorOccurred.connect(self.failed)
            self.player.mediaStatusChanged.connect(self.media_status)
            self.prime_started = False
            self.primed = False
            self.player.setSource(QUrl.fromLocalFile(str(video)))
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.write_state)
            self.timer.start(200)

        def status(self):
            return {QMediaPlayer.PlayingState: 'Playing', QMediaPlayer.PausedState: 'Paused',
                    QMediaPlayer.StoppedState: 'Stopped'}[self.player.playbackState()]

        def metadata(self):
            return {'mpris:trackid': QDBusObjectPath('/org/mpris/MediaPlayer2/track/demo'),
                    'xesam:title': args.title, 'xesam:artist': [args.artist],
                    'xesam:url': QUrl.fromLocalFile(str(video)).toString()}

        def properties_changed(self, values):
            message = QDBusMessage.createSignal('/org/mpris/MediaPlayer2',
                        'org.freedesktop.DBus.Properties', 'PropertiesChanged')
            invalidated = QDBusArgument()
            invalidated.beginArray(QMetaType.Type.QString)
            invalidated.endArray()
            message.setArguments(['org.mpris.MediaPlayer2.Player', values, invalidated])
            bus.send(message)

        def changed(self, *_):
            if args.clean:
                self.button.setIcon(self.style().standardIcon(QStyle.SP_MediaPause if self.status() == 'Playing' else QStyle.SP_MediaPlay))
            else:self.button.setText('Pause' if self.status() == 'Playing' else 'Play')
            self.properties_changed({'PlaybackStatus': self.status()})
            self.write_state()

        def metadata_changed(self, *_):
            self.properties_changed({'Metadata': self.metadata()})
            self.write_state()

        def media_status(self, status):
            if status == QMediaPlayer.LoadedMedia and not self.prime_started:
                self.prime_started = True
                self.player.play()
                # Decode a real first frame, then leave the fixture paused.
                QTimer.singleShot(180, self.initial_pause)

        def initial_pause(self):
            if not self.primed:
                self.player.pause()
                self.primed = True
                self.write_state()

        def failed(self, error, message):
            self.error = message or str(error)
            self.write_state()

        def record_method(self, method):
            self.last_method = method
            self.method_counts[method] = self.method_counts.get(method, 0) + 1
            self.write_state()

        def toggle(self):
            if not self.can_control:
                return
            if self.status() == 'Playing' and self.can_pause:
                self.toggle_count += 1
                self.player.pause()
            elif self.status() != 'Playing' and self.can_play:
                self.toggle_count += 1
                self.player.play()
            self.write_state()

        def write_state(self):
            snapshot = {'pid': os.getpid(), 'service': service, 'bus_service': service, 'bus_owner': bus.baseService(),
                        'service_registered': self.service_registered,
                        'playback_status': self.status(), 'position': self.player.position(),
                        'duration': self.player.duration(), 'toggle_count': self.toggle_count,
                        'last_method': self.last_method, 'method_counts': self.method_counts,
                        'app_error': self.error, 'error': self.error, 'ready': self.primed,
                        'can_control': self.can_control, 'can_play': self.can_play,
                        'can_pause': self.can_pause, 'video': str(video),
                        'identity':args.identity,'title':args.title,'artist':args.artist,'variant':args.variant}
            temporary = args.state.with_name(f'.{args.state.name}.{os.getpid()}.tmp')
            temporary.write_text(json.dumps(snapshot, indent=2) + '\n')
            os.replace(temporary, args.state)

    @ClassInfo(**{'D-Bus Interface': 'org.mpris.MediaPlayer2'})
    class RootAdaptor(QDBusAbstractAdaptor):
        CanQuit = Property(bool, lambda self: True, constant=True)
        CanRaise = Property(bool, lambda self: True, constant=True)
        HasTrackList = Property(bool, lambda self: False, constant=True)
        Identity = Property(str, lambda self: args.identity, constant=True)
        DesktopEntry = Property(str, lambda self: 'periphery-demo', constant=True)
        SupportedUriSchemes = Property('QStringList', lambda self: ['file'], constant=True)
        SupportedMimeTypes = Property('QStringList', lambda self: ['video/mp4'], constant=True)

        @Slot()
        def Quit(self):
            app.quit()

        @Slot()
        def Raise(self):
            self.parent().show()
            self.parent().raise_()

    @ClassInfo(**{'D-Bus Interface': 'org.mpris.MediaPlayer2.Player'})
    class PlayerAdaptor(QDBusAbstractAdaptor):
        PlaybackStatus = Property(str, lambda self: self.parent().status())
        Metadata = Property('QVariantMap', lambda self: self.parent().metadata())
        CanControl = Property(bool, lambda self: self.parent().can_control)
        CanPlay = Property(bool, lambda self: self.parent().can_play)
        CanPause = Property(bool, lambda self: self.parent().can_pause)
        CanSeek = Property(bool, lambda self: False, constant=True)
        CanGoNext = Property(bool, lambda self: False, constant=True)
        CanGoPrevious = Property(bool, lambda self: False, constant=True)
        Position = Property('qlonglong', lambda self: self.parent().player.position() * 1000)
        Rate = Property(float, lambda self: 1.0, constant=True)
        MinimumRate = Property(float, lambda self: 1.0, constant=True)
        MaximumRate = Property(float, lambda self: 1.0, constant=True)

        @Slot(QDBusMessage)
        def PlayPause(self, message):
            window = self.parent()
            window.record_method('PlayPause')
            if not window.can_pause:
                message.setDelayedReply(True)
                bus.send(message.createErrorReply('org.freedesktop.DBus.Error.NotSupported',
                                                  'PlayPause requires CanPause'))
                return
            window.toggle()

        @Slot()
        def Play(self):
            window = self.parent()
            window.record_method('Play')
            if window.can_control and window.can_play and window.status() != 'Playing':
                window.toggle_count += 1
                window.player.play()
                window.write_state()

        @Slot()
        def Pause(self):
            window = self.parent()
            window.record_method('Pause')
            if window.can_control and window.can_pause and window.status() == 'Playing':
                window.toggle_count += 1
                window.player.pause()
                window.write_state()

        @Slot()
        def Stop(self):
            window = self.parent()
            window.record_method('Stop')
            if window.can_control and window.status() != 'Stopped':
                window.toggle_count += 1
                window.player.stop()
                window.write_state()

    @ClassInfo(**{'D-Bus Interface': 'org.example.PeripheryDemo'})
    class TestAdaptor(QDBusAbstractAdaptor):
        def set_capability(self, field, prop, value):
            setattr(self.parent(), field, value)
            self.parent().properties_changed({prop: value})
            self.parent().write_state()

        @Slot(result=bool)
        def ReleaseService(self):
            if self.parent().service_registered:
                if not bus.unregisterService(service):
                    self.parent().error = bus.lastError().message()
                    self.parent().write_state()
                    return False
                self.parent().service_registered = False
            self.parent().write_state()
            return True

        @Slot(result=bool)
        def AcquireService(self):
            if not self.parent().service_registered:
                if not bus.registerService(service):
                    self.parent().error = bus.lastError().message()
                    self.parent().write_state()
                    return False
                self.parent().service_registered = True
            self.parent().write_state()
            return True

        @Slot(bool)
        def SetCanControl(self, value):
            self.set_capability('can_control', 'CanControl', value)

        @Slot(bool)
        def SetCanPlay(self, value):
            self.set_capability('can_play', 'CanPlay', value)

        @Slot(bool)
        def SetCanPause(self, value):
            self.set_capability('can_pause', 'CanPause', value)

        @Slot()
        def Quit(self):
            app.quit()

    window = Window()
    adaptors = [RootAdaptor(window), PlayerAdaptor(window), TestAdaptor(window)]
    if not bus.registerObject('/org/mpris/MediaPlayer2', window, QDBusConnection.ExportAdaptors):
        sys.exit(f'Cannot register MPRIS object: {bus.lastError().message()}')
    if not bus.registerService(service):
        sys.exit(f'Cannot register MPRIS service: {bus.lastError().message()}')
    window.service_registered = True
    window.show()
    window.write_state()
    app.aboutToQuit.connect(window.write_state)
    print(json.dumps({'service': service, 'object': '/org/mpris/MediaPlayer2',
                      'state': str(args.state)}), flush=True)
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
