// Focused XWayland client for the isolated Gamescope test. Record only known
// test inputs on this private server. No grabs, warping or injected client events.
#include <X11/Xlib.h>
#include <X11/extensions/XInput2.h>
#include <X11/keysym.h>
#include <cstdio>
#include <cstdlib>
#include <string_view>
#include <unistd.h>

static std::string_view environment(const char *name)
{
    const auto *value = std::getenv(name);
    return value ? value : "";
}

int main(int argc, char **argv)
{
    if (argc != 2 || environment("PERIPHERY_NATIVE_TEST") != "1"
        || !environment("XDG_RUNTIME_DIR").starts_with("/tmp/periphery-native-")
        || !environment("GAMESCOPE_WAYLAND_DISPLAY").starts_with("gamescope-")
        || !environment("DISPLAY").starts_with(":")) {
        return 2;
    }
    // A fresh file for each run, including a new inode for every retry.
    auto *log = std::fopen(argv[1], "wx");
    if (!log) return 3;
    std::setvbuf(log, nullptr, _IOLBF, 0);
    Display *display = XOpenDisplay(nullptr);
    if (!display) return 4;
    const Window root = DefaultRootWindow(display);
    const Window window = XCreateSimpleWindow(display, root, 0, 0, 800, 450, 0, 0, 0x287996);
    XStoreName(display, window, "Periphery Input Probe");
    XSelectInput(display, window, ButtonPressMask | ButtonReleaseMask | KeyPressMask
                 | KeyReleaseMask | PointerMotionMask | FocusChangeMask | ExposureMask);
    int xi, firstEvent, firstError, major = 2, minor = 1;
    if (!XQueryExtension(display, "XInputExtension", &xi, &firstEvent, &firstError)
        || XIQueryVersion(display, &major, &minor) != Success) return 5;
    unsigned char mask[XIMaskLen(XI_RawMotion)] = {};
    XISetMask(mask, XI_RawMotion);
    XIEventMask events{XIAllMasterDevices, sizeof(mask), mask};
    if (XISelectEvents(display, root, &events, 1) != Success) return 6;
    XMapRaised(display, window);
    XFlush(display);
    std::fprintf(log, "ready %d %s\n", getpid(), DisplayString(display));
    bool done = false;
    while (!done) {
        XEvent event;
        XNextEvent(display, &event);
        switch (event.type) {
        case Expose:
            XClearWindow(display, window);
            std::fprintf(log, "paint\n");
            break;
        case FocusIn:
        case FocusOut:
            std::fprintf(log, "focus %d\n", event.type == FocusIn);
            break;
        case MotionNotify:
            std::fprintf(log, "motion %d %d\n", event.xmotion.x, event.xmotion.y);
            break;
        case ButtonPress:
        case ButtonRelease:
            std::fprintf(log, "button %u %d\n", event.xbutton.button, event.type == ButtonPress);
            break;
        case KeyPress:
        case KeyRelease: {
            const KeySym key = XLookupKeysym(&event.xkey, 0);
            if (key == XK_w) std::fprintf(log, "w %d\n", event.type == KeyPress);
            if (key == XK_Escape && event.type == KeyRelease) done = true;
            break;
        }
        case GenericEvent:
            if (event.xcookie.extension == xi && event.xcookie.evtype == XI_RawMotion
                && XGetEventData(display, &event.xcookie)) {
                const auto *raw = static_cast<XIRawEvent *>(event.xcookie.data);
                auto *values = raw->raw_values;
                const double x = XIMaskIsSet(raw->valuators.mask, 0) ? *values++ : 0;
                const double y = XIMaskIsSet(raw->valuators.mask, 1) ? *values : 0;
                std::fprintf(log, "raw %g %g\n", x, y);
                XFreeEventData(display, &event.xcookie);
            }
            break;
        }
    }
    unsigned int buttons;
    int x, y, localX, localY;
    Window rootReturn, child;
    char keys[32];
    const auto code = XKeysymToKeycode(display, XK_w);
    XQueryKeymap(display, keys);
    if (!XQueryPointer(display, window, &rootReturn, &child, &x, &y, &localX, &localY, &buttons)) return 7;
    const bool held = (keys[code / 8] & (1 << (code % 8))) || (buttons & (Button1Mask | Button3Mask));
    std::fprintf(log, "held %d\n", held);
    XCloseDisplay(display);
    std::fclose(log);
    return held ? 8 : 0;
}
