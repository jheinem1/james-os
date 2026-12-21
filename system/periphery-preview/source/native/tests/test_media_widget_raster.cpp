#include "../src/periphery_media_widget.h"
#include <QGuiApplication>
#include <QPixmap>
#include <iostream>
#include <limits>
#include <stdexcept>
static void check(bool okay, const char *message) { if (!okay) throw std::runtime_error(message); }
int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    using namespace PeripheryWidget;
    QPixmap mark(32, 32); mark.fill(QColor("#ff00ff"));
    QIcon nativeIcon(mark);
    int cases = 0;
    for (qreal scale : {1., 1.25, 1.5, 2., 3.})
    for (const QString &status : {QString("Playing"), QString("Paused"), QString("Stopped"), QString("Unknown")})
    for (bool canToggle : {false, true})
    for (bool pending : {false, true})
    for (bool hovered : {false, true})
    for (bool pressed : {false, true})
    for (bool icon : {false, true}) {
        Content c{icon ? nativeIcon : QIcon(), "Hidden title", status, canToggle, pending, hovered, pressed};
        const auto image = imageFor(c, scale);
        check(!image.isNull(), "tile allocation failed");
        check(image.size() == QSize(std::ceil(64 * scale), std::ceil(64 * scale)), "tile size changed");
        check(image.devicePixelRatio() == scale, "DPR not preserved");
        check(image.pixelColor(0, 0).alpha() == 0, "rounded corner became opaque");
        if (icon) check(image.pixelColor(int(17 * scale), int(17 * scale)) == QColor("#ff00ff"), "app badge missing");
        c.title = "Another hidden title";
        check(imageFor(c, scale) == image, "unrequested title rendered");
        if (!canToggle || pending) { c.pressed = !pressed; check(imageFor(c, scale) == image, "disabled/pending control has press response"); }
        ++cases;
    }
    Content c{{}, {}, "Playing", true, false};
    const auto normal = imageFor(c);
    c.hovered = true; check(imageFor(c) != normal, "hover has no feedback");
    c.hovered = false; c.pressed = true; check(imageFor(c) != normal, "press has no feedback");
    c.pressed = false; c.canToggle = false; check(imageFor(c) != normal, "disabled state is indistinguishable");
    c.canToggle = true; c.pending = true; check(imageFor(c) != normal, "pending state is indistinguishable");
    const auto pendingPlaying = imageFor(c);
    c.playbackStatus = "Paused"; const auto pendingPaused = imageFor(c);
    check(pendingPaused != pendingPlaying, "pending hides actual playback status");
    check(pendingPaused.copy(20, 30, 26, 22) == pendingPlaying.copy(20, 30, 26, 22), "pending action depends on playback state");
    c.pending = false; check(imageFor(c) != normal, "paused transport is indistinguishable");
    for (qreal invalid : {0., -1., std::numeric_limits<qreal>::quiet_NaN(), std::numeric_limits<qreal>::infinity(), 1e100})
        check(imageFor(c, invalid).isNull(), "invalid scale accepted");
    std::cout << "PASS " << cases << " raster combinations at 1x/1.25x/1.5x/2x/3x; app identity, caption suppression, truthful pending state, disabled presses, hover/press feedback, invalid scales\n";
}
