// Optional real MPRIS integration for the isolated Periphery prototype.
#pragma once

#include <QDBusConnection>
#include <QDBusMessage>
#include <QHash>
#include <QObject>
#include <QSet>
#include <QString>
#include <QVariantMap>
#include <functional>
#include <memory>

namespace KWin {

// Filesystem-only check, safe to call from Effect::supported() before any bus
// access. A launcher must have recorded this exact private bus in its runtime.
bool peripheryPrivateBusVerified();

struct PeripheryMediaState
{
    bool available = false;
    bool canToggle = false;
    bool pending = false;
    QString playbackStatus;
    QString title;
    QString artist;
    QString identity;
};

// Never observes the live desktop bus. Every request is asynchronous, bounded,
// and directed to a unique bus owner after its Unix PID has been verified.
class PeripheryMediaAdapter final : public QObject
{
    Q_OBJECT
public:
    explicit PeripheryMediaAdapter(QObject *parent = nullptr);
    ~PeripheryMediaAdapter() override;

    bool isEnabled() const { return m_enabled; }
    PeripheryMediaState stateForPid(qint64 pid) const;
    // Returns true only when a request was queued, not when playback changed.
    bool requestPlayPause(qint64 pid);

Q_SIGNALS:
    void stateChanged(qint64 pid);
    void controlFinished(qint64 pid, bool success, const QString &error);

private Q_SLOTS:
    void onNameOwnerChanged(const QString &name, const QString &oldOwner, const QString &newOwner);
    void onPropertiesChanged(const QString &interface, const QVariantMap &changed,
                             const QStringList &invalidated, const QDBusMessage &message);

private:
    struct Player {
        QString owner;
        QSet<QString> names;
        qint64 pid = 0;
        QVariantMap properties;
        QString identity;
        bool ready = false;
        bool pending = false;
        bool refreshing = false;
        bool refreshAgain = false;
        quint64 revision = 0;
        quint64 refreshSerial = 0;
        quint64 controlRefreshAfter = 0;
        quint64 controlSerial = 0;
        bool awaitingControlRefresh = false;
        quint64 identityRevision = 0;
        bool identityRefreshing = false;
        bool identityRefreshAgain = false;
    };
    using PlayerPtr = std::shared_ptr<Player>;
    using ReplyHandler = std::function<void(const QDBusMessage &)>;

    void call(const QString &destination, const QString &path, const QString &interface,
              const QString &method, const QVariantList &arguments, ReplyHandler handler);
    void discover(const QString &name);
    void attachOwner(const QString &name, const QString &owner);
    void removeName(const QString &name);
    void refresh(const PlayerPtr &player);
    void refreshIdentity(const PlayerPtr &player);
    bool current(const PlayerPtr &player) const;
    PlayerPtr playerForPid(qint64 pid) const;

    QString m_connectionName;
    QDBusConnection m_bus;
    bool m_enabled = false;
    bool m_stopping = false;
    QHash<QString, QString> m_nameOwners;
    QHash<QString, quint64> m_nameEpochs;
    QHash<QString, PlayerPtr> m_players;
};

} // namespace KWin
