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
#include <cstdio>
#include <map>
#include <memory>
#include <stdexcept>
#include <string_view>
#include <tuple>
#include <vector>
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

class ApplyRejected : public std::runtime_error {
public:
    ApplyRejected() : std::runtime_error("KWin did not acknowledge the mode change: explicitly rejected") {}
};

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
        } else if (field == "done") {
            done = true;
            return;
        } else {
            return; // Volatile metadata does not participate in the guard.
        }
        done = false;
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

struct Power {
    QString name;
    uint32_t mode = 0;
    bool supported = false;
    bool done = false;
    bool reportedMode = false;

    void event(std::string_view field, wl_argument *args)
    {
        if (field == "name") {
            name = QString::fromUtf8(args[0].s);
        } else if (field == "mode") {
            mode = args[0].u;
            reportedMode = true;
            done = false;
        } else if (field == "supported") {
            supported = args[0].u == 1;
        } else if (field == "done") {
            done = true;
        }
    }
};

struct Global {
    uint32_t name;
    uint32_t version;
};

class Connection {
public:
    explicit Connection(bool forApply)
        : display(wl_display_connect(nullptr), wl_display_disconnect)
    {
        require(bool(display), "cannot connect to the Wayland session socket");
        registry = wl_display_get_registry(display.get());
        listen(registry, this);
        sync();

        auto *devices = bind<kde_output_device_registry_v2>(kde_output_device_registry_v2_interface, 22);
        listen(devices, this);
        if (forApply) {
            auto *management = bind<kde_output_management_v2>(kde_output_management_v2_interface, 1);
            // KWin invalidates a configuration if its backend adds or removes
            // outputs after creation. Start it before collecting the profile.
            config = kde_output_management_v2_create_configuration(management);
            listen(config, this);
            auto *dpms = bind<org_kde_kwin_dpms_manager>(org_kde_kwin_dpms_manager_interface, 1);
            for (const auto &global : globals[wl_output_interface.name]) {
                require(global.version >= 4, "Wayland DPMS output names are unavailable");
                auto *output = static_cast<wl_output *>(wl_registry_bind(registry, global.name, &wl_output_interface, 4));
                auto state = std::make_unique<Power>();
                listen(output, state.get());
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
        Output *right = nullptr;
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
        return {ordered, physical.at(ids[1])};
    }

    void apply(const QStringList &ids, const QJsonObject &request, bool &dispatched)
    {
        const auto connectors = request.value("connectors").toObject();
        const auto settings = request.value("settings").toArray();
        const auto current = request.value("current").toArray();
        const auto target = request.value("target").toArray();
        const QJsonArray high{3840, 2160, 160000};
        const auto lowTiming = [](const QJsonArray &timing) {
            return timing.size() == 3 && timing[0] == 3840 && timing[1] == 2160
                && timing[2].toInt() >= 59990 && timing[2].toInt() <= 60010;
        };
        require(settings.size() == 2 && current.size() == 2
                && ((current[1] == high && lowTiming(target))
                    || (lowTiming(current[1].toArray()) && target == high)),
                "requested transition is outside the opt-in timings");

        auto guard = [&]() {
            const auto live = pair(ids, connectors);
            for (int index = 0; index < 2; ++index) {
                const auto view = live.snapshots[index].toObject();
                require(view.value("settings") == settings[index] && view.value("current") == current[index]
                        && view.value("settings").toObject().value("enabled") == 1,
                        "Wayland current timings or settings changed");
            }
            const auto right = settings[1].toObject();
            require(right.value("hdr") == 0, "right output must be SDR");
            require(power.size() == 2, "Wayland DPMS does not report the exact output pair");
            QStringList powered;
            for (const auto &state : power) {
                if (state->done && state->reportedMode && state->supported && state->mode == 0) {
                    powered.append(state->name);
                }
            }
            QStringList expectedNames{connectors.value(ids[0]).toString(), connectors.value(ids[1]).toString()};
            powered.sort();
            expectedNames.sort();
            require(powered == expectedNames, "both exact Wayland outputs must report DPMS on");
            require(drmOutputs() == connectors, "DRM topology changed before apply");
            const auto source = live.right->uniqueMode(current[1].toArray());
            require(source == live.right->current, "right Wayland current mode changed");
            return std::tuple(live.right, source, live.right->uniqueMode(target));
        };

        const auto [output, source, mode] = guard();
        topologyChanged = false;
        sync();
        require(!topologyChanged && guard() == std::tuple(output, source, mode),
                "Wayland output or mode objects changed before apply");
        dispatched = true;
        // These objects come from the same connection and enumeration.
        // Issue one atomic KWin configuration with exactly one mode request.
        kde_output_configuration_v2_mode(config, output->proxy, mode);
        kde_output_configuration_v2_apply(config);
        sync();
        if (rejected && !acknowledged) {
            // Only reissue a retry for a definite rejection whose readback
            // still matches the same devices, modes, settings and power.
            sync();
            require(!topologyChanged && guard() == std::tuple(output, source, mode),
                    "output state changed after KWin rejected the mode change");
            throw ApplyRejected();
        }
        require(acknowledged && !rejected, "KWin did not acknowledge the mode change");
        sync();
        const auto readback = pair(ids, connectors);
        require(!topologyChanged && readback.right == output && drmOutputs() == connectors,
                "output identity changed before the mode change could be confirmed");
        for (int index = 0; index < 2; ++index) {
            const auto view = readback.snapshots[index].toObject();
            require(view.value("settings") == settings[index]
                    && view.value("current") == (index == 1 ? QJsonValue(target) : current[0]),
                    "mode change acknowledged without matching output readback");
        }
    }

private:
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
    kde_output_configuration_v2 *config = nullptr;
    std::map<std::string, std::vector<Global>> globals;
    std::vector<std::unique_ptr<Output>> outputs;
    std::vector<std::unique_ptr<Power>> power;
    bool topologyChanged = false;
    bool acknowledged = false;
    bool rejected = false;
};
}

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    bool dispatched = false;
    try {
        require(argc == 2 && (std::string_view(argv[1]) == "read" || std::string_view(argv[1]) == "apply"),
                "expected read or apply");
        const bool apply = std::string_view(argv[1]) == "apply";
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
        Connection connection(apply);
        if (apply) {
            connection.apply(ids, request, dispatched);
            puts("true");
        } else {
            const auto pair = connection.pair(ids, connectors);
            require(drmOutputs() == connectors, "DRM topology changed during snapshot");
            fputs(QJsonDocument(pair.snapshots).toJson(QJsonDocument::Compact).constData(), stdout);
        }
        return 0;
    } catch (const ApplyRejected &error) {
        fprintf(stderr, "%s\n", error.what());
        return 4;
    } catch (const std::exception &error) {
        fprintf(stderr, "%s\n", error.what());
        return dispatched ? 3 : 2;
    }
}
