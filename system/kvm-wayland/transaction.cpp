#include <QByteArray>
#include <QCoreApplication>
#include <QCryptographicHash>
#include <QDir>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <functional>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>
#include <poll.h>
#include <sys/prctl.h>
#include <unistd.h>
#include <wayland-client.h>

#include "dpms.h"
#include "kde-output-device-v2.h"
#include "kde-output-management-v2.h"

namespace {
void require(bool condition, const char *reason)
{
    if (!condition) {
        throw std::runtime_error(reason);
    }
}

using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;

QByteArray readFile(const QString &path)
{
    QFile file(path);
    require(file.open(QIODevice::ReadOnly), "DRM connector status or EDID is unreadable");
    return file.readAll();
}

QString edidHash(const QByteArray &edid)
{
    require(edid.size() >= 128 && edid.startsWith(QByteArray::fromHex("00ffffffffffff00")),
            "physical EDID is missing or incomplete");
    return QString::fromLatin1(QCryptographicHash::hash(edid, QCryptographicHash::Sha256).toHex());
}

QJsonObject drmOutputs()
{
    QDir root(qEnvironmentVariable("KVM_DISPLAY_DRM_ROOT", "/sys/class/drm"));
    static const QRegularExpression connector(QStringLiteral("^card[0-9]+-(.+)$"));
    QJsonObject outputs;
    QStringList names;
    for (const auto &entry : root.entryList({"card*-*"}, QDir::Dirs | QDir::NoDotAndDotDot)) {
        const auto match = connector.match(entry);
        if (!match.hasMatch() || match.captured(1).startsWith("Writeback-")) {
            continue;
        }
        const auto name = match.captured(1);
        require(!names.contains(name), "DRM connector name is ambiguous");
        names.append(name);
        const auto path = root.filePath(entry);
        const auto status = readFile(path + "/status").trimmed();
        if (status == "disconnected") {
            continue;
        }
        require(status == "connected", "DRM connector status is uncertain");
        const auto edid = edidHash(readFile(path + "/edid"));
        require(!outputs.contains(edid), "DRM EDID is ambiguous");
        outputs.insert(edid, name);
    }
    return outputs;
}

// Use generated protocol signatures for dispatch. The argument for a new_id
// event has already been converted into a client proxy by libwayland.
template <typename Proxy, typename Receiver>
void listen(Proxy *proxy, Receiver *receiver)
{
    require(proxy && wl_proxy_add_dispatcher(reinterpret_cast<wl_proxy *>(proxy),
        [](const void *listener, void *, uint32_t, const wl_message *event, wl_argument *args) {
            auto *receiver = static_cast<Receiver *>(const_cast<void *>(listener));
            receiver->event(event->name, args);
            return 0;
        }, receiver, nullptr) == 0, "could not listen to Wayland object");
}

struct Mode {
    kde_output_device_mode_v2 *proxy;
    int width = 0;
    int height = 0;
    int refresh = 0;
    bool preferred = false;
    bool removed = false;

    QJsonArray timing() const { return {width, height, refresh}; }

    void event(std::string_view name, wl_argument *args)
    {
        if (name == "size") {
            width = args[0].i;
            height = args[1].i;
        } else if (name == "refresh") {
            refresh = args[0].i;
        } else if (name == "preferred") {
            preferred = true;
        } else if (name == "removed") {
            removed = true;
        }
    }
};

struct Output {
    kde_output_device_v2 *proxy;
    std::vector<std::unique_ptr<Mode>> modes;
    kde_output_device_mode_v2 *current = nullptr;
    static const std::map<std::string_view, const char *> numbers;
    static const std::map<std::string_view, const char *> strings;
    QJsonObject settings;
    QString name;
    QByteArray edid;
    bool done = false;
    bool removed = false;
    std::function<void(const Output &)> observed;

    void event(std::string_view field, wl_argument *args)
    {
        if (const auto it = numbers.find(field); it != numbers.end()) {
            settings.insert(it->second, int(args[0].u));
        } else if (const auto it = strings.find(field); it != strings.end()) {
            settings.insert(it->second, QString::fromUtf8(args[0].s));
        } else if (field == "name") {
            name = QString::fromUtf8(args[0].s);
        } else if (field == "edid") {
            edid = QByteArray::fromBase64(args[0].s, QByteArray::AbortOnBase64DecodingErrors);
        } else if (field == "geometry") {
            settings.insert("pos", QJsonObject{{"x", args[0].i}, {"y", args[1].i}});
            settings.insert("rotation", args[7].i);
        } else if (field == "scale") {
            settings.insert("scale", wl_fixed_to_double(args[0].f));
        } else if (field == "mode") {
            auto *mode = reinterpret_cast<kde_output_device_mode_v2 *>(args[0].o);
            modes.push_back(std::make_unique<Mode>(Mode{mode}));
            listen(mode, modes.back().get());
        } else if (field == "current_mode") {
            current = reinterpret_cast<kde_output_device_mode_v2 *>(args[0].o);
        } else if (field == "removed") {
            removed = true;
        } else if (field != "done") {
            return; // Volatile metadata does not participate in the guard.
        }
        done = field == "done";
        if (observed) {
            observed(*this);
        }
    }

    QJsonObject snapshot() const
    {
        require(done && !removed && !name.isEmpty() && size_t(settings.size()) == numbers.size() + strings.size() + 3,
                "Wayland output profile is incomplete");
        QJsonArray selected;
        QJsonArray available;
        for (const auto &mode : modes) {
            if (mode->removed) {
                continue;
            }
            require(mode->width > 0 && mode->height > 0 && mode->refresh > 0,
                    "Wayland mode is incomplete");
            available.append(QJsonObject{{"timing", mode->timing()}, {"preferred", mode->preferred}});
            if (mode->proxy == current) {
                selected = mode->timing();
            }
        }
        require(!selected.isEmpty(), "Wayland current mode is missing");
        return {{"name", name}, {"edid", edidHash(edid)}, {"settings", settings},
                {"current", selected}, {"modes", available}};
    }

    kde_output_device_mode_v2 *uniqueMode(const QJsonArray &timing) const
    {
        kde_output_device_mode_v2 *result = nullptr;
        for (const auto &mode : modes) {
            if (!mode->removed && mode->timing() == timing) {
                require(!result, "target Wayland timing is ambiguous");
                result = mode->proxy;
            }
        }
        require(result, "target Wayland timing is missing");
        return result;
    }
};

const std::map<std::string_view, const char *> Output::numbers = {
    {"enabled", "enabled"}, {"priority", "priority"}, {"high_dynamic_range", "hdr"},
    {"wide_color_gamut", "wcg"}, {"vrr_policy", "vrrPolicy"}, {"rgb_range", "rgbRange"},
    {"sdr_brightness", "sdr-brightness"}, {"overscan", "overscan"},
    {"max_bits_per_color", "maxBpc"}, {"color_profile_source", "colorProfileSource"},
    {"hdr_color_profile_source", "hdrColorProfileSource"},
};
const std::map<std::string_view, const char *> Output::strings = {
    {"icc_profile_path", "iccProfilePath"}, {"replication_source", "replicationSource"},
    {"hdr_icc_profile_path", "hdrIccProfilePath"},
};

struct OutputName {
    QString name;

    void event(std::string_view field, wl_argument *args)
    {
        if (field == "name") {
            name = QString::fromUtf8(args[0].s);
        }
    }
};

struct Power {
    OutputName output;
    uint32_t mode = 0;
    bool supported = false;
    bool done = false;
    bool reportedMode = false;
    std::function<void()> observed;

    bool on() const { return done && reportedMode && supported && mode == 0; }

    void event(std::string_view field, wl_argument *args)
    {
        if (field == "mode") {
            mode = args[0].u;
            reportedMode = true;
        } else if (field == "supported") {
            supported = args[0].u == 1;
        } else if (field != "done") {
            return;
        }
        done = field == "done";
        if (observed) {
            observed();
        }
    }
};

struct Global {
    uint32_t name;
    uint32_t version;
};

class Connection {
public:
    explicit Connection(bool forPulse)
        : display(wl_display_connect(nullptr), wl_display_disconnect)
    {
        require(bool(display), "cannot connect to the Wayland session socket");
        registry = wl_display_get_registry(display.get());
        listen(registry, this);
        sync();

        auto *devices = bind<kde_output_device_registry_v2>(kde_output_device_registry_v2_interface, 22);
        listen(devices, this);
        if (forPulse) {
            management = bind<kde_output_management_v2>(kde_output_management_v2_interface, 1);
            auto *dpms = bind<org_kde_kwin_dpms_manager>(org_kde_kwin_dpms_manager_interface, 1);
            for (const auto &global : globals[wl_output_interface.name]) {
                require(global.version >= 4, "Wayland DPMS output names are unavailable");
                auto *output = static_cast<wl_output *>(wl_registry_bind(registry, global.name, &wl_output_interface, 4));
                auto state = std::make_unique<Power>();
                listen(output, &state->output);
                listen(org_kde_kwin_dpms_manager_get(dpms, output), state.get());
                power.push_back(std::move(state));
            }
        }
        sync();
    }

    void event(std::string_view name, wl_argument *args)
    {
        if (name == "global") {
            globals[args[1].s].push_back({args[0].u, args[2].u});
            if (std::string_view(args[1].s) == wl_output_interface.name) {
                topologyChanged = true;
            }
        } else if (name == "global_remove") {
            topologyChanged = true;
        } else if (name == "output") {
            auto output = std::make_unique<Output>();
            output->proxy = reinterpret_cast<kde_output_device_v2 *>(args[0].o);
            listen(output->proxy, output.get());
            outputs.push_back(std::move(output));
            topologyChanged = true;
        } else if (name == "applied") {
            acknowledged = true;
        } else if (name == "failed") {
            rejected = true;
        }
    }

    struct Pair {
        QJsonArray snapshots;
        std::array<Output *, 2> devices;
    };

    Pair pair(const QStringList &ids, const QJsonObject &connectors) const
    {
        QJsonObject seen;
        std::map<QString, Output *> physical;
        for (const auto &output : outputs) {
            if (output->removed) {
                continue;
            }
            const auto view = output->snapshot();
            const auto edid = view["edid"].toString();
            require(!seen.contains(edid), "Wayland EDID is ambiguous");
            seen.insert(edid, view);
            physical.emplace(edid, output.get());
        }
        require(seen.size() == 2 && connectors.size() == 2,
                "Wayland topology is not the exact two-output pair");
        QJsonArray ordered;
        for (const auto &id : ids) {
            const auto view = seen.value(id).toObject();
            require(!view.isEmpty() && view.value("name") == connectors.value(id),
                    "Wayland and DRM do not agree on exact EDIDs and connectors");
            ordered.append(view);
        }
        return {ordered, {physical.at(ids[0]), physical.at(ids[1])}};
    }

    void pulse(const QStringList &ids, const QJsonObject &request, bool &dispatched)
    {
        connectors = request.value("connectors").toObject();
        settings = request.value("settings").toArray();
        const auto current = request.value("current").toArray();
        const auto low = request.value("target").toArray();
        const QJsonArray high{3840, 2160, 160000};
        require(settings.size() == 2 && current.size() == 2 && current[1] == high
                && low.size() == 3 && low[0] == 3840 && low[1] == 2160
                && low[2].toInt() >= 59990 && low[2].toInt() <= 60010,
                "requested pulse is outside the opt-in timings");

        const auto initial = pair(ids, connectors);
        devices = initial.devices;
        for (int index = 0; index < 2; ++index) {
            const auto view = initial.snapshots[index].toObject();
            require(view.value("settings") == settings[index] && view.value("current") == current[index]
                    && view.value("settings").toObject().value("enabled") == 1,
                    "Wayland current timings or settings changed");
        }
        require(settings[1].toObject().value("hdr") == 0, "right output must be SDR");

        initialNames = {devices[0]->name, devices[1]->name};
        initialEdids = {devices[0]->edid, devices[1]->edid};
        leftTiming = current[0].toArray();
        highTiming = high;
        lowTiming = low;
        leftMode = devices[0]->uniqueMode(leftTiming);
        highMode = devices[1]->uniqueMode(highTiming);
        lowMode = devices[1]->uniqueMode(lowTiming);
        rightMode = highMode;
        require(devices[0]->current == leftMode && devices[1]->current == rightMode,
                "selected Wayland objects changed");
        require(power.size() == 2, "Wayland DPMS does not report the exact output pair");
        for (const auto &state : power) {
            auto *powerState = state.get();
            state->observed = [this, powerState]() {
                if (!powerState->reportedMode || !powerState->supported || powerState->mode != 0) {
                    revoke("an output stopped reporting DPMS on during the pulse");
                }
            };
        }
        for (int index = 0; index < 2; ++index) {
            devices[index]->observed = [this, index](const Output &output) { observe(index, output); };
        }
        topologyChanged = false;
        checkReady();
        require(applyMode(lowMode, dispatched), "KWin did not acknowledge the 60 Hz mode change: explicitly rejected");
        fprintf(stderr, "confirmed the 60 Hz pulse on %s\n", qPrintable(initialNames[1]));

        waitUntil(Clock::now() + 1600ms, []() { return false; });
        for (int attempt = 1; attempt <= 3; ++attempt) {
            const auto started = Clock::now();
            if (applyMode(highMode, dispatched)) {
                fprintf(stderr, "confirmed the 4K/160 Hz restore on %s\n", qPrintable(initialNames[1]));
                return;
            }
            fprintf(stderr, "KWin explicitly rejected the 160 Hz restore (attempt %d)\n", attempt);
            if (attempt < 3) {
                waitUntil(started + 8s, []() { return false; });
            }
        }
        throw std::runtime_error("restore requests exhausted; use Display Configuration for the desired mode");
    }

private:
    void revoke(const char *reason)
    {
        if (failure.empty()) {
            failure = reason;
        }
    }

    void observe(int index, const Output &output)
    {
        // KWin can send multiple selections or settings updates before one
        // done. Retain contrary evidence even if the completed view matches.
        if (output.removed || output.name != initialNames[index] || output.edid != initialEdids[index]
            || output.settings != settings[index]) {
            revoke("an output identity or display setting changed during the pulse");
            return;
        }
        if (index == 0 && output.current != leftMode) {
            revoke("left output mode changed during the pulse");
        } else if (index == 1 && output.current != rightMode) {
            if (!requestedMode || output.current != requestedMode) {
                revoke("right output selected a different mode during the pulse");
            } else {
                // Accept this direction only once. A return to the source
                // before done is already a new mode selection.
                rightMode = requestedMode;
            }
        }
        if (!output.done || !failure.empty()) {
            return;
        }
        try {
            (void)output.snapshot();
            if (index == 0) {
                if (output.uniqueMode(leftTiming) != leftMode) {
                    revoke("left output mode changed during the pulse");
                }
            } else if (output.uniqueMode(highTiming) != highMode || output.uniqueMode(lowTiming) != lowMode) {
                revoke("right output mode objects changed during the pulse");
            } else if (rightMode == requestedMode) {
                requestedMode = nullptr;
            }
        } catch (const std::exception &error) {
            revoke(error.what());
        }
    }

    void checkContinuity() const
    {
        require(failure.empty(), failure.c_str());
        require(!topologyChanged && drmOutputs() == connectors,
                "DRM or Wayland topology changed during the pulse");
    }

    void checkReady() const
    {
        checkContinuity();
        QStringList powered;
        for (const auto &state : power) {
            if (state->on()) {
                powered.append(state->output.name);
            }
        }
        QStringList expectedNames{initialNames[0], initialNames[1]};
        powered.sort();
        expectedNames.sort();
        require(powered == expectedNames, "both exact Wayland outputs must report DPMS on");
        for (const auto *device : devices) {
            (void)device->snapshot();
        }
        require(devices[0]->current == leftMode && devices[0]->uniqueMode(leftTiming) == leftMode
                && devices[1]->current == rightMode && devices[1]->uniqueMode(highTiming) == highMode
                && devices[1]->uniqueMode(lowTiming) == lowMode,
                "Wayland output or mode objects changed before apply");
    }

    template <typename Complete>
    void waitUntil(Clock::time_point deadline, Complete complete)
    {
        for (;;) {
            require(wl_display_dispatch_pending(display.get()) >= 0, "Wayland event dispatch failed");
            checkContinuity();
            const auto remaining = std::chrono::ceil<std::chrono::milliseconds>(deadline - Clock::now());
            if (complete() || remaining <= 0ms) {
                return;
            }
            pollfd fd{wl_display_get_fd(display.get()), POLLIN, 0};
            const int result = poll(&fd, 1, int(std::min(remaining, 100ms).count()));
            if (result < 0 && errno == EINTR) {
                continue;
            }
            require(result >= 0 && !(fd.revents & (POLLERR | POLLHUP | POLLNVAL)),
                    "lost the live Wayland observation");
            if (result > 0) {
                require(wl_display_dispatch(display.get()) >= 0, "Wayland event dispatch failed");
            }
        }
    }

    bool applyMode(kde_output_device_mode_v2 *target, bool &dispatched)
    {
        acknowledged = rejected = false;
        // KWin invalidates this configuration when the backend adds or removes
        // an output. Keep the same observed objects across every attempt.
        auto *config = kde_output_management_v2_create_configuration(management);
        listen(config, this);
        sync();
        checkReady();

        requestedMode = target;
        dispatched = true;
        kde_output_configuration_v2_mode(config, devices[1]->proxy, target);
        kde_output_configuration_v2_apply(config);
        sync();
        checkContinuity();
        if (rejected && !acknowledged) {
            sync();
            checkReady();
            require(requestedMode == target, "output changed despite reported mode rejection");
            requestedMode = nullptr;
        } else {
            require(acknowledged && !rejected, "KWin did not acknowledge the mode change");
            // KWin may deliver the completed output group after the reply.
            waitUntil(Clock::now() + 250ms, [this]() { return requestedMode == nullptr; });
            require(!requestedMode, "KWin acknowledged the mode change without matching output readback");
            checkReady();
        }
        kde_output_configuration_v2_destroy(config);
        return acknowledged;
    }

    template <typename Proxy>
    Proxy *bind(const wl_interface &type, uint32_t version)
    {
        const auto &matches = globals[type.name];
        require(matches.size() == 1 && matches.front().version >= version,
                "required KDE Wayland protocol or version is unavailable");
        return static_cast<Proxy *>(wl_registry_bind(registry, matches.front().name, &type, version));
    }

    void sync()
    {
        require(wl_display_roundtrip(display.get()) >= 0, "Wayland round trip failed");
    }

    std::unique_ptr<wl_display, decltype(&wl_display_disconnect)> display;
    wl_registry *registry = nullptr;
    kde_output_management_v2 *management = nullptr;
    std::map<std::string, std::vector<Global>> globals;
    std::vector<std::unique_ptr<Output>> outputs;
    std::vector<std::unique_ptr<Power>> power;
    QJsonObject connectors;
    QJsonArray settings, leftTiming, highTiming, lowTiming;
    std::array<Output *, 2> devices{};
    std::array<QString, 2> initialNames;
    std::array<QByteArray, 2> initialEdids;
    kde_output_device_mode_v2 *leftMode = nullptr, *highMode = nullptr, *lowMode = nullptr;
    kde_output_device_mode_v2 *rightMode = nullptr, *requestedMode = nullptr;
    std::string failure;
    bool topologyChanged = false;
    bool acknowledged = false;
    bool rejected = false;
};
}

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    const bool pulse = argc == 2 && std::string_view(argv[1]) == "pulse";
    bool dispatched = false;
    try {
        require(pulse || (argc == 2 && std::string_view(argv[1]) == "read"),
                "expected read or pulse");
        require(!pulse || qEnvironmentVariable("KVM_DISPLAY_ENABLE_MODE_PULSE") == QStringLiteral("1"),
                "explicit KVM_DISPLAY_ENABLE_MODE_PULSE=1 is required");
        qunsetenv("WAYLAND_SOCKET");
        require(!qEnvironmentVariableIsEmpty("WAYLAND_DISPLAY")
                && QDir::isAbsolutePath(qEnvironmentVariable("XDG_RUNTIME_DIR")),
                "missing Wayland session environment");
        QFile input;
        require(input.open(stdin, QIODevice::ReadOnly), "mode request is unreadable");
        const auto request = QJsonDocument::fromJson(input.readAll()).object();
        const auto connectors = request.value("connectors").toObject();
        const QStringList ids{qEnvironmentVariable("KVM_DISPLAY_LEFT_EDID_SHA256"),
                              qEnvironmentVariable("KVM_DISPLAY_RIGHT_EDID_SHA256")};
        static const QRegularExpression hash(QStringLiteral("^[0-9a-f]{64}$"));
        require(ids[0] != ids[1] && hash.match(ids[0]).hasMatch() && hash.match(ids[1]).hasMatch()
                && connectors.size() == 2 && connectors.contains(ids[0]) && connectors.contains(ids[1])
                && drmOutputs() == connectors, "DRM does not report the exact opt-in pair");
        if (pulse) {
            // If the service stops, even an independently signaled parent
            // cannot leave the worker free to restore without its supervision.
            const auto parent = request.value("parent").toInt();
            require(parent > 1 && prctl(PR_SET_PDEATHSIG, SIGKILL) == 0 && getppid() == parent,
                    "pulse supervisor is unavailable");
        }
        Connection connection(pulse);
        if (pulse) {
            connection.pulse(ids, request, dispatched);
            puts("true");
        } else {
            const auto pair = connection.pair(ids, connectors);
            require(drmOutputs() == connectors, "DRM topology changed during snapshot");
            fputs(QJsonDocument(pair.snapshots).toJson(QJsonDocument::Compact).constData(), stdout);
        }
        return 0;
    } catch (const std::exception &error) {
        if (pulse) {
            const QJsonObject result{{"error", QString::fromUtf8(error.what())}};
            fputs(QJsonDocument(result).toJson(QJsonDocument::Compact).constData(), stdout);
        } else {
            fprintf(stderr, "%s\n", error.what());
        }
        return dispatched ? 3 : 2;
    }
}
