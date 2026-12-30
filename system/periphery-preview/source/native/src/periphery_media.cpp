#include "periphery_media.h"

#include <QDBusArgument>
#include <QDBusPendingCallWatcher>
#include <QDBusPendingReply>
#include <QDBusVariant>
#include <QUuid>
#include <QTimer>
#include <cerrno>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace KWin {
namespace {
const QString servicePrefix = QStringLiteral("org.mpris.MediaPlayer2.");
const QString busService = QStringLiteral("org.freedesktop.DBus");
const QString busPath = QStringLiteral("/org/freedesktop/DBus");
const QString playerPath = QStringLiteral("/org/mpris/MediaPlayer2");
const QString playerInterface = QStringLiteral("org.mpris.MediaPlayer2.Player");
const QString rootInterface = QStringLiteral("org.mpris.MediaPlayer2");
const QString propertiesInterface = QStringLiteral("org.freedesktop.DBus.Properties");

QVariant unbox(QVariant value)
{
    while (value.metaType() == QMetaType::fromType<QDBusVariant>()) {
        value = value.value<QDBusVariant>().variant();
    }
    return value;
}

QVariantMap mapValue(const QVariant &value)
{
    const auto unboxed = unbox(value);
    if (unboxed.metaType() == QMetaType::fromType<QDBusArgument>()) {
        return qdbus_cast<QVariantMap>(unboxed.value<QDBusArgument>());
    }
    return unboxed.toMap();
}

bool propertyBool(const QVariantMap &properties, const QString &name)
{
    const auto value = unbox(properties.value(name));
    // Do not treat a malformed string such as "false" as an enabled capability.
    return value.metaType() == QMetaType::fromType<bool>() && value.toBool();
}

QString cleanText(const QVariant &value)
{
    QString text = unbox(value).toString().left(512);
    // Labels are plain text, never markup or control sequences.
    for (auto &c : text) {
        if (c.isNull() || c.category() == QChar::Other_Control) c = QLatin1Char(' ');
    }
    return text.simplified();
}
}

bool peripheryPrivateBusVerified()
{
    const QByteArray runtime = qgetenv("XDG_RUNTIME_DIR");
    const QByteArray address = qgetenv("DBUS_SESSION_BUS_ADDRESS");
    if (qgetenv("PERIPHERY_NATIVE_TEST") != "1" || !runtime.startsWith("/tmp/periphery-native-")
        || runtime.indexOf('/', 5) != -1 || !address.startsWith("unix:")
        || address.size() > 8192) return false;
    const int directory = ::open(runtime.constData(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (directory < 0) return false;
    struct stat info;
    if (::fstat(directory, &info) != 0 || !S_ISDIR(info.st_mode)
        || info.st_uid != ::geteuid() || (info.st_mode & 07777) != 0700) {
        ::close(directory);
        return false;
    }
    const int marker = ::openat(directory, ".periphery-private-bus", O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    ::close(directory);
    if (marker < 0) return false;
    bool valid = ::fstat(marker, &info) == 0 && S_ISREG(info.st_mode)
        && info.st_uid == ::geteuid() && (info.st_mode & 07777) == 0600
        && info.st_nlink == 1 && info.st_size == address.size();
    QByteArray contents;
    if (valid) {
        char buffer[8193];
        ssize_t count;
        while ((count = ::read(marker, buffer, sizeof(buffer))) != 0) {
            if (count < 0) {
                if (errno == EINTR) continue;
                valid = false;
                break;
            }
            contents.append(buffer, count);
            if (contents.size() > address.size()) { valid = false; break; }
        }
    }
    ::close(marker);
    return valid && contents == address;
}

PeripheryMediaAdapter::PeripheryMediaAdapter(QObject *parent)
    : QObject(parent)
    , m_connectionName(QStringLiteral("periphery-media-") + QUuid::createUuid().toString(QUuid::Id128))
    , m_bus(QStringLiteral("periphery-media-disabled"))
{
    const QString address = qEnvironmentVariable("DBUS_SESSION_BUS_ADDRESS");
    if (!peripheryPrivateBusVerified()) return;
    m_bus = QDBusConnection::connectToBus(address, m_connectionName);
    if (!m_bus.isConnected()) return;
    m_enabled = m_bus.connect(busService, busPath, busService, QStringLiteral("NameOwnerChanged"), this,
                             SLOT(onNameOwnerChanged(QString,QString,QString)))
        && m_bus.connect(QString(), playerPath, propertiesInterface, QStringLiteral("PropertiesChanged"), this,
                         SLOT(onPropertiesChanged(QString,QVariantMap,QStringList,QDBusMessage)));
    if (!m_enabled) return;

    call(busService, busPath, busService, QStringLiteral("ListNames"), {}, [this](const QDBusMessage &reply) {
        const QDBusPendingReply<QStringList> names = QDBusPendingCall::fromCompletedCall(reply);
        if (names.isError()) return;
        for (const auto &name : names.value()) {
            if (name.startsWith(servicePrefix) && !m_nameOwners.contains(name)) discover(name);
        }
    });
}

PeripheryMediaAdapter::~PeripheryMediaAdapter()
{
    m_stopping = true;
    m_enabled = false;
    QDBusConnection::disconnectFromBus(m_connectionName);
}

void PeripheryMediaAdapter::call(const QString &destination, const QString &path, const QString &interface,
                                 const QString &method, const QVariantList &arguments, ReplyHandler handler)
{
    if (!m_enabled || m_stopping) return;
    auto request = QDBusMessage::createMethodCall(destination, path, interface, method);
    request.setArguments(arguments);
    request.setAutoStartService(false);
    auto *watcher = new QDBusPendingCallWatcher(m_bus.asyncCall(request, 1500), this);
    connect(watcher, &QDBusPendingCallWatcher::finished, this,
            [this, handler = std::move(handler)](QDBusPendingCallWatcher *finished) {
        const QDBusMessage reply = finished->reply();
        finished->deleteLater();
        if (!m_stopping) handler(reply);
    });
}

void PeripheryMediaAdapter::discover(const QString &name)
{
    const auto epoch = ++m_nameEpochs[name];
    call(busService, busPath, busService, QStringLiteral("GetNameOwner"), {name},
         [this, name, epoch](const QDBusMessage &reply) {
        if (m_nameEpochs.value(name) != epoch) return;
        const QDBusPendingReply<QString> owner = QDBusPendingCall::fromCompletedCall(reply);
        if (!owner.isError() && owner.value().startsWith(QLatin1Char(':'))) attachOwner(name, owner.value());
    });
}

void PeripheryMediaAdapter::onNameOwnerChanged(const QString &name, const QString &, const QString &newOwner)
{
    if (!name.startsWith(servicePrefix)) return;
    ++m_nameEpochs[name]; // Invalidate any in-flight GetNameOwner reply.
    if (newOwner.isEmpty()) removeName(name);
    else attachOwner(name, newOwner);
}

void PeripheryMediaAdapter::removeName(const QString &name)
{
    const QString oldOwner = m_nameOwners.take(name);
    const auto player = m_players.value(oldOwner);
    if (!player) return;
    player->names.remove(name);
    if (player->names.isEmpty()) {
        m_players.remove(oldOwner);
        if (player->pending && player->pid > 0) {
            player->pending = false;
            Q_EMIT controlFinished(player->pid, false, QStringLiteral("The media player disconnected."));
        }
    }
    if (player->pid > 0) Q_EMIT stateChanged(player->pid);
}

void PeripheryMediaAdapter::attachOwner(const QString &name, const QString &owner)
{
    if (!owner.startsWith(QLatin1Char(':')) || m_nameOwners.value(name) == owner) return;
    removeName(name);
    m_nameOwners.insert(name, owner);
    auto player = m_players.value(owner);
    if (player) {
        player->names.insert(name);
        return;
    }
    player = std::make_shared<Player>();
    player->owner = owner;
    player->names.insert(name);
    m_players.insert(owner, player);
    call(busService, busPath, busService, QStringLiteral("GetConnectionUnixProcessID"), {owner},
         [this, weak = std::weak_ptr<Player>(player)](const QDBusMessage &reply) {
        const auto p = weak.lock();
        if (!current(p)) return;
        const QDBusPendingReply<uint> pid = QDBusPendingCall::fromCompletedCall(reply);
        if (pid.isError() || pid.value() == 0) return;
        p->pid = pid.value();
        Q_EMIT stateChanged(p->pid); // A second owner with this PID makes it ambiguous immediately.
        refresh(p);
        refreshIdentity(p);
    });
}

bool PeripheryMediaAdapter::current(const PlayerPtr &player) const
{
    return player && !m_stopping && m_players.value(player->owner) == player;
}

void PeripheryMediaAdapter::refresh(const PlayerPtr &player)
{
    if (!current(player) || player->pid <= 0) return;
    if (player->refreshing) {
        player->refreshAgain = true;
        return;
    }
    player->refreshing = true;
    const auto revision = player->revision;
    const auto serial = ++player->refreshSerial;
    call(player->owner, playerPath, propertiesInterface, QStringLiteral("GetAll"), {playerInterface},
         [this, weak = std::weak_ptr<Player>(player), revision, serial](const QDBusMessage &reply) {
        const auto p = weak.lock();
        if (!current(p)) return;
        p->refreshing = false;
        if (revision == p->revision) {
            const QDBusPendingReply<QVariantMap> values = QDBusPendingCall::fromCompletedCall(reply);
            if (!values.isError()) {
                p->properties = values.value();
                const QString status = unbox(p->properties.value(QStringLiteral("PlaybackStatus"))).toString();
                p->ready = status == QLatin1String("Playing") || status == QLatin1String("Paused") || status == QLatin1String("Stopped");
            } else {
                p->ready = false;
            }
            if (p->awaitingControlRefresh && serial > p->controlRefreshAfter) {
                p->pending = false;
                p->awaitingControlRefresh = false;
                Q_EMIT controlFinished(p->pid, p->ready, p->ready ? QString()
                    : QStringLiteral("Could not verify the media player's updated state."));
            }
            Q_EMIT stateChanged(p->pid);
        } else {
            p->refreshAgain = true; // Never overwrite a newer PropertiesChanged signal with an older snapshot.
        }
        if (p->refreshAgain) {
            p->refreshAgain = false;
            refresh(p);
        }
    });
}

void PeripheryMediaAdapter::refreshIdentity(const PlayerPtr &player)
{
    if (!current(player) || player->pid <= 0) return;
    if (player->identityRefreshing) { player->identityRefreshAgain = true; return; }
    player->identityRefreshing = true;
    const auto revision = player->identityRevision;
    call(player->owner, playerPath, propertiesInterface, QStringLiteral("GetAll"), {rootInterface},
         [this, weak = std::weak_ptr<Player>(player), revision](const QDBusMessage &reply) {
        const auto p = weak.lock();
        if (!current(p)) return;
        p->identityRefreshing = false;
        if (revision == p->identityRevision) {
            const QDBusPendingReply<QVariantMap> values = QDBusPendingCall::fromCompletedCall(reply);
            if (!values.isError()) {
                p->identity = cleanText(values.value().value(QStringLiteral("Identity")));
                Q_EMIT stateChanged(p->pid);
            }
        } else {
            p->identityRefreshAgain = true;
        }
        if (p->identityRefreshAgain) {
            p->identityRefreshAgain = false;
            refreshIdentity(p);
        }
    });
}

void PeripheryMediaAdapter::onPropertiesChanged(const QString &interface, const QVariantMap &changed,
                                               const QStringList &invalidated, const QDBusMessage &message)
{
    const auto player = m_players.value(message.service());
    if (!current(player)) return;
    if (interface == rootInterface) {
        if (changed.contains(QStringLiteral("Identity")) || invalidated.contains(QStringLiteral("Identity"))) {
            ++player->identityRevision;
        }
        if (changed.contains(QStringLiteral("Identity"))) {
            player->identity = cleanText(changed.value(QStringLiteral("Identity")));
            if (player->pid > 0) Q_EMIT stateChanged(player->pid);
        }
        if (invalidated.contains(QStringLiteral("Identity"))) {
            player->identity.clear();
            if (player->pid > 0) Q_EMIT stateChanged(player->pid);
            refreshIdentity(player);
        }
        return;
    }
    if (interface != playerInterface) return;
    ++player->revision;
    for (auto it = changed.cbegin(); it != changed.cend(); ++it) player->properties.insert(it.key(), it.value());
    for (const auto &key : invalidated) player->properties.remove(key);
    const QString status = unbox(player->properties.value(QStringLiteral("PlaybackStatus"))).toString();
    if (status != QLatin1String("Playing") && status != QLatin1String("Paused") && status != QLatin1String("Stopped")) {
        player->ready = false;
    }
    if (player->pid > 0) Q_EMIT stateChanged(player->pid);
    if (!invalidated.isEmpty() || !player->ready) refresh(player);
}

PeripheryMediaAdapter::PlayerPtr PeripheryMediaAdapter::playerForPid(qint64 pid) const
{
    if (!m_enabled || pid <= 0) return {};
    PlayerPtr result;
    for (const auto &player : m_players) {
        if (player->pid != pid) continue;
        if (result) return {}; // Multiple distinct bus owners: do not guess which player controls this app.
        result = player;
    }
    return result && result->ready ? result : PlayerPtr{};
}

PeripheryMediaState PeripheryMediaAdapter::stateForPid(qint64 pid) const
{
    PeripheryMediaState state;
    const auto player = playerForPid(pid);
    if (!player) return state;
    state.available = true;
    state.pending = player->pending;
    state.playbackStatus = unbox(player->properties.value(QStringLiteral("PlaybackStatus"))).toString();
    state.identity = player->identity;
    const auto metadata = mapValue(player->properties.value(QStringLiteral("Metadata")));
    state.title = cleanText(metadata.value(QStringLiteral("xesam:title")));
    const auto artists = unbox(metadata.value(QStringLiteral("xesam:artist")));
    const QStringList artistList = artists.metaType() == QMetaType::fromType<QDBusArgument>()
        ? qdbus_cast<QStringList>(artists.value<QDBusArgument>()) : artists.toStringList();
    state.artist = cleanText(artistList.join(QStringLiteral(", ")));
    const bool playing = state.playbackStatus == QLatin1String("Playing");
    state.canToggle = !state.pending && propertyBool(player->properties, QStringLiteral("CanControl"))
        && propertyBool(player->properties, playing ? QStringLiteral("CanPause") : QStringLiteral("CanPlay"));
    return state;
}

bool PeripheryMediaAdapter::requestPlayPause(qint64 pid)
{
    const auto state = stateForPid(pid);
    if (!state.canToggle) return false;
    const auto player = playerForPid(pid);
    if (!current(player)) return false;
    player->pending = true;
    const auto controlSerial = ++player->controlSerial;
    // Even a responsive service can continually invalidate snapshots. Bound
    // the whole settlement, not just each individual D-Bus request.
    QTimer::singleShot(5000, this, [this, weak = std::weak_ptr<Player>(player), controlSerial]() {
        const auto p = weak.lock();
        if (!current(p) || !p->pending || p->controlSerial != controlSerial) return;
        ++p->controlSerial;
        p->pending = false;
        p->awaitingControlRefresh = false;
        p->ready = false;
        ++p->revision;
        Q_EMIT controlFinished(p->pid, false, QStringLiteral("Timed out confirming the media player's updated state."));
        Q_EMIT stateChanged(p->pid);
        refresh(p);
    });
    Q_EMIT stateChanged(pid);
    // MPRIS PlayPause itself requires CanPause even when stopped. Explicit
    // Play/Pause preserve UI toggle semantics for playable, nonpausable media.
    const QString method = state.playbackStatus == QLatin1String("Playing")
        ? QStringLiteral("Pause") : QStringLiteral("Play");
    call(player->owner, playerPath, playerInterface, method, {},
         [this, weak = std::weak_ptr<Player>(player), controlSerial](const QDBusMessage &reply) {
        const auto p = weak.lock();
        if (!current(p) || p->controlSerial != controlSerial) return;
        const bool success = reply.type() != QDBusMessage::ErrorMessage;
        // A timeout has an uncertain outcome. Disable further controls until
        // fresh properties establish the real state; never retry it ourselves.
        if (!success) {
            p->pending = false;
            p->awaitingControlRefresh = false;
            p->ready = false;
            ++p->revision; // Invalidate snapshots captured before this error.
            Q_EMIT controlFinished(p->pid, false, reply.errorMessage());
        } else {
            p->awaitingControlRefresh = true;
            p->controlRefreshAfter = p->refreshSerial;
        }
        Q_EMIT stateChanged(p->pid);
        // The method reply alone is not proof of a playback change. Display only
        // actual properties, including players that update after returning.
        refresh(p);
    });
    return true;
}

} // namespace KWin
