// Experimental native KWin effect. Deliberately guarded to isolated test sessions.
#include <effect/effect.h>
#include <core/outputbackend.h>
#include <core/rendertarget.h>
#include <effect/effecthandler.h>
#include <effect/effectwindow.h>
#include <input_event.h>
#include <input.h>
#include <main.h>
#include <pointer_input.h>
#include <wayland_server.h>
#include <window.h>
#include <wayland/seat.h>
#include <wayland/surface.h>

#include "periphery_geometry.h"
#include "periphery_layout.h"
#include "periphery_chrome.h"
#include "periphery_media.h"
#include "periphery_media_widget.h"

#include <QFile>
#include <QElapsedTimer>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMatrix4x4>
#include <QPointer>
#include <QSaveFile>
#include <QSet>
#include <QTimer>
#include <algorithm>
#include <cmath>
#include <limits>

namespace KWin {

class PeripheryNativeEffect final : public Effect
{
    Q_OBJECT
public:
    PeripheryNativeEffect()
    {
        connect(effects, &EffectsHandler::windowAdded, this, &PeripheryNativeEffect::trackWindow);
        connect(effects, &EffectsHandler::windowClosed, this, &PeripheryNativeEffect::forgetWindow);
        connect(&m_media, &PeripheryMediaAdapter::stateChanged, this, [this](qint64 pid) {
            for (auto *w : m_windows.keys()) if (w->pid() == pid) m_widgetRenderFailed.remove(w);
            effects->addRepaintFull();
            publish();
        });
        connect(effects, &EffectsHandler::windowActivated, this, [this](EffectWindow *w) {
            updateSuspension();
            // Alt-Tab or another ordinary activation should expose the app,
            // while clicking the compact playback control preserves focus.
            if (!m_suspended && (compactMedia(w) || compactIcon(w))) {
                if (m_tilePressed == w) {
                    m_tilePressed = nullptr;
                    m_suppressedButtons.insert(m_tilePressButton);
                }
                restoreWindow(w);
                effects->addRepaintFull();
                publish();
            }
        });
        for (auto *w : effects->stackingOrder()) trackWindow(w);
        m_stateTimer.setInterval(80);
        connect(&m_stateTimer, &QTimer::timeout, this, [this](){updateSuspension();refreshMediaHover(effects->cursorPos());publish();});
        m_stateTimer.start();
        publish();
    }
    ~PeripheryNativeEffect() override
    {
        effects->makeOpenGLContextCurrent();
        m_mediaTextures.clear();
        m_chromeTextures.clear();
        m_mediaDetailsTexture.reset();
        // When fully suspended, native KWin owns pointer focus and any held
        // gesture. Unloading must not synthesize a leave into that native stream.
        if (m_intercepting || !m_pressedButtons.isEmpty()) {
            auto *seat = waylandServer()->seat();
            for (auto button : std::as_const(m_pressedButtons)) seat->notifyPointerButton(button, PointerButtonState::Released);
            seat->notifyPointerFrame();
            seat->notifyPointerLeave();
            if (m_intercepting) effects->stopMouseInterception(this);
            // KWin may already have stopped interception before invoking this
            // destructor. Our seat leave above must not invalidate its restored
            // focus while leaving the pointer handler's cached window unchanged.
            // Force one ordinary native hit-test, also when the pointer never
            // leaves the same window after unload. Held buttons defer update
            // normally until their release.
            input()->pointer()->setFocus(nullptr);
            input()->pointer()->update();
        }
        effects->addRepaintFull();
    }
    static bool supported()
    {
        // The private marker alone must never authorize a physical (DRM) seat.
        // These backend classes are private and have no installed headers.
        if (!peripheryPrivateBusVerified() || !waylandServer()) return false;
        const auto *backend = kwinApp()->outputBackend();
        return backend && (backend->inherits("KWin::VirtualBackend")
                           || backend->inherits("KWin::Wayland::WaylandBackend"));
    }
    bool isActive() const override { return (!m_suspended && !m_windows.isEmpty()) || m_intercepting; }
    int requestedEffectChainPosition() const override { return 70; }

    void prePaintScreen(ScreenPrePaintData &data) override
    {
        if (!m_suspended && !m_windows.isEmpty()) data.mask |= PAINT_SCREEN_WITH_TRANSFORMED_WINDOWS;
        effects->prePaintScreen(data);
    }
    void prePaintWindow(RenderView *view, EffectWindow *w, WindowPrePaintData &data) override
    {
        if (isTransformed(w)) { data.setTransformed(); data.setTranslucent(); }
        effects->prePaintWindow(view, w, data);
    }
    bool paintScreen(const RenderTarget &target, const RenderViewport &viewport, int mask,
                     const Region &region, LogicalOutput *screen) override
    {
        // KWin 6.8 reports failed frames (e.g. GPU reset) through the paint
        // chain. Never issue overlay GL commands after a downstream failure.
        if (!effects->paintScreen(target, viewport, mask, region, screen)) return false;
        if (!mediaDetailsVisible()) return true;
        const auto media=m_media.stateForPid(m_hoveredMedia->pid());
        const QString identity=media.identity.isEmpty()?m_hoveredMedia->caption():media.identity;
        const QString subtitle=media.artist.isEmpty()?identity:media.artist+QStringLiteral(" · ")+identity;
        const auto rect=mediaDetailsRect();
        if (!m_mediaDetailsTexture) m_mediaDetailsTexture=std::make_shared<PeripheryChrome::Texture>();
        m_mediaDetailsTexture->setContent({PeripheryChrome::Kind::MediaDetails,rect.size().toSize(),m_hoveredMedia->icon(),
                                          media.title.isEmpty()?identity:media.title,false,false,subtitle});
        // This is a read-only tooltip, deliberately absent from input hit tests.
        m_mediaDetailsTexture->paint(target,viewport,rect,region);
        return true;
    }
    bool paintWindow(const RenderTarget &target, const RenderViewport &viewport, EffectWindow *w,
                     int mask, const Region &region, WindowPaintData &data) override
    {
        if (m_suspended) return effects->paintWindow(target, viewport, w, mask, region, data);
        if (compactMedia(w)) {
            const auto media = m_media.stateForPid(w->pid());
            auto &texture = m_mediaTextures[w];
            if (!texture) texture = std::make_shared<PeripheryWidget::Texture>();
            texture->setContent({w->icon(), media.title.isEmpty() ? w->caption() : media.title,
                                 media.playbackStatus, media.canToggle, media.pending,
                                 m_hoveredMedia==w,m_tilePressed==w});
            if (texture->paint(target, viewport, mediaRect(w), region, data.opacity())) return true;
            // Never leave a widget hit target over a failed/unpainted widget.
            m_widgetRenderFailed.insert(w);
            effects->addRepaintFull();
        }
        if (compactIcon(w)) {
            auto &texture = m_chromeTextures[w];
            if (!texture) texture = std::make_shared<PeripheryChrome::Texture>();
            const auto rect = compactRect(w);
            texture->setContent({PeripheryChrome::Kind::Icon, rect.size().toSize(), w->icon(), w->caption(), effects->activeWindow()==w, cleanDemo(),{}});
            if (texture->paint(target, viewport, rect, region, data.opacity())) return true;
            m_chromeRenderFailed.insert(w);
            effects->addRepaintFull();
        }
        if (isTransformed(w)) {
            const auto t = transformFor(w);
            data.setXScale(data.xScale() * t.scale);
            data.setYScale(data.yScale() * t.scale);
            data.setXTranslation(data.xTranslation() + t.position.x() - w->frameGeometry().x());
            data.setYTranslation(data.yTranslation() + t.position.y() - w->frameGeometry().y());
            mask |= PAINT_WINDOW_TRANSFORMED;
        }
        // Software quad clipping does not account for our root transform.
        // A finite full-target device clip selects hardware clipping, preserving
        // the complete client texture even when moved toward the screen edges.
        const Region deviceClip = isTransformed(w) ? (region & target.transformedRect()) : region;
        if (!effects->paintWindow(target, viewport, w, mask, deviceClip, data)) return false;
        if (m_windows.contains(w) && chromeEnabled(w) && (m_windows.value(w).scale < .999999 || titlebarRect(w).height() > nativeTop(w)*m_windows.value(w).scale + .000001)) {
            auto &texture = m_chromeTextures[w];
            if (!texture) texture = std::make_shared<PeripheryChrome::Texture>();
            const auto rect = titlebarRect(w);
            texture->setContent({PeripheryChrome::Kind::Titlebar, rect.size().toSize(), w->icon(), w->caption(), effects->activeWindow()==w, cleanDemo(),{}});
            if (!texture->paint(target,viewport,rect,region,data.opacity())) { m_chromeRenderFailed.insert(w);effects->addRepaintFull(); }
        }
        return true;
    }
    void pointerMotion(PointerMotionEvent *event) override
    {
        if (m_suspended) return;
        refreshMediaHover(event->position);
        auto *seat = waylandServer()->seat();
        seat->setTimestamp(event->timestamp);
        if (m_tilePressed) {
            if (QLineF(m_tilePressPoint, event->position).length() < 8.) {
                seat->notifyPointerLeave();
                return;
            }
            auto *w = m_tilePressed;
            m_tilePressed = nullptr;
            if (m_windows.contains(w)) {
                m_dragged = w;
                m_dragButton = m_tilePressButton;
                auto &t = m_windows[w];
                m_grab = QPointF(w->width() / 2., 0.);
                m_headerGrabFraction = .5;
                const double offsetY = nativeTop(w)*t.scale-PeripheryLayout::headerHeight(t.scale,nativeTop(w),outputGeometry(w),chromeEnabled(w))*.5;
                t.position = PeripheryLayout::contain(event->position-QPointF(m_grab.x()*t.scale,offsetY),w->size(),t.scale,nativeTop(w),outputGeometry(w),chromeEnabled(w));
                m_dragStartPointer = event->position;
                m_dragStartTransform = t;
                m_grabError = m_grabClampDistance = 0.;
                effects->activateWindow(w);
                if (m_suspended) return;
            }
        }
        if (m_dragged && m_windows.contains(m_dragged)) {
            auto &t = m_windows[m_dragged];
            const auto destination = outputAt(event->position);
            if (multiOutputPreview() && destination != outputGeometry(m_dragged)) {
                // Crossing outputs rebases the drag once, maintaining the same
                // client-local horizontal grip and header fraction.
                const double scale = PeripheryLayout::scaleFor(event->position,destination,m_dragged->size(),nativeTop(m_dragged),chromeEnabled(m_dragged));
                const QPointF offset(m_grab.x()*scale,nativeTop(m_dragged)*scale-PeripheryLayout::headerHeight(scale,nativeTop(m_dragged),destination,chromeEnabled(m_dragged))*(1.-m_headerGrabFraction));
                t = {PeripheryLayout::contain(event->position-offset,m_dragged->size(),scale,nativeTop(m_dragged),destination,chromeEnabled(m_dragged)),scale,PeripheryGeometry::containPoint(event->position,destination)};
                m_dragStartPointer=event->position;
                m_dragStartTransform=t;
            }
            const auto result = PeripheryLayout::drag(outputGeometry(m_dragged), m_dragged->size(), nativeTop(m_dragged), m_dragStartTransform, m_grab.x(), m_headerGrabFraction, m_dragStartPointer, event->position, chromeEnabled(m_dragged));
            t = result.transform;
            m_grabError = result.grabError;
            m_grabClampDistance = QLineF(QPointF(), result.constraintDelta).length();
            effects->addRepaintFull();
            publish();
            return;
        }
        EffectWindow *target = m_grabbed ? m_grabbed : windowAt(event->position);
        focusPointer(target,event->position,m_grabbed != nullptr);
        seat->notifyPointerMotion(event->position);
        seat->notifyPointerFrame();
    }
    void pointerButton(PointerButtonEvent *event) override
    {
        // Drain an interrupted gesture without leaking an unmatched release to
        // the native client. The timer hands input back only after all physical
        // buttons are up, and likewise never intercepts a native held gesture.
        if (m_suspended) return;
        refreshMediaHover(event->position);
        auto *seat = waylandServer()->seat();
        seat->setTimestamp(event->timestamp);
        const bool pressed = event->state == PointerButtonState::Pressed;
        if (m_suppressedButtons.contains(event->nativeButton)) {
            if (!pressed) m_suppressedButtons.remove(event->nativeButton);
            maybeStopInterception();
            publish();
            return;
        }
        if (m_tilePressed) {
            if (pressed) m_suppressedButtons.insert(event->nativeButton);
            if (!pressed && event->button == Qt::LeftButton) {
                auto *w = m_tilePressed;
                m_tilePressed = nullptr;
                if ((compactMedia(w) || compactIcon(w)) && compactRect(w).contains(event->position)
                    && QLineF(m_tilePressPoint, event->position).length() < 8.) {
                    if (m_tileIsIcon) { restoreWindow(w); effects->activateWindow(w); effects->addRepaintFull(); }
                    else m_media.requestPlayPause(w->pid());
                }
                seat->notifyPointerLeave();
                seat->notifyPointerFrame();
                refreshMediaHover(event->position);
                effects->addRepaintFull();
                publish();
            }
            return;
        }
        if (m_dragged) {
            if (pressed) m_suppressedButtons.insert(event->nativeButton);
            if (!pressed && event->button==Qt::LeftButton) {
                m_dragged=nullptr;
                focusPointer(windowAt(event->position),event->position);
                seat->notifyPointerFrame();
                effects->addRepaintFull();
                publish();
            }
            return;
        }
        EffectWindow *target = m_grabbed ? m_grabbed : windowAt(event->position);
        if (pressed && !m_grabbed) {
            const auto stack = effects->stackingOrder();
            EffectWindow *lastPopup = nullptr;
            for (auto it=stack.crbegin(); it!=stack.crend(); ++it) {
                if (!(*it)->isDeleted() && (*it)->isPopupWindow() && (*it)->window()->hasPopupGrab()) {lastPopup=*it;break;}
            }
            bool outsidePopup = lastPopup && (!target || !Window::belongToSameApplication(target->window(),lastPopup->window()));
            if (lastPopup && target && !outsidePopup && (target->hasDecoration() || m_windows.contains(target))) {
                const auto t=transformFor(target);
                const auto original=target->frameGeometry().topLeft()+(event->position-t.position)/t.scale;
                outsidePopup = (m_windows.contains(target) && titlebarRect(target).contains(event->position)) || !target->clientGeometry().contains(original);
            }
            if (outsidePopup) {
                QList<QPointer<Window>> popups;
                for (auto it=stack.crbegin(); it!=stack.crend(); ++it) {
                    auto *popup=*it;
                    // Deleted windows can remain in the effects stack for close animations.
                    if (!popup->isDeleted() && popup->isPopupWindow() && popup->window()->hasPopupGrab()) popups.append(popup->window());
                }
                for (const auto &popup : std::as_const(popups)) {
                    // Closing one popup can synchronously destroy its descendants.
                    if (popup && !popup->isDeleted()) popup->popupDone();
                }
                m_suppressedButtons.insert(event->nativeButton);
                seat->notifyPointerLeave();
                publish();
                return;
            }
        }
        if (compactMedia(target) || compactIcon(target)) {
            if (pressed && event->button == Qt::LeftButton && m_pressedButtons.isEmpty()) {
                m_tileIsIcon = compactIcon(target);
                m_tilePressed = target;
                m_tilePressPoint = event->position;
                m_tilePressButton = event->nativeButton;
            } else if (pressed) {
                m_suppressedButtons.insert(event->nativeButton);
            }
            seat->notifyPointerLeave();
            seat->notifyPointerFrame();
            refreshMediaHover(event->position);
            effects->addRepaintFull();
            publish();
            return;
        }
        if (pressed && target) {
            if (!target->isPopupWindow()) effects->activateWindow(target);
            // Activation can synchronously hand control to native XWayland or
            // a constrained client. Do not forward a new unmatched press then.
            if (m_suspended) return;
            const auto t=transformFor(target);
            if (m_windows.contains(target) && m_pressedButtons.isEmpty() && event->button==Qt::LeftButton
                && titlebarRect(target).contains(event->position)) {
                m_dragged=target;
                m_dragButton=event->nativeButton;
                m_grab=(event->position-t.position)/t.scale;
                const auto header=titlebarRect(target);
                m_headerGrabFraction=std::clamp((event->position.y()-header.y())/header.height(),0.,1.);
                m_grabError=0.;
                m_grabClampDistance=0.;
                m_dragStartPointer=event->position;
                m_dragStartTransform=t;
                seat->notifyPointerLeave();
                publish();
                return;
            }
        }
        if (pressed && !m_grabbed && m_windows.contains(target) && titlebarRect(target).contains(event->position)) {
            m_suppressedButtons.insert(event->nativeButton);
            seat->notifyPointerLeave();seat->notifyPointerFrame();publish();return;
        }
        focusPointer(target,event->position,m_grabbed != nullptr);
        if (target && target->surface()) {
            if (pressed) { m_grabbed=target; m_pressedButtons.insert(event->nativeButton); }
            seat->notifyPointerButton(event->nativeButton,event->state);
            seat->notifyPointerFrame();
        }
        if (!pressed) {
            m_pressedButtons.remove(event->nativeButton);
            if (m_pressedButtons.isEmpty()) m_grabbed=nullptr;
        }
        if (pressed && !target) ++m_backgroundClicks;
        maybeStopInterception();
        publish();
    }
    void pointerAxis(PointerAxisEvent *event) override
    {
        if (m_suspended || m_dragged || m_tilePressed) return;
        auto *seat=waylandServer()->seat();
        seat->setTimestamp(event->timestamp);
        auto *target=m_grabbed ? m_grabbed : windowAt(event->position);
        if (!m_grabbed && (compactMedia(target) || compactIcon(target)
            || (m_windows.contains(target) && titlebarRect(target).contains(event->position)))) { seat->notifyPointerLeave(); return; }
        focusPointer(target,event->position,m_grabbed != nullptr);
        seat->notifyPointerAxis(event->orientation,event->delta,event->deltaV120,event->source,event->inverted);
        seat->notifyPointerFrame();
    }
private:
    using Transform = PeripheryGeometry::Transform;
    QHash<EffectWindow*,Transform> m_windows;
    PeripheryMediaAdapter m_media;
    QHash<EffectWindow*,std::shared_ptr<PeripheryWidget::Texture>> m_mediaTextures;
    QSet<EffectWindow*> m_widgetRenderFailed;
    QHash<EffectWindow*,std::shared_ptr<PeripheryChrome::Texture>> m_chromeTextures;
    QSet<EffectWindow*> m_chromeRenderFailed;
    QPointer<EffectWindow> m_hoveredMedia;
    QElapsedTimer m_mediaHoverClock;
    bool m_showMediaDetails=false;
    std::shared_ptr<PeripheryChrome::Texture> m_mediaDetailsTexture;
    Qt::CursorShape m_cursorShape=Qt::ArrowCursor;
    bool m_tileIsIcon = false;
    double m_headerGrabFraction = .5;
    EffectWindow *m_tilePressed = nullptr;
    QPointF m_tilePressPoint;
    quint32 m_tilePressButton = 0;
    EffectWindow *m_dragged=nullptr;
    quint32 m_dragButton=0;
    EffectWindow *m_grabbed=nullptr;
    QPointF m_grab;
    QPointF m_dragStartPointer;
    Transform m_dragStartTransform;
    QSet<quint32> m_pressedButtons;
    QSet<quint32> m_suppressedButtons;
    bool m_intercepting=false;
    bool m_suspended=false;
    QString m_suspendReason;
    QElapsedTimer m_resumeSettle;
    double m_grabError=0;
    double m_grabClampDistance=0;
    int m_backgroundClicks=0;
    QTimer m_stateTimer;

    static bool hasPointerConstraint(SurfaceInterface *surface)
    {
        // In 6.8 the protocol object's lifetime and the effective region can
        // differ while transactions are pending. Respect both through unlock.
        return surface && (surface->lockedPointer() || surface->confinedPointer()
                           || surface->lockedPointerRegion() || surface->confinedPointerRegion());
    }
    void updateSuspension()
    {
        QString reason;
        // Output-local layout remains opt-in in the isolated preview.
        if (effects->screens().isEmpty() || (effects->screens().size() != 1 && !multiOutputPreview())) reason = QStringLiteral("unsupported-output-count");
        if (auto *active=effects->activeWindow(); active && active->isX11Client() && active->isNormalWindow())
            reason=QStringLiteral("active-xwayland");
        for (auto *w : effects->stackingOrder()) {
            if (!w->isDeleted() && hasPointerConstraint(w->surface()))
                reason=QStringLiteral("pointer-constraint");
            // Includes XWayland, untracked windows and inactive desktops. This
            // intentionally conservative global policy favors native game input.
            if (!w->isDeleted() && (w->isFullScreen() || w->window()->isRequestedFullScreen())) { reason = QStringLiteral("fullscreen"); break; }
        }
        if (!reason.isEmpty() && !m_suspended) {
            m_suspended = true;
            // Loading into an already fullscreen session must not interrupt
            // a gesture that was native from its first press.
            if (m_intercepting) {
                auto *seat = waylandServer()->seat();
                for (auto button : std::as_const(m_pressedButtons))
                    seat->notifyPointerButton(button, PointerButtonState::Released);
                seat->notifyPointerFrame();
                seat->notifyPointerLeave();
            }
            m_pressedButtons.clear();
            m_suppressedButtons.clear();
            m_dragged = nullptr;
            m_grabbed = nullptr;
            m_tilePressed = nullptr;
            m_hoveredMedia = nullptr;
            m_showMediaDetails = false;
            effects->addRepaintFull();
        }
        if (!reason.isEmpty()) m_resumeSettle.restart();
        m_suspendReason = reason;
        if (m_suspended && m_intercepting && input()->pointer()->buttons() == Qt::NoButton) {
            effects->stopMouseInterception(this);
            m_intercepting = false;
            input()->pointer()->setFocus(nullptr);
            input()->pointer()->update();
        }
        if (reason.isEmpty() && m_suspended && m_resumeSettle.isValid()
            && m_resumeSettle.elapsed() >= 200 && input()->pointer()->buttons() == Qt::NoButton) {
            m_suspended = false;
            // Retain focus anchors/placement through fullscreen geometry changes;
            // only fit once the window is back to its native restored geometry.
            for (auto *w : m_windows.keys()) refitWindow(w);
            effects->addRepaintFull();
        }
        if (!m_suspended && !m_windows.isEmpty() && !m_intercepting
            && input()->pointer()->buttons() == Qt::NoButton) {
            effects->startMouseInterception(this, Qt::ArrowCursor);
            m_cursorShape = Qt::ArrowCursor;
            m_intercepting = true;
        }
    }
    bool multiOutputPreview() const
    {
        // Explicit opt-in while virtual-output qualification is incomplete.
        return qEnvironmentVariable("PERIPHERY_NATIVE_MULTI_OUTPUT") == "1";
    }
    QRectF outputAt(QPointF point) const
    {
        QRectF nearest;
        double distance = std::numeric_limits<double>::max();
        for (auto *screen : effects->screens()) {
            const auto g = screen->geometry();
            const QRectF rect(g.x(), g.y(), g.width(), g.height());
            const QPointF clamped(std::clamp(point.x(),rect.left(),rect.right()),
                                  std::clamp(point.y(),rect.top(),rect.bottom()));
            const double d = QLineF(point,clamped).length();
            if (point.x() >= rect.left() && point.x() < rect.right()
                && point.y() >= rect.top() && point.y() < rect.bottom()) return rect;
            if (d < distance) { nearest=rect; distance=d; }
        }
        return nearest;
    }
    QRectF outputGeometry(EffectWindow *w) const
    {
        return outputAt(m_windows.contains(w) ? m_windows.value(w).focusAnchor : w->frameGeometry().center());
    }
    void maybeStopInterception()
    {
        if (m_intercepting && m_windows.isEmpty() && m_pressedButtons.isEmpty()
            && m_suppressedButtons.isEmpty() && !m_dragged && !m_tilePressed && !m_grabbed) {
            effects->stopMouseInterception(this);
            m_intercepting = false;
        }
    }
    bool cleanDemo() const { return qEnvironmentVariable("PERIPHERY_NATIVE_CLEAN_DEMO") == "1"; }
    double nativeTop(EffectWindow *w) const { return std::max(0., w->clientGeometry().y()-w->frameGeometry().y()); }
    bool chromeEnabled(EffectWindow *w) const { return effects->isOpenGLCompositing() && !m_chromeRenderFailed.contains(w); }
    QRectF titlebarRect(EffectWindow *w) const
    {
        return PeripheryLayout::header(m_windows.value(w),w->size(),nativeTop(w),outputGeometry(w),chromeEnabled(w));
    }
    void restoreWindow(EffectWindow *w)
    {
        if (w && m_windows.contains(w)) m_windows[w]=PeripheryLayout::place(outputGeometry(w),w->size(),outputGeometry(w).center(),nativeTop(w),chromeEnabled(w));
    }
    bool hasVisibleTransient(EffectWindow *w) const
    {
        for (auto *child : effects->stackingOrder()) {
            if (child->isDeleted() || child->isMinimized()) continue;
            for (auto *parent=child->transientFor();parent;parent=parent->transientFor()) if (parent==w) return true;
        }
        return false;
    }
    bool compactIcon(EffectWindow *w) const
    {
        return !m_suspended && w && m_windows.contains(w) && !w->isDeleted() && !w->isMinimized() && w->isOnCurrentDesktop() && w!=m_dragged && w!=m_grabbed
            && chromeEnabled(w) && !m_media.stateForPid(w->pid()).available && !hasVisibleTransient(w)
            && PeripheryLayout::iconBand(m_windows.value(w).focusAnchor,outputGeometry(w));
    }
    bool compactMedia(EffectWindow *w) const
    {
        if (m_suspended || !w || !m_windows.contains(w) || w->isDeleted() || w->isMinimized() || !w->isOnCurrentDesktop() || w == m_dragged || w == m_grabbed
            || m_widgetRenderFailed.contains(w) || !effects->isOpenGLCompositing()
            || PeripheryGeometry::scaleAt(m_windows.value(w).focusAnchor, outputGeometry(w)) > .24
            || !m_media.stateForPid(w->pid()).available) return false;
        return !hasVisibleTransient(w);
    }
    QRectF compactRect(EffectWindow *wanted) const
    {
        // Pack overlapping compact windows vertically, retaining stacking order
        // for content but using stable IDs for deterministic tile placement.
        const auto output=outputGeometry(wanted);
        QList<EffectWindow*> tiles;
        for (auto *w:m_windows.keys()) if ((compactMedia(w)||compactIcon(w)) && outputGeometry(w)==output) tiles.append(w);
        std::sort(tiles.begin(),tiles.end(),[](auto *a,auto *b){return a->internalId().toString()<b->internalId().toString();});
        QList<QRectF> placed;
        for (auto *w:tiles) {
            const auto t=m_windows.value(w);
            const auto center=QRectF(t.position,w->size()*t.scale).center();
            const double extent=compactMedia(w)?PeripheryWidget::logicalSize().width():PeripheryLayout::iconExtent;
            const QSizeF size(std::min(extent,output.width()),std::min(extent,output.height()));
            const bool left=t.focusAnchor.x()<=output.center().x();
            const double x=left?output.left():output.right()-size.width();
            double y=center.y()-size.height()/2.;
            if (t.focusAnchor.y()<=output.top()+1.) y=output.top();
            else if (t.focusAnchor.y()>=output.bottom()-1.) y=output.bottom()-size.height();
            y=std::clamp(y,output.top(),output.bottom()-size.height());
            QList<double> candidates{y,output.top(),output.bottom()-size.height()};
            for (const auto &other:placed) {
                candidates.append(std::clamp(other.bottom()+8.,output.top(),output.bottom()-size.height()));
                candidates.append(std::clamp(other.top()-8.-size.height(),output.top(),output.bottom()-size.height()));
            }
            std::sort(candidates.begin(),candidates.end(),[y](double a,double b){return std::abs(a-y)<std::abs(b-y);});
            QRectF result(QPointF(x,y),size);
            for (double candidate:candidates) {
                const QRectF attempt(QPointF(x,candidate),size);
                bool clear=true;
                for (const auto &other:placed) if (attempt.adjusted(-3.,-3.,3.,3.).intersects(other)) {clear=false;break;}
                if (clear) {result=attempt;break;}
            }
            if (w==wanted) return result;
            placed.append(result);
        }
        return {};
    }
    QRectF mediaRect(EffectWindow *w) const { return compactRect(w); }
    bool mediaDetailsVisible() const
    {
        return m_showMediaDetails && m_hoveredMedia && compactMedia(m_hoveredMedia)
            && !m_tilePressed && !m_dragged && !m_grabbed
            && m_pressedButtons.isEmpty() && m_suppressedButtons.isEmpty()
            && windowAt(effects->cursorPos())==m_hoveredMedia;
    }
    QRectF mediaDetailsRect() const
    {
        if (!mediaDetailsVisible()) return {};
        const auto output=outputGeometry(m_hoveredMedia),tile=compactRect(m_hoveredMedia);
        const QSizeF size(std::min(280.,output.width()),std::min(58.,output.height()));
        const double x=tile.center().x()<output.center().x()?tile.right()+8.:tile.left()-8.-size.width();
        return {QPointF(std::clamp(x,output.left(),output.right()-size.width()),
                        std::clamp(tile.center().y()-size.height()/2.,output.top(),output.bottom()-size.height())),size};
    }
    void refreshMediaHover(QPointF position)
    {
        EffectWindow *target=nullptr;
        bool popupGrab=false;
        for (auto *w:effects->stackingOrder()) if (!w->isDeleted() && w->isPopupWindow() && w->window()->hasPopupGrab()) {popupGrab=true;break;}
        if (!m_dragged && !m_tilePressed && !m_grabbed && m_pressedButtons.isEmpty() && m_suppressedButtons.isEmpty() && !popupGrab) {
            auto *hit=windowAt(position);
            if (compactMedia(hit)) target=hit;
        }
        bool changed=false;
        if (target!=m_hoveredMedia) {
            m_hoveredMedia=target;m_showMediaDetails=false;m_mediaHoverClock.restart();changed=true;
        } else if (target && !m_showMediaDetails && m_mediaHoverClock.isValid() && m_mediaHoverClock.elapsed()>=650) {
            m_showMediaDetails=true;changed=true;
        }
        const auto cursor=m_dragged?Qt::ClosedHandCursor:(target||m_tilePressed?Qt::PointingHandCursor:Qt::ArrowCursor);
        if (m_intercepting && cursor!=m_cursorShape) {effects->defineCursor(cursor);m_cursorShape=cursor;}
        if (changed) effects->addRepaintFull();
    }
    void refitWindow(EffectWindow *w)
    {
        if (w->window()->isRequestedFullScreen()) updateSuspension();
        if (m_suspended) { m_resumeSettle.restart(); return; }
        if (w->isFullScreen() || !m_windows.contains(w) || w->isDeleted()) return;
        auto &t=m_windows[w];
        t.scale=PeripheryLayout::scaleFor(t.focusAnchor,outputGeometry(w),w->size(),nativeTop(w),chromeEnabled(w));
        t.position=PeripheryLayout::contain(t.position,w->size(),t.scale,nativeTop(w),outputGeometry(w),chromeEnabled(w));
        if (m_dragged==w) {
            m_dragStartPointer=effects->cursorPos();m_dragStartTransform=t;
            m_grab.setX((m_dragStartPointer.x()-t.position.x())/t.scale);
            const auto header=titlebarRect(w);
            // Retain containment displacement while rebasing, even outside the
            // visible header. Clamping here would jump on a no-motion event.
            if (header.height()>0.) {
                m_headerGrabFraction=(m_dragStartPointer.y()-header.y())/header.height();
            } else {
                // A failed chrome renderer can leave a CSD window with no bar.
                // Cancel safely, consuming our eventual release rather than
                // dividing by zero or leaking that release into the client.
                m_dragged=nullptr;
                m_suppressedButtons.insert(m_dragButton);
            }
        }
        effects->addRepaintFull();publish();
    }
    bool eligible(EffectWindow *w) const
    {
        return w && w->isWaylandClient() && w->surface() && w->isNormalWindow()
            && !w->isDeleted() && !w->caption().startsWith("Periphery Native Background");
    }
    void trackWindow(EffectWindow *w)
    {
        if (auto *surface = w->surface()) {
            // Observe both committed regions and destruction without a commit.
            // Waiting for an active lock would deadlock with our interception.
            const auto changed = [this]() { updateSuspension(); publish(); };
            connect(surface, &SurfaceInterface::lockedPointerRegionChanged, this, changed);
            connect(surface, &SurfaceInterface::confinedPointerRegionChanged, this, changed);
            connect(surface, &SurfaceInterface::pointerConfinementChangedWithoutCommit, this, changed);
        }
        connect(w->window(), &Window::fullScreenChanged, this, [this]() { updateSuspension(); publish(); });
        updateSuspension();
        // A popup inherits its parent's transformation dynamically, not its own distance-based scale.
        if (eligible(w) && !m_windows.contains(w)) {
            const auto rect=w->frameGeometry();
            m_windows.insert(w,PeripheryLayout::place(outputGeometry(w),rect.size(),rect.center(),nativeTop(w),chromeEnabled(w)));
            connect(w,&EffectWindow::windowFrameGeometryChanged,this,[this,w](){refitWindow(w);});
            connect(w->window(),&Window::clientGeometryChanged,this,[this,w](){refitWindow(w);});
            connect(w->window(),&Window::bufferGeometryChanged,this,[this,w](){refitWindow(w);});
            updateSuspension();
        }
        connect(w,&EffectWindow::windowDamaged,this,[this](){ if(isActive()) effects->addRepaintFull(); });
        effects->addRepaintFull();
        publish();
    }
    void forgetWindow(EffectWindow *w)
    {
        if (m_hoveredMedia==w) {m_hoveredMedia=nullptr;m_showMediaDetails=false;}
        if (m_tilePressed == w) {
            m_tilePressed = nullptr;
            m_suppressedButtons.insert(m_tilePressButton);
        }
        if (m_mediaTextures.contains(w)) {
            effects->makeOpenGLContextCurrent();
            m_mediaTextures.remove(w);
        }
        m_widgetRenderFailed.remove(w);
        if (m_chromeTextures.contains(w)) { effects->makeOpenGLContextCurrent();m_chromeTextures.remove(w); }
        m_chromeRenderFailed.remove(w);
        if (m_dragged==w) {
            m_dragged=nullptr;
            m_suppressedButtons.insert(m_dragButton);
        }
        if (m_grabbed==w) {
            auto *seat=waylandServer()->seat();
            for(auto button:std::as_const(m_pressedButtons)) {
                seat->notifyPointerButton(button,PointerButtonState::Released);
                m_suppressedButtons.insert(button);
            }
            seat->notifyPointerFrame();
            m_pressedButtons.clear();
            m_grabbed=nullptr;
        }
        m_windows.remove(w);
        maybeStopInterception();
        effects->addRepaintFull();
        publish();
    }
    bool isTransformed(EffectWindow *w) const
    {
        if(m_suspended) return false;
        if(m_windows.contains(w)) return true;
        for(auto *p=w->transientFor();p;p=p->transientFor()) if(m_windows.contains(p)) return true;
        return false;
    }
    Transform transformFor(EffectWindow *w) const
    {
        if(m_windows.contains(w)) return m_windows.value(w);
        if(auto *parent=w->transientFor();parent && isTransformed(parent)) {
            const auto t=transformFor(parent);
            return {t.position+(w->frameGeometry().topLeft()-parent->frameGeometry().topLeft())*t.scale,t.scale,t.focusAnchor};
        }
        return {w->frameGeometry().topLeft(),1.,w->frameGeometry().center()};
    }
    EffectWindow *windowAt(QPointF position) const
    {
        const auto stack=effects->stackingOrder();
        for(auto it=stack.crbegin();it!=stack.crend();++it) {
            auto *w=*it;
            if(w->isDeleted()||w->isMinimized()||!w->isOnCurrentDesktop()||!w->surface()) continue;
            if(w->caption().startsWith("Periphery Native Background")) continue;
            const auto t=transformFor(w);
            QRectF visual = (compactMedia(w)||compactIcon(w)) ? compactRect(w) : QRectF(t.position,w->size()*t.scale);
            if (m_windows.contains(w) && !compactMedia(w) && !compactIcon(w)) visual=visual.united(titlebarRect(w));
            if(visual.contains(position)) return w;
        }
        return nullptr;
    }
    void focusPointer(EffectWindow *target,QPointF position,bool forwardedGrab=false)
    {
        auto *seat=waylandServer()->seat();
        if(!target || !target->surface() || (!forwardedGrab && (compactMedia(target)||compactIcon(target)
            || (m_windows.contains(target) && titlebarRect(target).contains(position))))) {seat->notifyPointerLeave();return;}
        const auto t=transformFor(target);
        // visual global -> original frame local -> original surface local
        QMatrix4x4 inverse;
        const auto frame=target->frameGeometry();
        const auto buffer=target->bufferGeometry();
        inverse.translate(frame.x()-buffer.x(),frame.y()-buffer.y());
        inverse.scale(1./t.scale,1./t.scale);
        inverse.translate(-t.position.x(),-t.position.y());
        if(seat->focusedPointerSurface()!=target->surface()) seat->notifyPointerEnter(target->surface(),position,inverse);
        else seat->setFocusedPointerSurfaceTransformation(inverse);
    }
    void publish()
    {
        const QString path=qEnvironmentVariable("PERIPHERY_NATIVE_STATE");
        if(path.isEmpty()) return;
        QJsonArray list;
        for(auto it=m_windows.cbegin();it!=m_windows.cend();++it) {
            auto *w=it.key();const auto t=it.value();const auto frame=w->frameGeometry();const auto buffer=w->bufferGeometry();
            const auto media = m_media.stateForPid(w->pid());
            const bool compact = compactMedia(w), icon = compactIcon(w);
            const auto widget = compact ? compactRect(w) : QRectF();
            const auto tile = compact||icon ? compactRect(w) : QRectF();
            const auto header = titlebarRect(w);
            list.append(QJsonObject{{"title",w->caption()},{"id",w->internalId().toString()},
                {"fullscreen",w->isFullScreen()},{"pointerConstraint",hasPointerConstraint(w->surface())},
                {"outputX",outputGeometry(w).x()},{"outputY",outputGeometry(w).y()},{"outputWidth",outputGeometry(w).width()},{"outputHeight",outputGeometry(w).height()},
                {"pid",double(w->pid())},{"representation",compact ? "media" : icon ? "icon" : "window"},
                {"tileX",tile.x()},{"tileY",tile.y()},{"tileWidth",tile.width()},{"tileHeight",tile.height()},
                {"titlebarX",header.x()},{"titlebarY",header.y()},{"titlebarWidth",header.width()},{"titlebarHeight",header.height()},
                {"mediaAvailable",media.available},{"mediaCanToggle",media.canToggle},
                {"mediaPlaybackStatus",media.playbackStatus},{"mediaPending",media.pending},
                {"mediaHovered",m_hoveredMedia==w},{"mediaPressed",m_tilePressed==w && !m_tileIsIcon},
                {"mediaIdentity",media.identity},{"mediaTitle",media.title},{"mediaArtist",media.artist},
                {"widgetX",widget.x()},{"widgetY",widget.y()},{"widgetWidth",widget.width()},{"widgetHeight",widget.height()},
                {"dragStartPointerX",m_dragStartPointer.x()},{"dragStartPointerY",m_dragStartPointer.y()},
                {"x",t.position.x()},{"y",t.position.y()},{"scale",t.scale},
                {"focusAnchorX",t.focusAnchor.x()},{"focusAnchorY",t.focusAnchor.y()},
                {"width",frame.width()},{"height",frame.height()},
                {"originalX",frame.x()},{"originalY",frame.y()},
                {"bufferOffsetX",buffer.x()-frame.x()},{"bufferOffsetY",buffer.y()-frame.y()},
                {"clientOffsetY",w->clientGeometry().y()-frame.y()},
                {"bufferWidth",buffer.width()},{"bufferHeight",buffer.height()},
                {"dragging",m_dragged==w},{"active",effects->activeWindow()==w}});
        }
        int popupCount=0;
        for(auto *w:effects->stackingOrder()) if(w->isPopupWindow() && !w->isDeleted()) ++popupCount;
        QJsonObject state{{"suspended",m_suspended},{"suspendReason",m_suspendReason},{"nativeKWin",true},{"popupCount",popupCount},{"windows",list},{"grabError",m_grabError},
            {"backend",QString::fromLatin1(kwinApp()->outputBackend()->metaObject()->className())},
            {"pointerConstrained",input()->pointer()->isConstrained()},
            {"physicalButtons",int(input()->pointer()->buttons())},
            {"mediaDetailsVisible",mediaDetailsVisible()},
            {"mediaDetailsWindow",mediaDetailsVisible()?m_hoveredMedia->internalId().toString():QString()},
            {"mediaDetailsX",mediaDetailsRect().x()},{"mediaDetailsY",mediaDetailsRect().y()},
            {"mediaDetailsWidth",mediaDetailsRect().width()},{"mediaDetailsHeight",mediaDetailsRect().height()},
            {"mediaGesture",m_tilePressed != nullptr && !m_tileIsIcon},{"iconGesture",m_tilePressed != nullptr && m_tileIsIcon},
            {"grabClampDistance",m_grabClampDistance},
            {"backgroundClicks",m_backgroundClicks},{"intercepting",m_intercepting},
            {"forwardedButtons",m_pressedButtons.size()},{"suppressedButtons",m_suppressedButtons.size()},
            {"width",effects->virtualScreenSize().width()},{"height",effects->virtualScreenSize().height()}};
        QSaveFile file(path);
        if(file.open(QIODevice::WriteOnly)){file.write(QJsonDocument(state).toJson());file.commit();}
    }
};

KWIN_EFFECT_FACTORY_SUPPORTED_ENABLED(PeripheryNativeEffect,"metadata.json",return PeripheryNativeEffect::supported();,return false;)
} // namespace KWin
#include "periphery_native.moc"
